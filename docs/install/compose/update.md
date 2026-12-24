[Start](../start.md) › [Docker Compose](README.md) › **Update**

# Update the server with Docker Compose

Each release's `docker-compose.yml` names its exact version, so updating means getting the newer file, then the
new version. Your `.env`, settings, photos and results are kept.

1. [Download a backup](../../howto/download-a-backup.md) first (Settings → Backup & restore).
2. Find the newest version on the [Releases](https://github.com/ilikehamradio/CheapHunterForecast/releases) page,
   and put it after `VERSION=` (it starts with `v`):

   ```sh
   cd /opt/cheaphunter-forecast
   VERSION=v0.1.32      # the newest version on the Releases page
   sudo curl -fsSLO https://github.com/ilikehamradio/CheapHunterForecast/releases/download/$VERSION/docker-compose.yml
   sudo curl -fsSL -o .env.example https://github.com/ilikehamradio/CheapHunterForecast/releases/download/$VERSION/env.example
   sudo docker compose pull
   sudo docker compose up -d
   ```

3. Reload the web app. **Settings → Status** shows the new version.

**What you'll see:** the download, then the containers **Started** (or **Running**), as in [step 5](05-start.md).

![The Updates card in Settings → Status: Check for new versions, and Version 0.1.30 is out (you have 0.1.29) with How to update and Release notes](../../images/settings-updates.webp)

<details>
<summary>If it doesn't work</summary>

- **"curl: (22) ... 404":** the version doesn't exist. Check the number on the Releases page.
- **Started it with `--profile https` or `--profile sdcard`?** Add the same to `pull` and `up -d`.
- **`CHF_IMAGE_TAG` in `.env`?** It wins over the file's version: remove it to follow the releases again.
- Your own changes belong in `docker-compose.override.yml`, so the new file can replace the old one.
</details>

---

[← Back](README.md) · [All the ways to update](../update.md)
