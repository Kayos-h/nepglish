#!/usr/bin/env bash
# Retry creating the Always Free Ampere A1 instance (4 OCPU / 24 GB, Ubuntu 24.04)
# until a host slot opens up. Run inside Oracle Cloud Shell (already authenticated):
#
#   curl -fsSL https://raw.githubusercontent.com/Kayos-h/nepglish/main/deploy/oracle/oci-retry-cloudshell.sh | bash
#
# Or, from Git Bash on your PC after `pip install oci-cli` and `oci setup config`:
#
#   bash deploy/oracle/oci-retry-cloudshell.sh
#
# Optional env: MAX_HOURS=72 DISPLAY_NAME=hle-models
set -u

PUB_KEY='ssh-rsa AAAAB3NzaC1yc2EAAAADAQABAAABAQDW4zDtU8Qx7SoI/eRaFL5RRKAsq2/akzXaY3gfd07F5GQLXoCMZOd/+fANO8HsMcvuoN6JPSp9L+J2VtOP7IZVXVusDj0aUXEJ+4RGDSGw6UBoLeJYzGInvSD4/frnk4I+RxhnSAEVh9xGXPf1WDDIGsv3psLXssNuIKYxy3d0M3fCLgvau+oLEM11KNjduV/Hz/rOxDwOwdiZiV8eUnafUTriqXSgobKcca+nELocUGfi+eyO0X0AIdsR2ucACRWnJY8fGBuauKya9Zem67DBEdKaZjiFkPqIGf4OvR24M0cIr3dRJ9kblj8Yt9tfpUWnOmpdPBgJJ/PXi8hfAbZX'
DISPLAY_NAME="${DISPLAY_NAME:-hle-models}"
SHAPE="VM.Standard.A1.Flex"
OCPUS="${OCPUS:-4}"
MEMORY="${MEMORY:-24}"
MAX_HOURS="${MAX_HOURS:-72}"

if ! command -v oci >/dev/null 2>&1; then
  echo "ERROR: oci CLI not found. Run this inside Oracle Cloud Shell (top-right >_ icon)."
  exit 1
fi
if ! command -v jq >/dev/null 2>&1; then
  echo "ERROR: jq not found. Run this inside Oracle Cloud Shell."
  exit 1
fi

CONFIG="${OCI_CLI_CONFIG_FILE:-$HOME/.oci/config}"
if [ ! -f "$CONFIG" ]; then
  echo "ERROR: $CONFIG not found. In Cloud Shell this file exists automatically;"
  echo "       on your PC run: oci setup config"
  exit 1
fi

# Root compartment = tenancy OCID from the OCI config.
COMP=$(grep -E '^tenancy[[:space:]]*=' "$CONFIG" | head -1 | cut -d= -f2- | tr -d ' "\r')
if [ -z "$COMP" ]; then echo "ERROR: could not read tenancy from $CONFIG"; exit 1; fi
echo "Compartment (root): $COMP"

# A public subnet (prefer regional so it works in any AD).
SUBNET_ID=$(oci network subnet list -c "$COMP" --all --output json 2>/dev/null | jq -r '
  [.data[] | select((."prohibit-public-ip-on-vnic" // true) == false)]
  | sort_by(if ."availability-domain" == null then 0 else 1 end)
  | .[0].id // empty')
if [ -z "$SUBNET_ID" ]; then
  echo "ERROR: no public subnet found. Console -> Networking -> VCN -> Create VCN"
  echo "       with default settings (public subnet), then re-run this script."
  exit 1
fi
echo "Public subnet: $SUBNET_ID"

# Newest Ubuntu 24.04 image compatible with A1 (falls back to newest Ubuntu image).
IMG_JSON=$(oci compute image list -c "$COMP" --operating-system "Canonical Ubuntu" \
  --shape "$SHAPE" --all --output json 2>/dev/null || true)
IMAGE_ID=$(printf '%s' "$IMG_JSON" | jq -r '
  .data | map(select((."display-name" // "") | test("24\\.04")))
  | sort_by(."time-created") | last | .id // empty')
if [ -z "$IMAGE_ID" ]; then
  IMAGE_ID=$(printf '%s' "$IMG_JSON" | jq -r '.data | sort_by(."time-created") | last | .id // empty')
fi
if [ -z "$IMAGE_ID" ]; then echo "ERROR: no Ubuntu image found"; exit 1; fi
echo "Image: $IMAGE_ID"

ADS=$(oci iam availability-domain list -c "$COMP" --output json 2>/dev/null | jq -r '.data[].name' | tr '\n' ' ')
if [ -z "$ADS" ]; then echo "ERROR: no availability domains found"; exit 1; fi
echo "Availability domains: $ADS"

KEY_FILE="$HOME/.hle_retry_key.pub"
printf '%s\n' "$PUB_KEY" > "$KEY_FILE"
chmod 600 "$KEY_FILE" 2>/dev/null || true

DEADLINE=$(( $(date +%s) + MAX_HOURS * 3600 ))
attempt=0
while [ "$(date +%s)" -lt "$DEADLINE" ]; do
  attempt=$((attempt + 1))
  for AD in $ADS; do
    echo "[$(date '+%H:%M:%S')] attempt $attempt · $AD"
    OUT=$(oci compute instance launch \
      --compartment-id "$COMP" \
      --availability-domain "$AD" \
      --shape "$SHAPE" \
      --shape-config "{\"ocpus\":$OCPUS,\"memoryInGBs\":$MEMORY}" \
      --image-id "$IMAGE_ID" \
      --display-name "$DISPLAY_NAME" \
      --subnet-id "$SUBNET_ID" \
      --assign-public-ip true \
      --ssh-authorized-keys-file "$KEY_FILE" \
      --output json 2>&1)
    RC=$?
    if [ $RC -eq 0 ]; then
      IID=$(printf '%s' "$OUT" | jq -r '.data.id')
      echo "SUCCESS — instance created: $IID"
      sleep 15
      oci compute instance list-vnics --instance-id "$IID" --output json 2>/dev/null \
        | jq -r '.data[] | "PUBLIC IP: \(."public-ip")"'
      echo "Copy that PUBLIC IP back to the chat; keep ssh-key-2026-12-26.key handy."
      exit 0
    fi
    if printf '%s' "$OUT" | grep -qi "Out of host capacity"; then
      echo "  out of capacity in $AD — trying next"
      continue
    fi
    echo "  error: $(printf '%s' "$OUT" | grep -iE 'message|code|error' | head -3 | tr '\n' ' ')"
    if printf '%s' "$OUT" | grep -qiE "LimitExceeded|QuotaExceeded|NotAuthorized|NotAuthenticated"; then
      echo "Stopping: limit/permission error (fix that before retrying)."
      exit 1
    fi
  done
  sleep 60
done
echo "Gave up after $MAX_HOURS hours — open a new Cloud Shell tab and re-run."
