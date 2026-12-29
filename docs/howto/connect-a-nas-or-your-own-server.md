---
title: Connect a NAS or your own server (SFTP, SMB, WebDAV)
summary: Pick your kind of connection, fill in the address, user and password, and press Connect.
keywords: NAS, SFTP, SMB, samba, windows share, WebDAV, synology, own server, fingerprint
synonyms: photos are on my nas, connect synology, network drive, windows share, home server, file server, connect sftp
section: Photo source
order: 40
image: settings-cloud-sftp-fingerprint.webp
disclaimers: http, secrets, privacy
---
1. Open **Settings → Photos & storage → Add photo storage**.
2. Under **Your own server or NAS**, pick **Web folder (WebDAV)**, **SFTP (secure file transfer)** or
   **Windows share / NAS share (SMB)**.
3. Fill in the address, user name and password (or key). Use a separate login that can only read the camera
   folder, not your main password.
4. Press **Connect**. If it can't connect, it says why.
5. **SFTP:** the first press shows the server's fingerprint. Compare it with your NAS's, check **It matches: trust
   this server** only if it does, then press **Trust and connect**.
6. [Choose the folder](choose-the-photo-folder.md) that holds your camera folders.

![The SFTP form for a NAS, port 22, a user, the server's fingerprint to compare, It matches: trust this server, and Trust and connect](../images/settings-cloud-sftp-fingerprint.webp)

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
