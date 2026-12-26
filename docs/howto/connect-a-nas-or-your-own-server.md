---
title: Connect a NAS or your own server (SFTP, SMB, WebDAV)
summary: Pick your kind of connection, fill in the address, user and password, and click Test connection.
keywords: NAS, SFTP, SMB, samba, windows share, WebDAV, synology, own server, fingerprint
synonyms: photos are on my nas, connect synology, network drive, windows share, home server, file server, connect sftp
section: Photo source
order: 40
image: settings-cloud-sftp-fingerprint.webp
disclaimers: http, secrets, privacy
---
1. Open **Settings → Photos → Photo source → Choose your storage**, then **More choices for tech folks**.
2. Under **Your own server or NAS**, pick **SFTP (secure file transfer)**, **Windows share / NAS share (SMB)** or
   **Web folder (WebDAV)**.
3. Fill in the address, user name and password (or key). Use a separate login that can only read the camera
   folder: the **How?** link under the form says how.
4. Click **Test connection**. The server signs in and lists the top folders. If it fails, it says why and keeps
   nothing.
5. **SFTP:** the first click shows the server's fingerprint. Compare it with your NAS's, check **It matches: trust
   this server** only if it does, then click **Trust and test connection**.
6. [Choose the folder](choose-the-photo-folder.md) that holds your camera folders.

![The SFTP form for a NAS, port 22, a user, and the server's fingerprint to compare, with It matches: trust this server](../images/settings-cloud-sftp-fingerprint.webp)

- WebDAV with a plain `http://` address shows a red notice: the password and photos travel unencrypted. Check
  **Send it unencrypted** only on your own home network.

<details>
<summary>More detail</summary>

![The WebDAV form with an http:// address: a red notice that the password and photos travel unencrypted, and the Send it unencrypted checkbox](../images/settings-cloud-http-plain.webp)

What to enter for each: [SFTP](../sources.md#sftp-ssh), [SMB](../sources.md#smb--samba-windows-share-nas),
[WebDAV](../sources.md#webdav). A NAS share can also be mounted into the container as a plain folder: see
[a folder on the machine, or a NAS share](../setup-guide.md#a-folder-on-the-machine-or-a-nas-share). Passwords are
kept on the server, never shown again or written to logs ([where passwords are
kept](../sources.md#where-passwords-are-kept)).

</details>
