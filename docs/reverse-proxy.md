# Running behind a reverse proxy

Use this page if you already run Nginx Proxy Manager, Traefik, Caddy, nginx/SWAG, a Cloudflare Tunnel or Tailscale.
If you don't, skip it: `docker compose --profile https up -d` (or the installer, `deploy/install.sh`) sets up HTTPS for you.

## What any proxy needs

- **HTTPS at the proxy.** The container speaks plain HTTP on port 80 (published on the host's `HTTP_PORT`, 80 by
  default). Don't expose it to the internet. Either put the container on the proxy's Docker network and remove the
  port, or set `BIND_ADDR=127.0.0.1` in `.env` so only a proxy on the same machine can reach it. If the proxy itself
  has the host's port 80 (NPM usually does), set `HTTP_PORT=8080` or remove the port.
- **Forwarding headers:** `Host`, `X-Forwarded-For` and `X-Forwarded-Proto`. The server trusts them only from
  addresses in `TRUSTED_PROXIES` (IPs or subnets, comma-separated). The default covers the private and local ranges
  (`10.0.0.0/8`, `172.16.0.0/12`, `192.168.0.0/16`, `127.0.0.0/8`, `fc00::/7`, `::1`), so a proxy in Docker or on
  your network works without setting it. Set it to narrow that down, e.g. to your proxy network's subnet
  (`docker network inspect <network>`). An older `.env` may still say `TRUSTED_PROXIES=127.0.0.1`: empty it, or the
  setup page's home-network check can't read your proxy's headers.
- **`PUBLIC_URL`** set to the **https://** address CheapHunter will use, e.g. `https://forecast.example.com`. Plain
  `http://` still pairs, with a warning (the token travels unencrypted; the app asks before using http). The warning
  is stronger for anything but a private or local IP such as `http://192.168.50.5`. The pairing QR
  code is built from it, not from what the container sees.
- **Keep the server's security headers.** Every answer carries `X-Frame-Options: DENY`, a
  `Content-Security-Policy` (scripts only from the server's own files, no other site may show the server inside its
  own page), `X-Content-Type-Options: nosniff` and `Referrer-Policy: no-referrer`. Pass them through; don't strip or
  override them at the proxy. Keep the browser's `Sec-Fetch-Site` request header too: a change made with the web
  app's sign-in cookie is refused unless it comes from the server's own page, so another service on the same domain
  can't make one for you. On plain `http://` browsers leave that header out, and the page's `Origin` is compared with
  `Host` instead: pass on the `Host` (with its port) the browser used, or `X-Forwarded-Host`, and set `PUBLIC_URL`
  to the address you open. Without them the server can't always tell, and then lets the change through. A username and password the proxy asks for (HTTP Basic, in `Authorization`) don't change
  that: only the server's own key in a header does.
- **Compression is on already.** The server gzips its large answers itself (the forecast, the season page, visits,
  sightings and the web app's own files) when the browser or app asks for it, and never an answer that can hold a
  key, token or sign-in code. There's no need to turn on compression at the proxy; if you do, leave the API out.
- **A subdomain**, such as `forecast.example.com`. Serving under a subpath (`example.com/forecast`) isn't supported.
- **Leave `/api/` open to the app.** CheapHunter signs in with its own 256-bit token. It can't fill in a single
  sign-on page (Authelia, Authentik) or, by default, a username/password prompt. Protect the dashboard if you like,
  but let `/api/` through. See [Access Lists and SSO](#access-lists-and-sso).

After any change: restart the container (`docker compose up -d`), then check that
`https://forecast.example.com/api/v1/health` returns `{"ok":true,...}` (an uptime monitor can check it, or the front
page, with GET or HEAD). On a new server, open the setup link from
`docker compose logs forecast` (`https://forecast.example.com/setup?code=...`; with `PUBLIC_URL` set it's the whole
link): see [First run](setup-guide.md#first-run-set-it-up-in-the-browser). A visitor on your home network coming
through a proxy in Docker can set it up without the code; one coming through a proxy installed on the host itself
can't (Docker's gateway address is never proof of home), so use the link. Afterward, pair CheapHunter from the end
of setup or Settings.

## Nginx Proxy Manager

Running the server as a Portainer stack? The stacks in
[Portainer (stacks)](setup-guide.md#portainer-stacks) already join the proxy's network with no published port;
skip step 1 and forward to the container name, `cheaphunter-forecast`.

1. **Same Docker network.** Find NPM's network (`docker network ls`; often `npm_default` or `nginx-proxy-manager_default`)
   and create `docker-compose.override.yml` next to `docker-compose.yml`:

   ```yaml
   services:
     forecast:
       ports: !reset []          # no host port: NPM reaches it over the network
       networks: [npm]
   networks:
     npm:
       external: true
       name: npm_default         # NPM's network name
   ```

   (`!reset` needs Docker Compose 2.24 or newer. On older versions, set `BIND_ADDR=127.0.0.1` instead of removing the port.)
2. **Hosts → Proxy Hosts → Add Proxy Host.** Domain `forecast.example.com`, scheme `http`, forward hostname
   `forecast` (or the container name, `cheaphunter-forecast-forecast-1`), port `80`. Turn on **Block Common
   Exploits**. If NPM isn't in Docker, forward to this machine's address and `HTTP_PORT` instead.
3. **SSL tab:** request a new Let's Encrypt certificate and turn on **Force SSL** and **HTTP/2 Support**.
4. **Advanced tab** (optional; it raises limits for slow connections and for card uploads, which are planned):
   ```nginx
   client_max_body_size 64m;
   proxy_read_timeout 300s;
   proxy_send_timeout 300s;
   ```
5. In `.env`: `PUBLIC_URL=https://forecast.example.com` (or set it on the setup page). `TRUSTED_PROXIES` can stay
   empty: NPM's Docker network is a private range. Then `docker compose up -d`.

Don't start the compose `https` profile: NPM already handles certificates.

### Access Lists and SSO

An NPM Access List asks for a username and password, which the browser sends in the `Authorization` header.
CheapHunter normally puts its token in that same header, so the two clash. Pick one:

1. **Recommended: protect the dashboard only.** Keep the Access List on the proxy host. On the **Custom locations**
   tab add location `/api/` → `http`, `forecast`, `80`, and in its gear (advanced) box put:
   ```nginx
   auth_basic off;
   allow all;
   ```
   The API stays protected by its own token.
2. **Protect everything.** Keep the Access List on the whole host. The dashboard still works, because it signs in
   with a cookie and leaves `Authorization` to the browser. The CheapHunter app would have to send your
   username and password as well, which it doesn't do yet.

The same applies to Authelia or Authentik: add a bypass rule for `^/api/`.

## Traefik

Labels on the service, in `docker-compose.override.yml` (adjust the entrypoint, certresolver and network names to your setup):

```yaml
services:
  forecast:
    ports: !reset []
    networks: [proxy]
    labels:
      - traefik.enable=true
      - traefik.http.routers.forecast.rule=Host(`forecast.example.com`)
      - traefik.http.routers.forecast.entrypoints=websecure
      - traefik.http.routers.forecast.tls.certresolver=letsencrypt
      - traefik.http.services.forecast.loadbalancer.server.port=80
networks:
  proxy:
    external: true
```

Traefik sends the forwarding headers itself. The default `TRUSTED_PROXIES` covers the `proxy` network.

## Caddy (your own)

```caddy
forecast.example.com {
	reverse_proxy forecast:80
}
```

Use `localhost:8080` instead of `forecast:80` if Caddy runs on the host rather than in Docker, with
`BIND_ADDR=127.0.0.1` and `HTTP_PORT=8080` (Caddy has port 80 itself).

## nginx or SWAG

```nginx
server {
    listen 443 ssl;
    http2 on;
    server_name forecast.example.com;
    # ssl_certificate ... (SWAG: include /config/nginx/ssl.conf;)

    client_max_body_size 64m;
    proxy_read_timeout 300s;
    proxy_send_timeout 300s;

    location / {
        proxy_pass http://forecast:80;        # or http://127.0.0.1:8080 if nginx runs on the host (HTTP_PORT=8080)
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }
}
```

## Cloudflare Tunnel

Point a public hostname at `http://forecast:80` (cloudflared in the same Docker network) or
`http://localhost:HTTP_PORT`. Set `PUBLIC_URL` to the hostname. cloudflared passes the visitor's address on
(`X-Forwarded-For`, `CF-Connecting-IP`), so the setup page asks tunnel visitors for the setup code.
Add a Cache Rule that bypasses the cache for `/api/*` so the app never gets an old forecast. If you put Cloudflare
Access in front, bypass `/api/` for the same reason as SSO above.

## Tailscale only (nothing public)

Don't publish anything to the internet. Set `BIND_ADDR=127.0.0.1` and `HTTP_PORT=8080`, then on the machine run
`tailscale serve --bg 8080` to get HTTPS at `https://<machine>.<tailnet>.ts.net`, and set `PUBLIC_URL` to that
address. Your phone needs Tailscale running to reach it. (Tailscale addresses aren't treated as the home network:
set the server up with the setup link.)

## Troubleshooting

| Symptom | Likely cause |
|---|---|
| `chforecast pair` says `PUBLIC_URL is not set` | Set the public address in **Connect your phone → Change the server's address → Public address**, or `PUBLIC_URL` in `.env` and then `docker compose up -d` |
| Warning that `PUBLIC_URL is plain http://` | The token goes with every request, unencrypted over http. On your home network that's a small risk; across the internet anyone along the way could read it. Use one of the HTTPS options above (Tailscale Serve gives `https://<machine>.<tailnet>.ts.net`) |
| QR code points at the wrong address | `PUBLIC_URL` is wrong; change it and restart (the token stays the same) |
| 502 Bad Gateway | Proxy and container aren't on the same Docker network, or wrong host name or port (it's `forecast:80`; older versions used 8080) |
| App gets 401 though the token is right | An Access List or SSO in front of `/api/` is taking the `Authorization` header |
| App gets a login page instead of data | SSO or an Access List in front of `/api/` |
| Logs show the proxy's IP for every request | The proxy isn't in `TRUSTED_PROXIES`, or doesn't send `X-Forwarded-For` |
| Certificate errors with the `https` profile | Ports 80 and 443 aren't reachable from the internet, or `DOMAIN` doesn't point at this machine |
| 413 Request Entity Too Large | Proxy body-size limit too small (`client_max_body_size`) |
