---
title: Back up your server
summary: Settings → Backup & restore: leave Protect with a password on, type a password twice, and tap Make a backup.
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
2. Under **Make a backup**, leave **Protect with a password** on, and type a password of at least 8 characters twice.
   Keep it in a password manager: without it the backup can't be opened, and nobody can get it back for you.
3. Tap **Make a backup**. Your browser saves a file like `forecast-backup-20261221-120000.tar.gz.enc`.
4. Copy it somewhere safe that isn't the server: a USB stick, another computer, or your cloud storage.

![Make a backup: what's in the file, Protect with a password turned on, the password typed twice, and the Make a backup button](../images/settings-backup.webp)

![After the download: a line under the Make a backup button with the saved file's name, to keep it somewhere safe and to remember its password](../images/settings-backup-downloaded.webp)

- **This file can unlock your server.** With a password it's encrypted (AES-256). With the password off, anyone who
  gets that file can sign in to your server and your photo storage.
- Make a new backup after big changes (new cameras, a new storage sign-in, a Teach session) and before an update.

**Only want someone to check the numbers?** **Download the history** on the same screen saves the forecast's data as a SQLite file with
cameras and properties only numbered: no names, notes, locations, photos, file names or keys. It has the times of your photos and visits, and
it can't be restored.

<details>
<summary>Nightly backups from a terminal (advanced)</summary>

![Protect with a password turned off, with the warning that anyone who gets this file can sign in to your server and your photo storage](../images/settings-backup-no-password.webp)

`docker compose exec forecast chforecast backup [DEST] [--keep N] [--encrypt | --password-file FILE]` makes the same
backup, safe while the server runs; `--keep N` deletes all but the newest N. Run it from a nightly timer, and copy
the files off the machine. Your `.env` file isn't in the backup: keep a copy of it yourself. Details:
[Backups](../setup-guide.md#backups).

</details>
