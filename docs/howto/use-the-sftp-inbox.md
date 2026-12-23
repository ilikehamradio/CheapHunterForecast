---
title: Copy photos from your phone or computer (SFTP inbox)
summary: Turn on the SFTP inbox, save the password it shows once, then copy photos into one folder per camera with any SFTP app.
keywords: sftp inbox, sftp, upload, file manager, winscp, filezilla, port 2222, fingerprint
synonyms: copy photos over wifi, send photos from phone at home, sftp app, file transfer, winscp, filezilla, copy from laptop
section: Adding photos
order: 40
image: settings-sftp-password.webp
disclaimers: sftp-home, secrets, file-moves
---
1. Open **Settings → Photos → Keep photos on this server → SFTP inbox** and click **Turn on the SFTP inbox**.
2. Press **Copy** and save the password: it's shown **once**.
3. In any SFTP app, connect to the server's home-network address, port `2222`, user `upload`, with that password.
4. The first time, the app shows the server's fingerprint (`SHA256:...`): accept it only if it matches the one in
   Settings.
5. Make one folder per camera (for example `North feeder`) and copy that camera's photos into it.
6. Disconnect. The photos move into your photo library, and the **Import** card shows each upload.

![Settings, SFTP inbox, right after turning it on: the password, shown once, with a Copy button](../images/settings-sftp-password.webp)

- **Home network only: never forward port 2222 on your router.**
- Access is upload only: nothing can be read back or deleted except what you just uploaded.
- **Make a new password** stops the old one and closes open connections at once.

<details>
<summary>Apps and details</summary>

![The SFTP inbox's connection details](../images/settings-sftp-connect.webp)

Android: a file manager that speaks SFTP (e.g. Material Files or Solid Explorer). iPhone: FE File Explorer or
Secure ShellFish (the Files app can't do SFTP). Computer: WinSCP, FileZilla or Cyberduck, or the Linux file manager.
These are examples of free apps, in no order; none is endorsed. Instead of a password you can paste a public key
(**Add key**) and then **Turn off the password**. Access is upload only by default; "Read and write inside the
inbox" lets the SFTP app also read, rename and delete inside the inbox, never elsewhere. The inbox's login and host
key are in backups, so a restored server keeps its fingerprint. Five wrong passwords from one address lock it out for 15 minutes.
All details: [SFTP inbox](../setup-guide.md#sftp-inbox-copy-from-your-phone-or-computer).

</details>
