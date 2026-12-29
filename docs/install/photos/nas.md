[Start](../start.md) › [Connect your photos](README.md) › **Your own NAS**

# Your own NAS or computer (SFTP, SMB or WebDAV)

1. On the NAS, make a **user that can only read** the camera folder.
2. **Settings → Photos & storage → Add photo storage**. Under **Your own server or NAS** pick **Web folder (WebDAV)**, **SFTP**
   or **Windows share / NAS share (SMB)**.
3. Fill in the address, that user and its password (for SMB, the share too). Tap **Connect**, then
   [choose the folder](choose-folder.md) that holds your camera folders.

<img src="../../images/settings-cloud-sftp-fingerprint.webp" width="420" alt="The SFTP form for nas.example.lan, port 22, user trailcam, and the server's made-up fingerprint to compare, with the box It matches: trust this server, and Trust and connect">

**What you'll see:** for SFTP, the NAS's fingerprint the first time (compare it, check **It matches: trust this server** and tap **Trust and connect**); then your camera folders. An
`http://` address sends the password unencrypted: the form warns you, so use it only on your home network.

<details>
<summary>What to enter for each</summary>

[SFTP](../../sources.md#sftp-ssh) · [SMB](../../sources.md#smb--samba-windows-share-nas) ·
[WebDAV](../../sources.md#webdav) · [Use a limited login](../../sources.md#use-a-limited-login-recommended)
</details>

---

[← Back: other places](README.md) · [Next: choose the folder →](choose-folder.md)
