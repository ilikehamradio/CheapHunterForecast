---
title: Fix "Can't read the photo source"
summary: Open Settings → Photos → Photo source: Problem says why in plain words; fix the sign-in, folder or connection, and it tries again.
keywords: can't read photo source, source error, couldn't check, sign-in expired, paused, nas off, not connected
synonyms: no new photos, photos stopped coming in, nas is off, source error, google sign in expired, photo source broken, couldn't check storage
section: Messages and problems
order: 20
image: settings-photo-source.webp
disclaimers: none
---
1. Open **Settings → Photos → Photo source**. Read **Problem** (and the server's own message under **Details**).
2. Fix what it says:
   - **The NAS or drive is off, or not answering**: turn it on, or plug it back in.
   - **A sign-in expired, or a password changed**: [change the connection](change-or-remove-a-connection.md).
   - **The folder moved**: [choose the folder](choose-the-photo-folder.md) again.
   - **Paused**: a share link whose warning needs accepting again (**Read and accept**), or a connection that's no
     longer supported.
3. Wait for the next check (every 5 minutes), or reload. Photos show again as soon as the server can read them.

![Settings, Photo source: the status line, the photo counts, and the storage in use](../images/settings-photo-source.webp)

- Nothing is taken for deleted while a storage can't be read.
- More: [Troubleshooting in Photo sources](../sources.md#troubleshooting).
