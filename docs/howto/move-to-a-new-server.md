---
title: Move to a new server
summary: Make a backup, install the new server, and on its first setup page click Moving from another server? Restore a backup instead.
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
4. On **Where are your cameras?**, click **Moving from another server? Restore a backup instead**.
5. Under **Restore a backup**, choose the backup file, type its password, click **Restore**, then **Replace
   everything**.
6. Sign in with the old server's admin access key, then [download the models](download-the-detection-models.md).

![The Backup & restore page a new server opens from setup, on a phone: under Restore a backup, Choose File, the backup password and the Restore button](../images/setup-restore.webp)

- The app stays paired, and share keys keep working.
- The new server must reach your photos at the same place. If not, [sync photos with storage](sync-photos-with-storage.md).

More: [Move to a new server](../setup-guide.md#move-to-a-new-server).
