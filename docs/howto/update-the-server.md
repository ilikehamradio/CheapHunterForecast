---
title: Update the server to a new version
summary: Make a backup, then pick how you installed it and follow its steps; your settings and data are kept.
keywords: update, upgrade, new version, release, installer, raspberry pi, portainer, docker compose, docker desktop, nas, how to update
synonyms: how do i update, new version out, upgrade the server, latest version, update portainer stack, version is out, update my pi
section: Server and security
order: 50
image: web-banner-update.webp
disclaimers: as-is
---
1. See which version you have in **Settings → Status**, and the newest on the
   [Releases](https://github.com/ilikehamradio/CheapHunterForecast/releases) page. Or let the server tell you:
   [Get told when a new version is out](get-told-when-a-new-version-is-out.md).
2. [Download a backup](download-a-backup.md) first.
3. **How did you install it?** Open yours below and follow its steps.
4. Reload the web app. **Settings → Status** shows the new version, and the notice goes away.

![The notice at the top of the web app: Version 0.1.30 is out (you have 0.1.29), with a How to update button, a Release notes link and a ✕ to hide it](../images/web-banner-update.webp)

<details>
<summary>The one-line installer (a Linux computer or a cloud server)</summary>

On the server, run the installer again. It asks **Update it?**: type `y`. It downloads the new version and
restarts:

```sh
curl -fsSL https://github.com/ilikehamradio/CheapHunterForecast/releases/latest/download/install.sh | sudo bash
```

Step by step: [Linux](../install/linux/update.md) or [cloud server](../install/vps/update.md).
</details>

<details>
<summary>A Raspberry Pi (the Raspberry Pi guide)</summary>

Sign in to the Pi (`ssh`, as in the guide) and run:

```sh
cd ~/cheaphunter
curl -fsSLO https://github.com/ilikehamradio/CheapHunterForecast/releases/latest/download/docker-compose.yml
docker compose --profile sdcard pull
docker compose --profile sdcard up -d
```

Step by step: [Update a Raspberry Pi](../install/pi/update.md).
</details>

<details>
<summary>Docker Compose, in /opt/cheaphunter-forecast</summary>

Download the newest release's `docker-compose.yml` (put its version in `VERSION`), then pull and restart:

```sh
cd /opt/cheaphunter-forecast
VERSION=v0.1.48      # the newest version on the Releases page
sudo curl -fsSLO https://github.com/ilikehamradio/CheapHunterForecast/releases/download/$VERSION/docker-compose.yml
sudo docker compose pull && sudo docker compose up -d
```

Step by step: [Update with Docker Compose](../install/compose/update.md).
</details>

<details>
<summary>Portainer, or a NAS's container app</summary>

**Stacks → cheaphunter-forecast → Editor**, change the version at the end of the `image:` line to the newest, and
click **Update the stack** with **Re-pull image and redeploy** on. On a NAS without Portainer, change the same
line in its project or compose page and redeploy. **No `/drive` line in your stack?** Then the update deletes
photos kept on the server: [Keep your photos when you update](keep-your-photos-when-you-update.md) first.

Step by step: [Update a Portainer stack](../install/portainer/update.md).
</details>

<details>
<summary>Windows or Mac (Docker Desktop)</summary>

In `docker-compose.yml`, change the version at the end of the `image:` line to the newest. Then, in a terminal in
that folder:

```sh
docker compose pull
docker compose up -d
```

Step by step: [Update on Windows or Mac](../install/desktop/update.md).
</details>

After an update that changes how photos are counted, the server recounts every photo once by itself, on its first
start. Nothing is downloaded or checked again, and the page says when it's working. Counts can change a little.

Your settings, `.env` and the data volumes are kept, and database changes are applied by themselves. Not sure
which one you used? Look at the server's folders: `~/cheaphunter` is the Raspberry Pi guide,
`/opt/cheaphunter-forecast` the installer or Docker Compose (both ways of updating work there). All the details:
[Updates](../setup-guide.md#updates).
