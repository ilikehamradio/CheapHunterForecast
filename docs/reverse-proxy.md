# Running behind a reverse proxy

Use this page if you already run Nginx Proxy Manager, Traefik, Caddy, nginx/SWAG, a Cloudflare Tunnel or Tailscale.
If you don't, skip it: `docker compose --profile https up -d` (or `deploy/install.sh`) sets up HTTPS for you.

## What any proxy needs

- **HTTPS at the proxy.** The container speaks plain HTTP on port 8080. Don't expose 8080 to the internet. Either
  put the container on the proxy's Docker network and remove the port, or set `BIND_ADDR=127.0.0.1` in `.env` so
  only a proxy on the same machine can reach it.
- **Forwarding headers:** `Host`, `X-Forwarded-For` and `X-Forwarded-Proto`. The server trusts them only from
  addresses in `TRUSTED_PROXIES` (IPs or subnets, comma-separated). On a Docker network, `172.16.0.0/12` covers the
  default subnets; `docker network inspect <network>` shows the exact one.
- **`PUBLIC_URL`** set to the **https://** address CheapHunter will use, e.g. `https://forecast.example.com`. Plain
  `http://` is accepted only for a private or local IP address (home network only, e.g. `http://192.168.1.5:8080`);
  any other http address, including hostnames, `.local` names and Tailscale's 100.x addresses, gets no QR code. The pairing QR
  code is built from it, not from what the container sees.
- **A subdomain**, such as `forecast.example.com`. Serving under a subpath (`example.com/forecast`) isn't supported.
- **Leave `/api/` open to the app.** CheapHunter signs in with its own 256-bit token. It can't fill in a single
  sign-on page (Authelia, Authentik) or, by default, a username/password prompt. Protect the dashboard if you like,
  but let `/api/` through. See [Access Lists and SSO](#access-lists-and-sso).

After any change: restart the container (`docker compose up -d`), then check that
`https://forecast.example.com/api/v1/health` returns `{"ok":true,...}`. Then run
`docker compose exec forecast chforecast pair` and scan the QR code in CheapHunter.

## Nginx Proxy Manager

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
   `forecast`, port `8080`. Turn on **Block Common Exploits**.
3. **SSL tab:** request a new Let's Encrypt certificate and turn on **Force SSL** and **HTTP/2 Support**.
4. **Advanced tab** (optional; it raises limits for slow connections and for card uploads, which are planned):
   ```nginx
   client_max_body_size 64m;
   proxy_read_timeout 300s;
   proxy_send_timeout 300s;
   ```
5. In `.env`: `PUBLIC_URL=https://forecast.example.com` and `TRUSTED_PROXIES` set to NPM's network subnet
   (`docker network inspect npm_default | grep Subnet`). Then `docker compose up -d`.

Don't start the compose `https` profile: NPM already handles certificates.

### Access Lists and SSO

An NPM Access List asks for a username and password, which the browser sends in the `Authorization` header.
CheapHunter normally puts its token in that same header, so the two clash. Pick one:

1. **Recommended: protect the dashboard only.** Keep the Access List on the proxy host. On the **Custom locations**
   tab add location `/api/` → `http`, `forecast`, `8080`, and in its gear (advanced) box put:
   ```nginx
   auth_basic off;
   allow all;
   ```
   The API stays protected by its own token.
2. **Protect everything.** Keep the Access List on the whole host. The dashboard still works, because it sends the
   token in `X-API-Token` and leaves `Authorization` to the browser. The CheapHunter app would have to send your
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
      - traefik.http.services.forecast.loadbalancer.server.port=8080
networks:
  proxy:
    external: true
```

Traefik sends the forwarding headers itself. Set `TRUSTED_PROXIES` to the `proxy` network's subnet.

## Caddy (your own)

```caddy
forecast.example.com {
	reverse_proxy forecast:8080
}
```

Use `localhost:8080` instead of `forecast:8080` if Caddy runs on the host rather than in Docker, with
`BIND_ADDR=127.0.0.1` and `TRUSTED_PROXIES=127.0.0.1`.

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
        proxy_pass http://forecast:8080;      # or http://127.0.0.1:8080 if nginx runs on the host
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }
}
```

## Cloudflare Tunnel

Point a public hostname at `http://forecast:8080` (cloudflared in the same Docker network) or
`http://localhost:8080`. Set `PUBLIC_URL` to the hostname and `TRUSTED_PROXIES` to cloudflared's address or network.
Add a Cache Rule that bypasses the cache for `/api/*` so the app never gets an old forecast. If you put Cloudflare
Access in front, bypass `/api/` for the same reason as SSO above.

## Tailscale only (nothing public)

Don't publish anything to the internet. On the machine, run `tailscale serve --bg 8080` to get HTTPS at
`https://<machine>.<tailnet>.ts.net`, and set `PUBLIC_URL` to that address, `BIND_ADDR=127.0.0.1` and
`TRUSTED_PROXIES=127.0.0.1`. Your phone needs Tailscale running to reach it.

## Troubleshooting

| Symptom | Likely cause |
|---|---|
| `chforecast pair` says `PUBLIC_URL is not set` | Set `PUBLIC_URL` in `.env`, then `docker compose up -d` |
| `PUBLIC_URL must be an https:// address` | The token goes with every request, so CheapHunter is paired only over HTTPS, or plain http to a private/local IP on your home network (`http://192.168.1.5:8080`). Use one of the HTTPS options above (Tailscale Serve gives `https://<machine>.<tailnet>.ts.net`). The web app keeps working over plain http meanwhile |
| QR code points at the wrong address | `PUBLIC_URL` is wrong; change it and restart (the token stays the same) |
| 502 Bad Gateway | Proxy and container aren't on the same Docker network, or wrong host name or port (it's `forecast:8080`) |
| App gets 401 though the token is right | An Access List or SSO in front of `/api/` is taking the `Authorization` header |
| App gets a login page instead of data | SSO or an Access List in front of `/api/` |
| Logs show the proxy's IP for every request | The proxy isn't in `TRUSTED_PROXIES`, or doesn't send `X-Forwarded-For` |
| Certificate errors with the `https` profile | Ports 80 and 443 aren't reachable from the internet, or `DOMAIN` doesn't point at this machine |
| 413 Request Entity Too Large | Proxy body-size limit too small (`client_max_body_size`) |
