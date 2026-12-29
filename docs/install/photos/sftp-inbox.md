[Start](../start.md) › [Connect your photos](README.md) › **SFTP inbox**

# Copy photos from your phone or computer (SFTP inbox)

1. Open **Settings → Photos**, and under **SFTP inbox** turn on **Copy photos to this server at home**.
2. Save the password it shows: it's shown **once**. Missed it? **New password** makes another one.
3. In any SFTP app, connect to the server's address, port `2222`, user `upload`, with that password. Make one
   folder per camera and copy its photos in.

<img src="../../images/settings-sftp-password.webp" width="420" alt="The SFTP inbox turned on: port 2222, user name upload, the password shown once, New password, Add a key instead of a password, and the server's own key to compare">

**What you'll see:** the port, the user name and, once, the password. **Settings → Photos & storage** shows the address to
connect to, and each upload under **Copying now**.

**Home network only: never forward port 2222 on your router.**

<details>
<summary>Apps, safety and details</summary>

Android: a file manager with SFTP (e.g. Material Files or Solid Explorer). iPhone: FE File Explorer or Secure
ShellFish. Computer: WinSCP, FileZilla or Cyberduck. (Examples, none endorsed.) All details: [SFTP inbox](../../setup-guide.md#sftp-inbox-copy-from-your-phone-or-computer).
</details>

---

[← Back: other places](README.md) · [Next: pair the app →](../app/README.md)
