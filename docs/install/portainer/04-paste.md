<!-- nav -->
[Start](../start.md) › [Portainer](README.md) › **Step 4 of 10**
<!-- /nav -->

# Paste the stack

Copy this and paste it into the editor. Then change **two things**:

- the version, `0.1.24`, to the newest on the [Releases](https://github.com/ilikehamradio/CheapHunterForecast/releases) page;
- **`your-proxy-network`** (twice) to the Docker network your reverse proxy is on.

```yaml
services:
  forecast:
    image: ghcr.io/ilikehamradio/cheaphunter-forecast:0.1.24   # the newest version on the Releases page
    container_name: cheaphunter-forecast     # what your proxy forwards to (you may change it)
    restart: unless-stopped
    volumes:
      - forecast-data:/data                  # settings, results and models: keep this volume
      - photos:/drive                        # photos kept on this server (uploads, SD cards): keep it too
      - no-photos:/photos:ro                 # stays empty: the photos come from the cloud
    networks:
      - your-proxy-network                   # the network your reverse proxy (e.g. NPM) is on: change it here...
networks:
  your-proxy-network:                        # ...and here
    external: true
volumes:
  forecast-data:
    name: cheaphunter-forecast-data
  photos:
    name: cheaphunter-internal-storage
  no-photos:
    name: cheaphunter-no-photos
```

![The web editor with the stack pasted: services, forecast, the image ghcr.io/ilikehamradio/cheaphunter-forecast:0.1.24, the volumes (photos:/drive among them) and the network](../images/portainer-04-stack-pasted.webp)

**What you'll see:** the stack in the editor, with coloured comments. Keep the `photos` lines: they keep photos
you add to the server (uploads, SD cards) when you update. (In the test setup the network really
was called `your-proxy-network`; yours will have another name.)

<details>
<summary>Find your proxy's network</summary>

**Networks** in Portainer's menu, or **Containers →** your proxy → **Connected networks**. A proxy deployed as a
stack named `npm` is usually on `npm_default`.
</details>

<details>
<summary>No reverse proxy? Use this stack instead</summary>

For a server reached at `http://192.168.1.50` at home (port 80 published, no proxy):

```yaml
services:
  forecast:
    image: ghcr.io/ilikehamradio/cheaphunter-forecast:0.1.24
    container_name: cheaphunter-forecast
    restart: unless-stopped
    ports:
      - "80:80"                              # or "8080:80" if port 80 is taken
    volumes:
      - forecast-data:/data
      - photos:/drive
      - no-photos:/photos:ro
volumes:
  forecast-data:
    name: cheaphunter-forecast-data
  photos:
    name: cheaphunter-internal-storage
  no-photos:
    name: cheaphunter-no-photos
```

Then skip steps 7 and 8. Never forward this port on your router. Photos in a folder on the host:
[Stack 2](../../setup-guide.md#stack-2-a-photo-folder-behind-a-reverse-proxy).
</details>

<!-- nav-bottom -->
---

[← Back](03-name.md) · [Next →](05-deploy.md)
<!-- /nav-bottom -->
