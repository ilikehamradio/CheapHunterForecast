---
title: Restore your server from a backup
summary: Settings → Backup & restore → Restore from a backup: choose the file, type its password, and confirm Replace everything.
keywords: restore, backup file, replace everything, recover, undo, password
synonyms: put my backup back, recover my server, server broke, restore settings, start over from backup, load backup
section: Backup and moving
order: 20
image: settings-restore-confirm.webp
disclaimers: delete, secrets
---
Restoring **replaces everything on this server** with what's in the backup. Your photos aren't touched.

1. Open **Settings → Backup & restore** and scroll to **Restore from a backup**.
2. Click **Choose the backup file…** and pick it.
3. If it has a password, type it in **Backup password**.
4. Click **Restore from a backup…**. Read the red box, then click **Replace everything** (or **Cancel**).
5. The server checks the whole file first, then restarts by itself and the page reloads.
6. If the backup came from another server, sign in with **that** server's admin access key. The sign-in page
   reminds you.
7. [Download the models](download-the-detection-models.md) if they aren't there yet.

![The confirm box: This replaces everything on this server, what is replaced, that photos aren't touched, that the server restarts by itself, and Replace everything and Cancel](../images/settings-restore-confirm.webp)

- Share keys and the app's pairing come back as they were in the backup.
- Had your own species model? Install its `classifier.json` too ([why](fix-photos-labelled-by-another-model.md)).

<details>
<summary>If it doesn't work</summary>

Nothing on the server was changed, and a message says why:

- *This backup is protected with a password*: type it and try again.
- *That password isn't right for this backup*: check it (capital letters count).
- *The backup file is damaged, or isn't a CheapHunter Forecast backup*: pick the right file, or copy it again.
- *This backup was made by a newer version*: [update this server](update-the-server.md) first.
- *That file is too large to be a backup of this server*: backups are far below the 2 GB limit; pick the right file.
- *The server hasn't come back yet*: wait a minute and reload. Still nothing? Restart it (Portainer: **Containers →
  cheaphunter-forecast → Restart**).

![A wrong password: That password isn't right for this backup. Check it and try again.](../images/settings-restore-wrong-password.webp)

![The success message: the backup checks out, the server is restarting and the page reloads by itself](../images/settings-restore-restarting.webp)

From a terminal: `chforecast restore FILE` (stop the server first). Details: [Restore](../setup-guide.md#restore).

</details>
