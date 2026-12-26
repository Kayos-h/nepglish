/**
 * hle-subdomains — tiny pass-through proxy for two Cloudflare custom domains:
 *   nepglsh.hlenterprises.com.np  -> https://nepglsh.vercel.app   (Nepglish Editor)
 *   more.hlenterprises.com.np     -> https://hle-more.vercel.app  (More from us / Humanizer)
 *
 * Cloudflare custom domains are created automatically by wrangler, so the
 * subdomains work without manual DNS records.
 */
const TARGETS = {
  "nepglsh.hlenterprises.com.np": "https://nepglsh.vercel.app",
  "more.hlenterprises.com.np": "https://hle-more.vercel.app",
};

export default {
  async fetch(request) {
    const host = new URL(request.url).hostname;
    const target = TARGETS[host];
    if (!target) return new Response("Not found", { status: 404 });
    const url = new URL(request.url);
    const upstream = new URL(url.pathname + url.search, target);
    const proxied = new Request(upstream.toString(), request);
    proxied.headers.set("x-forwarded-host", host);
    const response = await fetch(proxied);
    const out = new Response(response.body, response);
    out.headers.set("x-served-by", "hle-edge-proxy");
    return out;
  },
};
