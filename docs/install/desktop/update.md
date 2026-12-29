[Start](../start.md) › [Windows or Mac](README.md) › **Update**

# Update the server on Windows or Mac

Change the version in your `docker-compose.yml` and start it again. The volumes, with your settings, photos and
results, are kept.

1. [Download a backup](../../howto/download-a-backup.md) first (Settings → Backup & restore).
2. **No `- photos:/drive` line in the file?** Files from v0.1.24 or older didn't have it:
   [Keep your photos when you update](../../howto/keep-your-photos-when-you-update.md) first.
3. Open `docker-compose.yml` (in your folder, e.g. **Documents → cheaphunter**) in a text editor.
4. Change the version at the end of the `image:` line to the newest on the
   [Releases](https://github.com/ilikehamradio/CheapHunterForecast/releases) page (without the `v`), and save.
5. Open a terminal in that folder (as in [step 3](03-start.md)) and type:

   ```sh
   docker compose pull
   docker compose up -d
   ```

6. Reload the web page. **Settings → Status → This server** shows the new version.

**What you'll see:** the new version downloading, then the container started. In Docker Desktop, **Containers**
shows it running.

*(Text only, not tested.)*

---

[← Back](README.md) · [All the ways to update](../update.md)
