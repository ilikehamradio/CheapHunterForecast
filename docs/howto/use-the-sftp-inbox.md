---
title: Copy photos from your phone or computer (SFTP inbox)
summary: Turn on the SFTP inbox, save its password (it shows once), then copy photos into one folder per camera with any SFTP app.
keywords: sftp inbox, sftp, upload, file manager, winscp, filezilla, port 2222, fingerprint
synonyms: copy photos over wifi, send photos from phone at home, sftp app, file transfer, winscp, filezilla, copy from laptop
section: Adding photos
order: 40
image: settings-sftp-password.webp
disclaimers: sftp-home, secrets, file-moves
---
1. Open **Settings → Photos**. Under **SFTP inbox**, turn on **Copy photos to this server at home**.
2. Save the password it shows: it's shown **once**. Missed it? **New password** makes another one.
3. In any SFTP app, connect to the server's home-network address, port `2222`, user `upload`, with that password.
4. The first time, the app shows the server's fingerprint (`SHA256:...`): accept it only if it matches the one in
   Settings.
5. Make one folder per camera (for example `North feeder`) and copy that camera's photos into it.
6. Disconnect. The photos move into your photo storage, and **Settings → Photos & storage** shows each copy.

![Settings, SFTP inbox, turned on: port 2222, user name upload, the password shown once, New password, Add a key instead of a password, and the server's own key to compare](../images/settings-sftp-password.webp)

- **Home network only: never forward port 2222 on your router.**
- Access is upload only: nothing can be read back or deleted except what you just uploaded.
- **New password** stops the old one and closes open connections at once.

<details>
<summary>Apps and details</summary>

**Settings → Photos & storage** has the address, port, user and fingerprint, each with a copy button:

![The SFTP inbox's connection details: address, port, user and server fingerprint, each with a copy button](../images/settings-sftp-connect.webp)

Android: a file manager that speaks SFTP (e.g. Material Files or Solid Explorer). iPhone: FE File Explorer or
Secure ShellFish (the Files app can't do SFTP). Computer: WinSCP, FileZilla or Cyberduck, or the Linux file manager.
These are examples of free apps, in no order; none is endorsed. Instead of a password you can paste a public key
(**Add a key instead of a password**, then **Add the key**) and then **Turn the password off**. The inbox's login and
host key are in backups, so a restored server keeps its fingerprint. Five wrong passwords from one address lock it out
for 15 minutes.
All details: [SFTP inbox](../setup-guide.md#sftp-inbox-copy-from-your-phone-or-computer).

</details>
