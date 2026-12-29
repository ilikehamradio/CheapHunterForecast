---
title: Move to a new server
summary: Make a backup, install the new server, and on its setup page "Where are your cameras?" tap Moving from another server? Restore a backup instead.
keywords: move, new server, migrate, new computer, new pi, transfer, restore during setup
synonyms: move to a new computer, new raspberry pi, switch servers, migrate my server, replace my server, upgrade hardware
section: Backup and moving
order: 30
image: setup-restore.webp
disclaimers: secrets, delete
---
1. On the old server, [download a backup](download-a-backup.md).
2. Install the new server ([step-by-step setup](../install/start.md)), with your saved `.env` if you had one.
3. Open the new server's setup link and continue past the first page.
4. On **Where are your cameras?**, tap **Moving from another server? Restore a backup instead**.
5. Choose the backup file, type its password, tap **Restore**, then **Replace everything**.
6. The server restarts and the page opens again by itself. Sign in with the old server's admin access key, then
   [download the models](download-the-detection-models.md).

![Restore a backup, opened from setup on a phone: choose the backup file, its password, the Restore button, and Back to setup](../images/setup-restore.webp)

- The app stays paired, and share keys keep working.
- The new server must reach your photos at the same place. If not, [sync photos with
  storage](sync-photos-with-storage.md).

More: [Move to a new server](../setup-guide.md#move-to-a-new-server).
