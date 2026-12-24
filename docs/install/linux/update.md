[Start](../start.md) › [Linux computer](README.md) › **Update**

# Update the server with the installer

Run the same one-liner as when you installed it. It finds your install, asks **Update it?**, downloads the new
version and restarts. Your `.env`, settings, photos and results are kept.

1. [Download a backup](../../howto/download-a-backup.md) first (Settings → Backup & restore).
2. On the server (at its keyboard, or over `ssh`), run:

   ```sh
   curl -fsSL https://github.com/ilikehamradio/CheapHunterForecast/releases/latest/download/install.sh | sudo bash
   ```

3. It asks **Update it?** Type `y` and press Enter.
4. Reload the web app. **Settings → Status** shows the new version.

**What you'll see:** **Found an install in /opt/cheaphunter-forecast**, the update question, the download,
**Waiting for the server**, then the **Dashboard** address at the end. If the new version has settings your `.env`
doesn't, it lists them (their defaults apply until you add them).

![The Updates card in Settings → Status: Check for new versions, and Version 0.1.30 is out (you have 0.1.29) with How to update and Release notes](../../images/settings-updates.webp)

<details>
<summary>If it doesn't work</summary>

- **"an install of CheapHunter Forecast already runs from ...":** it's in another folder. Run it again with that
  folder: `curl ... | sudo INSTALL_DIR=/that/folder bash`.
- **It asks the install questions again:** it didn't find your install folder. Stop (Ctrl+C) and add
  `INSTALL_DIR=` as above.
- By hand, without the installer: the [Docker Compose update](../compose/update.md) works in the same folder.
</details>

---

[← Back](README.md) · [All the ways to update](../update.md)
