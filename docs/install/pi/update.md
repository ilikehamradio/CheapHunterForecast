[Start](../start.md) › [Raspberry Pi](README.md) › **Update**

# Update the server on the Raspberry Pi

Your settings, photos and results are kept. About 5 minutes, most of it the download.

1. [Download a backup](../../howto/download-a-backup.md) first (Settings → Backup & restore).
2. Sign in to the Pi from your computer, as in [step 16](16-sign-in.md):

   ```sh
   ssh hunter@trailcam.local
   ```

3. Get the newest release's `docker-compose.yml`, then the new version, and restart:

   ```sh
   cd ~/cheaphunter
   curl -fsSLO https://github.com/ilikehamradio/CheapHunterForecast/releases/latest/download/docker-compose.yml
   docker compose --profile sdcard pull
   docker compose --profile sdcard up -d
   ```

4. Reload the web page. **Settings → Status → This server** shows the new version.

**What you'll see:** a download, then lines ending in **Started** (or **Running**), as in
[step 22](22-start.md). Your `.env` (the drive lines) stays as it is.

<img src="../../images/settings-updates.webp" width="420" alt="Settings → Status: the server's version, and under Updates, Check for new versions turned on, a line saying a newer version is out, How to update and Release notes">

*(Text only: the update itself wasn't shot on a real Pi.)*

<details>
<summary>If it doesn't work</summary>

- **"permission denied ... docker.sock":** sign out and in again (step 19), or put `sudo` before `docker`.
- **No `--profile sdcard` when you started it?** Leave it out here too.
- **"error while mounting volume":** the photo drive isn't plugged in, or isn't named `CHFPHOTOS`. Plug it in, then
  run the last command again.
- Something wrong after the update? [Restore the backup](../../howto/restore-a-backup.md), or go back to the old
  version: put `CHF_IMAGE_TAG=` and the old version's number in `.env`, then run the last command again.
</details>

---

[← Back](README.md) · [All the ways to update](../update.md)
