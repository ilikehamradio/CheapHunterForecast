---
title: Change a storage password, or remove a connection
summary: In the Photo source card, Change fixes a connection in place; Remove deletes it and its saved sign-in.
keywords: change connection, new password, remove connection, reconnect, unsupported, dropbox, sign-in expired
synonyms: changed my nas password, sign in again, delete connection, dropbox not supported, google needs reconnecting, connection broken
section: Photo source
order: 150
image: settings-source-unsupported.webp
disclaimers: secrets, delete
---
1. Open **Settings → Photos → Photo source**. **Your connections** lists each one.
2. **Change** opens the form you made it with. Saved passwords aren't shown ("saved: leave blank to keep it"):
   type a new one, then press **Test and save**. If the test fails, the saved settings stay.
3. Google Drive or OneDrive: sign in again; the old sign-in is replaced only once the new one works.
4. **Remove** deletes the connection and its password or sign-in from this server, after you confirm. Photos
   already on this server stay.

![The Photo source card with an old Dropbox connection: it's no longer supported, what to switch to and Remove its saved sign-in, and a Google Drive sign-in that needs reconnecting read-only](../images/settings-source-unsupported.webp)

- A connection to a service that's no longer supported (Dropbox, MEGA, FTP, ...) isn't read any more. Your photos
  already on the server stay. **Remove its saved sign-in** deletes it.
- A Google Drive or OneDrive sign-in with more than read access says **needs reconnecting (read-only)**: press
  **Reconnect read-only**.
- Photos in other places now? Then [sync photos with storage](sync-photos-with-storage.md).

More: [Change a connection](../sources.md#change-a-connection), [Connections from before](../sources.md#connections-from-before).
Remember to cancel the login or key in the service itself too.
