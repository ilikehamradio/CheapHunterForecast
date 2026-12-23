---
title: Update the server to a new version
summary: Make a backup, then run the installer one-liner again (or update the Portainer stack); your settings and data are kept.
keywords: update, upgrade, new version, release, installer, portainer, docker compose pull
synonyms: how do i update, new version out, upgrade the server, latest version, update portainer stack
section: Server and security
order: 50
image: settings-server-status.webp
disclaimers: as-is
---
1. Check your version in **Settings → Status** against the
   [Releases](https://github.com/ilikehamradio/CheapHunterForecast/releases) page.
2. [Download a backup](download-a-backup.md) first.
3. On the server, run the installer again. It asks **Update it?**, pulls the new version and restarts:

   ```sh
   curl -fsSL https://github.com/ilikehamradio/CheapHunterForecast/releases/latest/download/install.sh | sudo bash
   ```

4. With Portainer, follow [Updating the stack](../setup-guide.md#portainer-updating-the-stack).
5. Reload the web app and check the version.

![The Server card with the version line](../images/settings-server-status.webp)

Your `.env` and the data volumes are kept, and database changes are applied by themselves. All the details:
[Updates](../setup-guide.md#updates).
