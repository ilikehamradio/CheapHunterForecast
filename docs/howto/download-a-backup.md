---
title: Back up your server
summary: Settings → Backup & restore: leave Protect with a password checked, type a password twice, and click Download a backup.
keywords: backup, download backup, password, encrypted, save settings, export
synonyms: save everything, back up my settings, make a backup, before update, protect my data, export my data
section: Backup and moving
order: 10
image: settings-backup.webp
disclaimers: secrets
---
Everything the server keeps (settings, properties, cameras, visits, share keys, your Teach labels, the admin access key
and your storage sign-ins) fits in one file. Your photos aren't in it, and neither are the models.

1. Open **Settings → Backup & restore**.
2. Leave **Protect with a password** checked, and type a password of at least 8 characters twice. Keep it in a
   password manager: without it the backup can't be opened, and nobody can get it back for you.
3. Click **Download a backup**. Your browser saves a file like `forecast-backup-20261221-120000.tar.gz.enc`.
4. Copy it somewhere safe that isn't the server: a USB stick, another computer, or your cloud storage.

![The Backup and restore card: what's in the file, Protect with a password checked, the password typed twice, the warning This file can unlock your server. Keep it somewhere safe. and Download a backup](../images/settings-backup.webp)

![After the download: under the Download a backup button, a green line Saved as forecast-backup-….tar.gz.enc. Copy it off this computer too, e.g. to a USB stick or your cloud storage.](../images/settings-backup-downloaded.webp)

- **This file can unlock your server.** With a password it's encrypted (AES-256). Uncheck the password and the
  warning turns red: anyone who gets that file can sign in to your server and your photo storage.
- Make a new backup after big changes (new cameras, a new storage sign-in, a Teach session) and before an update.

<details>
<summary>Nightly backups from a terminal (advanced)</summary>

![Protect with a password unchecked: the warning, now red, that anyone who gets this file can sign in to your server and your photo storage](../images/settings-backup-no-password.webp)

`docker compose exec forecast chforecast backup [DEST] [--keep N] [--encrypt | --password-file FILE]` makes the same
backup, safe while the server runs; `--keep N` deletes all but the newest N. Run it from a nightly timer, and copy
the files off the machine. Your `.env` file isn't in the backup: keep a copy of it yourself. Details:
[Backups](../setup-guide.md#backups).

</details>
