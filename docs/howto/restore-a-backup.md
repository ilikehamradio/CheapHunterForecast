---
title: Restore your server from a backup
summary: Settings → Backup & restore → Restore a backup: choose the file, type its password, tap Restore, and confirm Replace everything.
keywords: restore, backup file, replace everything, recover, undo, password
synonyms: put my backup back, recover my server, server broke, restore settings, start over from backup, load backup
section: Backup and moving
order: 20
image: settings-restore-confirm.webp
disclaimers: delete, secrets
---
Restoring **replaces everything on this server** with what's in the backup. Your photos aren't touched.

1. Open **Settings → Backup & restore** and find **Restore a backup**.
2. Choose the backup file.
3. If it has a password, type it in **Backup password**.
4. Tap **Restore**. Read the box, then tap **Replace everything** (or **Cancel**).
5. The server checks the whole file first, then restarts by itself and the page opens again.
6. If the backup came from another server, sign in with **that** server's admin access key. The page
   reminds you.
7. [Download the models](download-the-detection-models.md) if they aren't there yet.

![Restore a backup with a file chosen, and the box: This replaces everything on this server, what is replaced, that the file is checked first, and Replace everything and Cancel](../images/settings-restore-confirm.webp)

- Share keys and the app's pairing come back as they were in the backup.
- Had your own species model? Install its `classifier.json` too ([why](fix-photos-labelled-by-another-model.md)).

<details>
<summary>If it doesn't work</summary>

A message says why. Unless the server was already restarting, nothing on it was changed:

- *This backup is protected with a password*: type it and try again.
- *That password isn't right for this backup*: check it (capital letters matter).
- *The backup file is damaged, or isn't a CheapHunter Forecast backup*: pick the right file, or copy it again.
- *This backup was made by a newer version*: [update this server](update-the-server.md) first.
- *That file is too large to be a backup of this server*: backups are far below the 2 GB limit; pick the right file.
- *The server hasn't come back yet*: wait a minute, then tap **Check again**. The restore itself went through. Still
  nothing? Restart it (Portainer: **Containers → cheaphunter-forecast → Restart**).

![A wrong password: That password isn't right for this backup. Check it (capital letters matter) and try again.](../images/settings-restore-wrong-password.webp)

![The success message: the backup checks out, the server is restarting, the page opens again by itself, and to sign in with the key of the server the backup came from](../images/settings-restore-restarting.webp)

From a terminal: `chforecast restore FILE` (stop the server first). Details: [Restore](../setup-guide.md#restore).

</details>
