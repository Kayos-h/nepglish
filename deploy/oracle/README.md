# Deploying the full Nepglish Editor on Oracle Cloud

The hosted demo at `https://nepglsh.vercel.app` runs the deterministic engine
without the local NLLB weights (Output 2 uses deterministic gloss mode). This
compose stack runs the **full** backend: Output 1 + token inspector, Output 2
with the local fine-tuned NLLB model, local Whisper mic input if installed, and
the Real53 reviewer with disk persistence.

## 0. If Oracle says "Out of host capacity" (A1)

Ampere A1 capacity comes and goes. Run the retry helper in **Oracle Cloud Shell**
(console → top-right `>_` icon, already authenticated — nothing to install):

```bash
curl -fsSL https://raw.githubusercontent.com/Kayos-h/nepglish/main/deploy/oracle/oci-retry-cloudshell.sh | bash
```

It auto-discovers your compartment, public subnet, newest Ubuntu 24.04 A1 image and
availability domains, then tries to launch `hle-models` (4 OCPU / 24 GB, public IP,
SSH key = `ssh-key-2026-12-26.key`) every 60 seconds, rotating across ADs, for up to
72 hours (`MAX_HOURS=12` to shorten). When it succeeds it prints the instance id and
`PUBLIC IP: ...`. Keep the Cloud Shell tab open while it runs; if the session ends,
open a new Cloud Shell tab and run the same command again.

Local alternative (Git Bash + `pip install oci-cli` + `oci setup config`):
`bash deploy/oracle/oci-retry-cloudshell.sh`

If the script reports **no public subnet**, create one first: Console → Networking →
VCN → **Create VCN** with default settings, then re-run.

## 1. What you need on the VM

- Oracle Cloud Always Free **VM.Standard.A1.Flex** (4 OCPU / 24 GB, Ubuntu 24.04 ARM64) — or any x86/ARM Docker host.
- Docker Engine + Compose plugin:
  ```bash
  curl -fsSL https://get.docker.com | sudo sh
  sudo usermod -aG docker ubuntu && newgrp docker
  ```
- Ingress TCP 80 and 443 open in the OCI security list.

## 2. Copy the project and models

From your laptop (adjust paths):

```bash
rsync -av --exclude models --exclude data --exclude benchmarks --exclude .git \
  ./nep_englsih/ ubuntu@<VM_IP>:~/nepglish/
rsync -av ./nep_englsih/models/nllb-ne-en-ft/ ubuntu@<VM_IP>:~/nepglish/deploy/oracle/models/nllb-ne-en-ft/
```

## 3. Run

```bash
cd ~/nepglish/deploy/oracle
cp .env.example .env 2>/dev/null || true
echo "SITE_DOMAIN=editor.yourdomain.com" > .env   # or leave localhost / use the IP
docker compose up -d --build
curl http://localhost/api/health
```

- `GET /` → the editor UI (also served at `/app/` on the Vercel host).
- `GET /api/options` → `translation.available: true` once the NLLB weights are mounted.
- `GET /api/real53` → 53-row held-out reviewer; label edits save to the fixture on disk.

To point the landing page's **Open the editor** button at this server, either add
`nepglish.hlenterprises.com.np` as an A record to the VM and update the CTA
links in `site/index.html`, or reverse-proxy `/api/*` from Vercel to this VM.
