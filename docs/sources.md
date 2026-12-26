# Photo sources

The server reads your trail-camera photos from **every storage you connect, at the same time**: a folder on the
server, a NAS, an S3 bucket, a cloud drive. The first one is set by `PHOTO_SOURCE` in `.env` (only a starting
value) or in the web app (**Settings → Photos → Photo source**); add more in **Settings → Photos → Folders &
cameras** ([Several storages at once](#several-storages-at-once)). It only lists and reads files. The exceptions are
**Upload photos**, SD-card import and the SFTP inbox, which add new photos to your [default
storage](#the-default-storage) after you accept a warning ([Giving the server write access](write-access.md)); they
never overwrite, move or delete anything.
It checks for new photos every `POLL_MINUTES` (default 5).

| `PHOTO_SOURCE` | Where photos come from |
|---|---|
| `local:/photos` | A folder on the machine, mounted read-only (`PHOTO_DIR` in `.env`). The default. |
| `rclone:<connection>:<folder>` | Your own server or NAS (SFTP, SMB, WebDAV), Nextcloud or ownCloud (an app password or a share link), S3-compatible or Backblaze B2 storage (a key for one bucket: read-only, or able to write and delete there if you use [Upload photos or move loose photos](write-access.md)), or Google Drive or OneDrive (read-only sign-in), connected in the web app. The server uses [rclone](https://rclone.org/) for this; you never have to. |

That's the whole list, on purpose: see [Why only these?](#why-only-these)

## How to lay out the folders

- **One folder per camera.** The top folder's name is the camera's id: `water/`, `creek/`, `ridge/`. Folders
  inside it are fine (`water/2026-11-02/...`).
- Card dumps named by date (`10-03-2026/`) and photos at the top level belong to camera `main`.
- Only `.jpg` and `.jpeg` files are read. Folders starting with `.` or `_` are skipped, so `_trash/` or `_old/` are
  ignored.
- Copying the same card twice is fine: duplicates are detected and counted once.
- You can give a camera a display name later (API: `PATCH /api/v1/cameras/<id>`); the folder name stays the id.
- The web app's folder picker shows how a folder would be read as cameras before you use it, warns when everything
  sits inside one extra wrapper folder, and when you move the source one folder up or down it can keep the results
  of photos already processed instead of reading them again ([user guide](howto/change-the-photo-folder.md)).

## Several storages at once

**Settings → Photos → Folders & cameras** lists every storage the server reads, each in its own box headed with
where it is (**On your NAS (SMB)**, **On Wasabi (S3)**, **On this server**), and each folder at the top of it with
its storage in front (**NAS › creek**), so folders with look-alike names on two storages aren't mixed up.

<details><summary>How do I add a storage?</summary>

**Add a storage**, at the bottom of the card, opens the folder picker. Pick the folder that holds the camera
folders and press **Also read ‘…’ (add it as a storage)**. Its folders start checked, so they're read right away.
(**Use ‘…’ instead of the default storage** replaces it instead.) Connect the service first, the same as
for the first storage ([Connecting in the web app](#connecting-in-the-web-app-easiest)).

</details>

<details><summary>Which camera is a folder from?</summary>

Next to each folder, pick its camera: a camera that's here already, **New camera "…"** named like the folder, or
**New camera…** with a name you type. The list under the storages, **Save will do this:**, says what **Save
changes** does, storage included (**NAS › WaterHole2 → Water hole: 12 photos move there**). Photos that move keep
their results and aren't checked again. A folder you don't change is read as the camera named like it.

</details>

<details><summary>What if two storages hold the same photos?</summary>

The same folder on two storages (a cloud copy of your NAS, say) is one camera. Pick its camera on one storage and
the other storage's copy follows, photos and results included. A photo that's in both (same camera time and size)
is counted once, in the forecast, the stats and every camera list. To keep a copy as a camera of its own, pick
another camera for it in its own storage's box.

</details>

<details><summary>How do I stop reading a folder, or a whole storage?</summary>

Uncheck the folder and press **Save changes**: its photos aren't read any more (the ones already here stay). For a
whole storage, **Stop reading** in its box (**Read again** undoes it), or **Remove…**, which asks whether to keep
the photos already here or remove them with their sightings. Your storage itself is never changed.

</details>

<details><summary>What if one storage isn't answering?</summary>

Its box says **Not answering since …** with the reason, its photos and results stay, and the other storages are
read as usual. New photos there are read when it answers again.

</details>

<details><summary>The same card is on two storages. Is it counted twice?</summary>

No. A photo from the same camera with the same time and size is a duplicate wherever it is, and it's counted once.

</details>

### The default storage

With more than one storage, one is the **default** (marked **Default** in its box): new SD-card imports, photos from
the SFTP inbox, and uploads with no other choice go there. **Make default** in another box moves it. With one
storage there's nothing to pick: it's the default.

<details><summary>What happens to an SD card or SFTP upload?</summary>

The photos are copied to this server only for a moment, then sent to the default storage, into
`<camera>/<date>/`, exactly as if you had copied them there by hand. Each file is checked on the storage (its size)
before the copy on the server is deleted, and nothing there is overwritten (a name that's taken gets `~2`). Then
the server reads and checks them from there, like every other photo.

</details>

<details><summary>What if the default storage can't take them?</summary>

If it can only be read (a read-only login, Google Drive, OneDrive, a share link), isn't answering, or its write
warning isn't accepted yet, the photos wait on this server and the Status and Folders & cameras cards say why in
plain words. The server tries again on every check for new photos. Nothing is lost.

</details>

<details><summary>What if the default storage is removed or stopped?</summary>

The next storage that can take writes becomes the default, and the card says so in a note at the top (**The
default storage is now …**) until you press **OK**. It never changes without telling you.

</details>

## Why only these?

The server has to keep whatever you give it (a password, a key, a sign-in) so it can check for new photos on its
own. If the server is ever lost, stolen or broken into, that access goes with it. So it only connects where **you
can give limited, cancelable access**:

- **Your own hardware** (a NAS, a Raspberry Pi, a PC on your network): you make a user that can only read the
  camera folder, and delete it whenever you like.
- **Nextcloud and ownCloud:** an **app password** you cancel on its own, or a **share link** its owner can protect
  with a password, give an expiry date, or cancel.
- **S3-compatible and Backblaze B2 storage:** a **key that can only read one bucket**, deleted with one click.
- **Google Drive and OneDrive:** a sign-in that asks for **read-only** access, which you cancel in your Google or
  Microsoft account (each section below says where). Your password never reaches the server.

Services that can only give the server your whole account (your main password, or a sign-in that can change and
delete files) aren't offered: Dropbox, MEGA, Filen, Box, pCloud, Koofr, Jottacloud, Yandex Disk, Zoho WorkDrive and
the rest, and also Seafile, FTP/FTPS, Azure, Google Cloud Storage, Hadoop (HDFS), public bucket links, Pixeldrain
and Internet Archive links. The server refuses them itself, not just the web app. Photos there? Sync or copy the
camera folder to one of the places above (for example to a NAS with the service's own app), then connect that.

**Already connected one of them** with an older version, or by hand? See
[Connections from before](#connections-from-before).

## Local folder or NAS share

In `.env`:

```sh
PHOTO_SOURCE=local:/photos
PHOTO_DIR=/mnt/nas/trailcam      # the host folder; docker-compose.yml mounts it read-only at /photos
```

Then `docker compose up -d`. For a NAS share, mount it on the host first, or connect it in the web app instead
([SMB](#smb--samba-windows-share-nas), [SFTP](#sftp-ssh) or [WebDAV](#webdav)): then nothing is mounted on the
host.

## Connecting in the web app (easiest)

Open the web app → **Settings → Photos → Photo source → Choose your storage**. It asks **Where are your
trail-camera photos?** with three big tiles: **Google Drive** and **OneDrive** (read-only sign-ins) and **On this
computer** (a drive plugged into it, a folder on it, or SD-card import: see [Storage on the server](setup-guide.md#7-storage-on-the-server-drive-sftp-inbox-sd-cards)).
Everything else is folded under **More choices for tech folks (NAS, Nextcloud, SFTP, S3…)**:
**[Paste a share link](#paste-a-share-link)** (Nextcloud or ownCloud), the SFTP inbox, **Your own server or NAS** (a
web folder (WebDAV), SFTP, a Windows or NAS share (SMB)), **Nextcloud or ownCloud** and **Bucket storage (S3)**
(S3-compatible, Backblaze B2). You pick one and fill in plain boxes; the
server sets up the connection itself. No terminal, no config file. The full walkthrough, with screenshots and from a
server with no photo folder (including Portainer), is in the setup guide:
[Photos from cloud storage](setup-guide.md#photos-from-cloud-storage). In short:

![Where are your trail-camera photos? Three big tiles: Google Drive, OneDrive and On this computer, and More choices for tech folks (NAS, Nextcloud, SFTP, S3…) folded below](images/settings-storage-picker.webp)

![More choices for tech folks, opened: Paste a share link, then the groups On this server (the SFTP inbox), Your own server or NAS (WebDAV, SFTP, SMB), Nextcloud or ownCloud and Bucket storage (S3-compatible, Backblaze B2), each with a one-line description, and "Why only these?"](images/settings-storage-picker-more.webp)

- **Google Drive and OneDrive:** click **Sign in with ...**, then **Open the ... sign-in page**, sign in and choose
  Allow. Your browser then lands on a `http://localhost:53682/...` address that doesn't load. That's expected: copy
  the whole address from the address bar, paste it into the box and click **Finish**. (The server has no browser of
  its own, so this is how the approval gets back to it.) Your password never reaches the server, and the sign-in is
  read-only.
- **Everything else:** fill in the form ([what to enter for each](#what-to-enter-for-each-provider)) and click
  **Test connection**. The server signs in and lists the top folders; if that fails it says why in plain words,
  what to do next, and keeps nothing.
- Then **Open ›** your way to the folder whose subfolders are your cameras, click **Use '…' (this folder)** to see
  how its photos would be read as cameras, and **Use '…' instead of the default storage** (or **Also read '…' (add it
  as a storage)** to keep reading your other storages too)
  ([how the picker works](howto/choose-the-photo-folder.md)).

### Change a connection

A password changed, the server moved, or a new key? **Change** next to the connection in **Settings → Photos →
Photo source** fixes it in place. The connection keeps its place as your photo source, so no photo is processed
again and the cameras stay as they are.

- **Password and key connections** (SFTP, SMB, WebDAV, Nextcloud, ownCloud, S3-compatible, Backblaze B2): the form
  you made it with opens, filled in with what's saved. Passwords, keys and secrets aren't shown: their boxes say
  "saved: leave blank to keep it". Type a new one to replace it, or check **Remove the saved one** (for example to
  switch SFTP from a password to a key). For SFTP, a different server or port means confirming that server's key
  fingerprint again, as the first time.
- **Share links:** paste a new link if the share was made again (you accept the [public link
  warning](#public-share-links-read-this-first) again), or type a new link password, or both.
- **Google Drive and OneDrive:** sign in again (another account, a changed password, or your own app). The old
  sign-in is replaced only once the new one works.

**Test and save** tests the connection first, with one listing. If that fails, it says why and keeps the saved
settings as they were. Then press **Sync photos with storage** (Settings → Advanced) if the photos are in other places now
([how it works](howto/sync-photos-with-storage.md)).

With a connected source, `PHOTO_DIR` in `.env` can stay empty: nothing from the host is mounted then. Each
service's terms, and what the server sends, are in
[data-sources.md](data-sources.md#cloud-storage-through-rclone).

### Read-only is best

**Read-only is the default and the safest choice.** To find and check your photos, the server only lists folders
and reads photos: it never moves, changes or deletes anything, and it
asks rclone for nothing more (`lsjson` to list; to read, one `rclone serve http --read-only` on 127.0.0.1 inside
the server, which keeps a single connection to your storage open and refuses every write, with `cat` for a photo
newer than its folder listing). It reads at most 2 photos at once from SFTP and 4 from the others (Settings → Advanced →
Detection and counting → Expert settings), and for SFTP rclone itself opens no more connections than that. Even so, give it the least it needs, so a leaked
password can't harm your photos:

- a **read-only user, app password, share or key** (each section below says how);
- **only the camera folder** where you can limit it (a dedicated share, bucket, or user home).

Where rclone has a setting for it, the connection is also set up read-only or quiet: Google Drive and OneDrive ask
for read-only permission (Drive `scope = drive.readonly`; OneDrive
`access_scopes = Files.Read Files.Read.All Sites.Read.All offline_access`), SFTP runs no shell commands on your
server and checks no hashes (`shell_type = none`, `disable_hashcheck = true`), and S3 never tries to create the
bucket (`no_check_bucket = true`). WebDAV, SMB and B2 have no such switch in rclone: there the read-only login is
what enforces it.

With a read-only login or key, everything works except **Upload photos** and **moving loose photos into a
folder**: each says why it can't write there. [Write access](#write-access-for-upload-photos) says what to change if
you want them.

### Write access for Upload photos

Two features (owner only) write to your storage, and nothing else in the server ever does:

- **Upload photos** adds the photos you upload as new files in `<camera>/<date>/` inside your photo folder, with
  one `rclone copyto --ignore-existing` per photo. It never overwrites, renames, moves or deletes anything.
- **Moving loose photos into a folder** ([Loose photos at the top](install/tidy/README.md)), only when you say yes,
  manages your files: it copies each loose photo or trail-cam video at the top of the storage into the folder you
  pick, checks the copy, then **deletes the original**. It never overwrites anything.

Neither writes anything until you've accepted the [write-access warning](write-access.md) for that storage.

**Do you want the server to write to this storage?**

- **No:** keep the read-only login or key. That's the safest choice, and everything else works.
- **Yes:** make a backup of the photo folder first, then give the login or key **read, write and delete, in that
  one folder, share or bucket only**. Moving files needs delete; uploads only add files, but use the same login.
  If you're unsure, give the server a separate folder, share or bucket of its own. It's your storage and your
  responsibility, and the software comes with no warranty ([LICENSE](../LICENSE), sections 15 and 16).

| Service | Read, write and delete, in one place only |
|---|---|
| S3, Wasabi, MinIO and other S3-compatible storage | Add `s3:PutObject` and `s3:DeleteObject` on that bucket only to the key's policy ([AWS](#amazon-s3-aws), [Wasabi](#wasabi)). |
| Backblaze B2 | An application key for that bucket only, type **Read and Write** (it includes `writeFiles` and `deleteFiles`) ([B2](#backblaze-b2-key)). |
| Cloudflare R2 | An **Object Read & Write** token for that bucket only ([R2](#cloudflare-r2)). |
| SFTP, SMB, WebDAV (also Nextcloud, ownCloud) | A user with **read and write** (including delete) permission on the photo folder only, never your main account. |
| Google Drive, OneDrive | Not possible: their sign-ins stay **read-only**, so uploads can't be saved there. Copy photos there yourself, or keep photos on the server ([Your storage is read-only](install/upload/read-only.md)). |
| A shared link, a folder mounted into the server | Not possible: both are read-only. |

You can also keep the read-only connection for reading and add a second one that can write to the same folder,
then pick it under **Upload photos → Save with** ([step by step](install/upload/write-access.md)).

### Use a limited login (recommended)

Every form that asks for a password or a secret key shows one line about this, with a **How?** link here. The idea:
don't give the server your main password. Give it a separate login that can only read the camera photos. If the
server is ever lost, stolen or broken into, you cancel just that one login, and your main account and your other
files stay safe.

| Service | The limited login to use |
|---|---|
| Nextcloud | An **app password** ([how](#nextcloud)). For only the camera folder, share it read-only with a separate user and connect as that user, or use a [share link](#paste-a-share-link). |
| ownCloud | An **app password** ([how](#owncloud)), or a separate user with a read-only share. |
| WebDAV | A user that can only read the photo folder. |
| SFTP | A **read-only user** limited to the photo folder, signing in with a **key** instead of a password ([SFTP](#sftp-ssh) says how). |
| SMB (Windows or NAS share) | A **read-only user** on the camera share. |
| S3, Backblaze B2 and other bucket storage | A **read-only key limited to the one bucket** ([AWS, Backblaze B2 and Cloudflare R2 step by step](#s3-compatible-storage)). |
| Google Drive, OneDrive | Nothing to make: the sign-in is read-only, and you can cancel it in your account ([Google Drive](#google-drive-read-only), [OneDrive](#onedrive-read-only)). |

For **Upload photos** and **moving loose photos into a folder**, the same login can also write and delete, in that
folder only: see [Write access](#write-access-for-upload-photos).

Why this matters: the server has to be able to use what you give it, so it can't lock it away from itself. See
the next section.

### Where passwords are kept

In plain words: saved passwords are **scrambled** in the server's settings file, and only the server can read that
file. Scrambling is **not strong encryption**: anyone who gets a copy of the file can unscramble them. That's why a
[limited login](#use-a-limited-login-recommended) matters.

The details: passwords, keys and tokens are stored only on your server, in `data/rclone/rclone.conf` (mode 0600, in
a folder only the server can open). Passwords are written **obscured**, the way rclone requires (`rclone obscure`).
Obscuring is **not encryption**: it only keeps a password from being read at a glance, and anyone who can read the
file can turn it back with `rclone reveal`. Access keys, tokens and S3/B2 secrets are stored as rclone keeps them, in
the clear. So treat `/data` and every backup as secret. A backup includes `rclone.conf` and `rclone/ssh/` (SFTP
keys) and is written readable only by its owner. Backups from the web app are **encrypted with your password by
default** (AES-256; "Protect with a password" starts checked); `chforecast backup` in a terminal encrypts when you add
`--encrypt` or `--password-file`. The web app never shows a saved secret again (a saved
password shows as `••••••••`), the API never returns one, and they're taken out of error messages and logs.

## What to enter for each provider

The forms in **Settings → Photos → Photo source**. The server names each connection itself (shown nowhere but in
`PHOTO_SOURCE`, as `rclone:<name>:<folder>`); the web app shows the service, the account or address, and the folder.

### Nextcloud

| Field | What to enter |
|---|---|
| Server address | Your Nextcloud's WebDAV address: `https://cloud.example.com/remote.php/dav/files/USER/`. Find it in the Files app → **Files settings** (bottom left) → **WebDAV**. It must end in `/remote.php/dav/files/<your user>/`. |
| User name | Your Nextcloud user name (as in that address). |
| App password | An app password made for this server (below), never your login password. |

**Make an app password:**

1. In Nextcloud, click your picture (top right) → **Personal settings** → **Security**.
2. Under **Devices & sessions**, type a name in **App name**, e.g. `trail-cam forecast`, and click **Create new app
   password**.
3. Copy the password it shows (it's shown once) into the form's **App password** box.

To cancel it later: the same page, the **...** next to that name → **Revoke**. Only this server loses access; your
own password and other devices keep working. An app password also works with two-factor sign-in.

Nextcloud app passwords can't be limited to reading, so for the least access, share only the camera folder with a
separate Nextcloud user (read-only share) and connect as that user, or use a [share link](#paste-a-share-link).
Connected as rclone's `webdav` backend with `vendor = nextcloud`.

### ownCloud

Like Nextcloud: the address from the Files app's settings (gear, bottom left) → **WebDAV**, usually
`https://cloud.example.com/remote.php/dav/files/USER/` (older servers: `.../remote.php/webdav/`), your user name, and
an **app password**: **Settings → Security → App passwords** (on some versions "App passcodes"), type a name and
click **Create new app passcode**. Revoke it on the same page. A read-only share to a separate user limits it to the
camera folder. rclone `webdav` with `vendor = owncloud`.

### WebDAV

Any other WebDAV server: a NAS's WebDAV service (Synology, QNAP, TrueNAS...), Apache or nginx WebDAV, and so on.
Enter the full address of the folder (`https://dav.example.com/photos/`), and either a user name and password or a
**bearer token**. Use a user that can only read the camera folder. rclone `webdav` with `vendor = other`.

**Unencrypted addresses.** An `http://` address sends your password and every photo unencrypted. The form warns
before allowing it: milder for a private or local IP address (your home network), strongly for anything else
(across the internet). It connects only after you check **Send it unencrypted**. Prefer `https://`. The same applies
to Nextcloud, ownCloud, an `http://` S3 endpoint and an `http://` share link.

![The WebDAV form with the address http://192.168.1.20/photos/: a red notice that the password and photos travel unencrypted on the home network, and the "Send it unencrypted" checkbox](images/settings-cloud-http-plain.webp)

### SFTP (SSH)

| Field | What to enter |
|---|---|
| Server, Port | Your server's name or IP address, and its SSH port (22 unless you changed it). No `sftp://`. |
| User name | The account to sign in as. |
| Password **or** Private key | Either the password, or a private key: paste it, or load it with **Load from a file…** (OpenSSH format, `-----BEGIN OPENSSH PRIVATE KEY-----`; a PuTTY `.ppk` key must be exported to OpenSSH format with PuTTYgen first). Never the `.pub` file. |
| Key passphrase | Only if the key has one. |

**Checking the server's fingerprint.** SSH servers prove who they are with a host key. The first time, the server
reads that key and shows its fingerprint, e.g. `SHA256:swc8lhbOCNzdZY7c53CKuwrp66ntLWjF3H6T/TtnsB0`, before it sends
any password. Compare it with the one your server reports:

```sh
ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub      # on the SFTP server (or ..._ecdsa_key.pub, ..._rsa_key.pub)
```

A NAS often shows it in its SSH or SFTP settings, and your own computer showed it too the first time you connected
with `ssh` (and keeps it in `~/.ssh/known_hosts`). If they match, check **It matches: trust this server**. The key is
then saved for this connection (a `known_hosts` file in `data/rclone/ssh/`), and from then on rclone refuses any
other key: someone on the network pretending to be your server gets nothing. This is "trust on first use", but only
after you've confirmed it, never by switching host-key checking off. If they don't match, stop: you may be talking
to the wrong machine. If you reinstall the server or change its key on purpose, remove the connection and add it
again to confirm the new fingerprint.

A private key is kept in `data/rclone/ssh/<name>.key` (mode 0600), named in rclone.conf as
`${RCLONE_CONFIG_DIR}/ssh/<name>.key` so a restored backup still finds it. It is never shown or returned. Best: a
**separate account that can only read** the camera folder, or an SFTP-only account (for OpenSSH, a `Match User`
block with `ForceCommand internal-sftp -R`, read-only). The server runs no shell commands on the SFTP server.

### SMB / Samba (Windows share, NAS)

| Field | What to enter |
|---|---|
| Server | The NAS or PC's name or IP address. |
| Share | The share's name (e.g. `photos`). Leave it empty to pick from the server's shares. |
| User name, Password | An account on that machine. Empty for guest access. |
| Domain or workgroup | Usually `WORKGROUP`, or your Windows domain. Optional. |
| Port | 445 unless changed. |

This connects to the share directly, so you don't need to mount it on the host and set `PHOTO_DIR`; both work.
On a NAS (Synology, QNAP, TrueNAS, Unraid...), create a user with **read-only** permission on the camera share and
use that; delete the user to cancel. SMB2/3 is used, as rclone's `smb` backend supports; SMB1 is not.

### S3-compatible storage

| Field | What to enter |
|---|---|
| Provider | Amazon S3, Cloudflare R2, MinIO, Wasabi, DigitalOcean Spaces, Hetzner, IDrive e2, Scaleway, Synology C2, Ceph, Storj, or **Other** for anything else S3-compatible (Backblaze B2's S3 address, Garage, SeaweedFS...). |
| Endpoint | Not needed for Amazon S3. Otherwise your provider's S3 endpoint, e.g. Cloudflare R2: `https://<account id>.r2.cloudflarestorage.com`; Backblaze: `s3.us-west-004.backblazeb2.com`; Wasabi: `s3.us-east-1.wasabisys.com`; MinIO on your network: `https://minio.example.lan:9000`. |
| Region | Your bucket's region (`us-east-1`...). R2: `auto`. Often optional. |
| Access key ID, Secret access key | A key limited to **this one bucket**: read-only (the default, safest), or read, write and delete in that bucket if you use Upload photos or move loose photos (below). |
| Bucket | Start the folder picker in this bucket (needed when the key can't list buckets, which a limited key usually can't). |

#### Amazon S3 (AWS)

A read-only key for one bucket:

1. In the AWS console, open **IAM → Users → Create user**. Name it e.g. `trailcam-forecast`; it needs no console
   access.
2. On **Set permissions**, choose **Attach policies directly → Create policy → JSON**, paste this with your bucket's
   name in place of `BUCKET`, and save it (e.g. `trailcam-read-only`), then attach it to the user:

   ```json
   {
     "Version": "2012-10-17",
     "Statement": [
       {"Effect": "Allow", "Action": "s3:ListBucket", "Resource": "arn:aws:s3:::BUCKET"},
       {"Effect": "Allow", "Action": "s3:GetObject", "Resource": "arn:aws:s3:::BUCKET/*"}
     ]
   }
   ```

   **For Upload photos and moving loose photos** (read, write and delete, in this bucket only), use this policy
   instead. It adds `s3:PutObject` and `s3:DeleteObject`, on this bucket only:

   ```json
   {
     "Version": "2012-10-17",
     "Statement": [
       {"Effect": "Allow", "Action": "s3:ListBucket", "Resource": "arn:aws:s3:::BUCKET"},
       {"Effect": "Allow", "Action": ["s3:GetObject", "s3:PutObject", "s3:DeleteObject"], "Resource": "arn:aws:s3:::BUCKET/*"}
     ]
   }
   ```

3. Open the user → **Security credentials → Create access key** → **Application running outside AWS**. Copy the
   **Access key ID** and **Secret access key** (shown once) into the form, with Provider **Amazon S3**, your region
   and the bucket name.

To cancel: the user's **Security credentials** → the key → **Deactivate**, then **Delete**.

#### Wasabi

1. In the Wasabi console, open **Policies → Create Policy**. Name it e.g. `trailcam-read-only`, paste this with
   your bucket's name in place of `BUCKET`, and save it:

   ```json
   {
     "Version": "2012-10-17",
     "Statement": [
       {"Effect": "Allow", "Action": "s3:ListBucket", "Resource": "arn:aws:s3:::BUCKET"},
       {"Effect": "Allow", "Action": "s3:GetObject", "Resource": "arn:aws:s3:::BUCKET/*"}
     ]
   }
   ```

   **For Upload photos and moving loose photos** (read, write and delete, in this bucket only), use this one instead (e.g. `trailcam-upload`):

   ```json
   {
     "Version": "2012-10-17",
     "Statement": [
       {"Effect": "Allow", "Action": "s3:ListBucket", "Resource": "arn:aws:s3:::BUCKET"},
       {"Effect": "Allow", "Action": ["s3:GetObject", "s3:PutObject", "s3:DeleteObject"], "Resource": "arn:aws:s3:::BUCKET/*"}
     ]
   }
   ```

2. Open **Users → Create User**. Name it e.g. `trailcam-forecast`, check **Programmatic (create API key)** only (no
   console access), and on the policies step attach only the policy above.
3. Copy the **Access Key** and **Secret Key** (shown once) into the form, with Provider **Wasabi**, your bucket's
   **region endpoint** (for a bucket in `us-east-2`: `s3.us-east-2.wasabisys.com`; the bucket's page shows its
   region), that region, and the bucket name.

To cancel: **Users** → the user → **Access Keys** → delete the key (or delete the user).

#### Backblaze B2 key

A read-only application key for one bucket:

1. In Backblaze, open **Application Keys → Add a New Application Key**.
2. Name it, set **Allow access to Bucket(s)** to your camera bucket (not "All"), and **Type of Access** to
   **Read Only**. Click **Create New Key**.
3. Copy the **keyID** and **applicationKey** (shown once). Use them in the [Backblaze B2](#backblaze-b2) form, or in
   this form with Provider **Other**, the endpoint shown on the bucket's page (`s3.<region>.backblazeb2.com`), the
   keyID as access key ID and the applicationKey as secret key.

**For Upload photos and moving loose photos** (read, write and delete, in this bucket only): the same steps, with
**Type of Access** set to **Read and Write**, still limited to your camera bucket. Keep your own backup of the bucket
(B2's lifecycle settings can also keep earlier versions of deleted files for a while).

To cancel: **Application Keys** → **Delete** next to that key.

#### Cloudflare R2

A read-only API token for one bucket:

1. In the Cloudflare dashboard, open **R2 → Manage API tokens → Create API token** (an account or user API token).
2. Set **Permissions** to **Object Read only**, and under **Specify bucket(s)** apply it to your camera bucket only.
   Create it.
3. Copy the **Access Key ID** and **Secret Access Key** (shown once) into the form, with Provider **Cloudflare R2**,
   the endpoint `https://<account id>.r2.cloudflarestorage.com` (shown with the token), region `auto` and the
   bucket name.

To cancel: **Manage API tokens** → the token → **Delete**.

**For Upload photos and moving loose photos:** the same steps with **Object Read & Write**, still for your camera
bucket only. Keep your own backup of the bucket. Otherwise keep the read-only token: everything but those two
works.

**Others:** MinIO, a user or access key with the `readonly` policy (or a policy limited to the bucket). Whatever the
provider: list and read on one bucket, nothing more; for Upload photos and moving loose photos add `s3:PutObject` and `s3:DeleteObject`, on that bucket only.

### Backblaze B2

The **Key ID** and **Application key** of an application key restricted to your bucket, with **Read Only** access,
or **Read and Write** on that bucket only for Upload photos and moving loose photos ([steps above](#backblaze-b2-key)). Optionally the bucket name, to start there. rclone's `b2` backend.

### Google Drive (read-only)

Pick **Google Drive** and sign in. The server asks Google only for **read-only** access to your files
(`drive.readonly`): it can list and read, never change or delete. So **Upload photos** can't save there. Your Google password never reaches the server.

![The Google Drive sign-in form: read-only, how to cancel the access in your Google Account, and the recommended own Google sign-in app with client ID and secret boxes](images/settings-cloud-drive-start.webp)

**To cancel the access** at any time: open your [Google Account](https://myaccount.google.com/) → **Security** →
**Your connections to third-party apps & services** (called "third-party access" in places), pick **rclone** (or
your own app's name, below) → **Delete all connections**. The server can't read anything after that; remove the
connection in **Settings → Photos → Photo source** too.

rclone's built-in Google client is shared by every rclone user and gets slowed down at busy times, and rclone's
docs say it [is being retired and stops working during 2026](https://rclone.org/drive/#making-your-own-client-id).
Make your own client (below) and paste its client ID and secret under **Advanced: your own Google sign-in app**.
Left empty, rclone's shared client is used for as long as it works.

#### Your own Google OAuth client

It's free, takes about ten minutes, and is used only by you. Follow
[rclone's guide](https://rclone.org/drive/#making-your-own-client-id) for the details; in short, in the
[Google Cloud console](https://console.cloud.google.com/), signed in with your own Google account:

1. Create a project (or pick one), and [enable](https://support.google.com/googleapi/answer/6158841) the
   **Google Drive API** for it (**APIs & Services → Library**).
2. **Google Auth platform → Branding / Audience:** set up the consent screen
   ([Google's guide](https://developers.google.com/workspace/guides/configure-oauth-consent)). Choose **External**,
   give it any name, and add your own address under **Test users**. Under **Data Access**, add the scope
   `https://www.googleapis.com/auth/drive.readonly` (read-only; it's the scope the server asks for).
3. **Google Auth platform → Clients → Create client**, application type **Desktop app**
   ([Google's guide](https://developers.google.com/workspace/guides/create-credentials#desktop-app)). Copy the
   **Client ID** (it ends in `.apps.googleusercontent.com`) and the **Client secret**. A Desktop app client needs no
   redirect URI: rclone's `http://localhost:53682/` works as is.
4. **Audience → Publish app.** While the app is left "In testing", Google makes the sign-in expire after a week.
   Published but unverified is fine for your own use: Google shows a "Google hasn't verified this app" warning on
   the sign-in page, which you can pass (**Advanced → Go to ...**), as it's your own app.
5. In the web app, pick **Google Drive**, paste the client ID and secret under **Advanced: your own Google
   sign-in app**, and click **Sign in with Google Drive**. The sign-in is still Google's own page in your own
   browser. In your Google Account, the access then shows under your own app's name.

The secret is stored only in `data/rclone/rclone.conf` (mode 0600), as rclone keeps it. The web app shows only
the start of the client ID and `••••••••` for the secret, and the API never returns it. To move a Drive connection
made with rclone's shared client to your own: connect again under a new name with your client, pick the same
folder and **Use '…' instead of the default storage**, then remove the old one.

### OneDrive (read-only)

Pick **OneDrive** and sign in. The server asks Microsoft only for **read-only** access
(`Files.Read Files.Read.All Sites.Read.All offline_access`): it can list and read your files, never change or delete
them. So **Upload photos** can't save there. Your Microsoft password never reaches the server.

![The OneDrive sign-in form: read-only, how to cancel the access in your Microsoft account, and an optional own app ID](images/settings-cloud-onedrive-start.webp)

![Step two of the sign-in: three numbered instructions, a button to open the sign-in page, and a box to paste the localhost:53682 address into, with a Finish button](images/settings-cloud-signin-finish.webp)

**To cancel the access** at any time: a personal Microsoft account, [account.microsoft.com](https://account.microsoft.com/)
→ **Privacy** → **Apps and services** (the apps that can access your data) → **rclone** (or your own app's name) →
**Remove these permissions**. A work or school account: **My Apps** (myapps.microsoft.com) → the app → **Revoke
permissions**, or ask your IT admin. Then remove the connection in **Settings → Photos → Photo source** too.

## Paste a share link

Someone (or you) shared a Nextcloud or ownCloud folder of trail-camera photos as a link? **Choose your storage → More
choices for tech folks → Paste a share link**, paste it and click **Check link**. The server looks at the link only (it contacts nothing yet)
and says what it is:

- **A Nextcloud or ownCloud share link:** it shows the host, an optional **Link password (if the link has one)** box,
  and the warning below, which you must check before **Connect** works. The server then lists the folder through
  Nextcloud's own file protocol (WebDAV), as a connection like any other.
- **A Google Drive or OneDrive link:** it offers the read-only sign-in instead.
- **Anything else:** it says plainly that it isn't supported, why, and what works instead. The server refuses it
  too, not just the web app.

It never reads a share link's web page, never scrapes, and never works around a provider's sign-in.

| Link | Works? | How the server reads it |
|---|---|---|
| Nextcloud `https://host/s/TOKEN` (also `/index.php/s/TOKEN`, `?path=/folder`) | **Yes** (also with a share password) | WebDAV at `https://host/public.php/dav/files/TOKEN` (Nextcloud 29 and later), user `anonymous` plus the share password if it has one |
| ownCloud, and older Nextcloud, same link | **Yes** (also with a share password) | WebDAV at `https://host/public.php/webdav`, the token as user and the share password as password (tried when the first way fails) |
| Google Drive, OneDrive / SharePoint | No | Use the read-only sign-in instead |
| Synology `gofile.me` / QuickConnect | No | Connect to the NAS itself (SMB, SFTP or WebDAV), with a read-only account |
| Public Amazon S3 bucket links | No | Connect the bucket with a [read-only key](#s3-compatible-storage) |
| Dropbox, MEGA, Box, pCloud, Filen, Koofr, Jottacloud, Yandex Disk, Zoho, iCloud, Proton Drive, Google Photos, Azure, Google Cloud Storage, Pixeldrain, Internet Archive, Seafile, WeTransfer and other download pages | No: [not supported](#why-only-these) | Copy the photos to one of the supported places |

**Make a share link in Nextcloud:** in Files, click the share icon next to the camera folder → **Share link** (+).
In its **...** menu keep it **Read only**, and add a **password** and an **expiration date** if you like. Copy the
link. To cancel it, delete the link there: the server can't read it after that.

**Password-protected links.** Type the share's password in **Link password**. A link that needs one says "This link
needs a password"; a wrong one says "Wrong password". The password is a secret like any other: stored obscured,
taken out of every message and log, never shown or returned again. To change it later, use **Change** next to the
connection: the box says "saved: leave blank to keep", and a new password is tested before it replaces the old one
([Change a connection](#change-a-connection)).

![Paste a share link: the link box, "Nextcloud or ownCloud share on cloud.example.com", the Link password box, the warning with its checkbox, and a Connect button that stays off until it's checked](images/settings-share-link.webp)

![A Google Drive link pasted: "Google Drive: sign in instead", why, and a "Sign in to Google Drive instead (read-only)" button](images/settings-share-link-signin.webp)

![A Dropbox link pasted: "Dropbox: not supported", that the server only connects where you can give limited, cancelable access, and a "See what's supported" button](images/settings-share-link-unsupported.webp)

### Public share links: read this first

The web app shows this before a share link can be saved, and **Connect** stays off until you check that you've read
it. The server refuses a share link without that box checked too.

- Anyone who has a public link can see every photo in that folder. Links get forwarded, leaked and found by search
  engines. CheapHunter Forecast doesn't create, control or protect the link: your storage service does.
- You alone decide to share your photos this way, and you're solely responsible for who can see them. That
  includes any locations, people, vehicles or property in the photos and in their hidden details (for example the
  GPS position some cameras save in each photo).
- Some states restrict using, sharing or sending trail-camera images or live game information for hunting. You're
  responsible for following your state's laws and regulations. Check them.
- A password helps, but anyone who has both the link and the password can see these photos.
- Only use links to photos you own or have permission to use.
- CheapHunter Forecast is provided as is, without warranty, under the GPL-3.0-or-later license (see the
  [LICENSE](../LICENSE), sections 15 and 16, and the README's "No warranty"). Its authors aren't liable for how you
  share your data. This is not legal advice.
- Safer choices: a share with a password or an expiry date, or a private connection to your storage (pick your
  service from the list instead).

**What the server keeps.** With the connection, the server records when you accepted the warning and which version
of it you accepted. **Settings → Photos → Photo source** shows it ("Public link: you accepted the warning on ..."), and while a
share link is the photo source a reminder stays on that card, on the Server card and at the top of the page; it
can't be dismissed. If a later update changes the warning, a share-link source **pauses** (nothing is listed or
read) until you read and accept the new one (**Read and accept**). That's on purpose: the acceptance always matches
the text you saw.

![The Photo source card reading from a share link: the reminder that anyone with the link can see the photos, the date the warning was accepted, and the connection with its Choose folder, Change and Remove buttons](images/settings-share-link-reminder.webp)

The link only ever goes from your server to the host in the link, to list and read photos. It's stored like a
password (it is one: whoever has it can read the folder), shown nowhere but as its host name, and taken out of every
message and log.

## Connections from before

Older versions offered more services (Dropbox, MEGA, Filen, pCloud, Box, Seafile, FTP, public bucket links, a box to
paste any rclone settings, and others), and a connection can also be made by hand in a terminal. After the update:

- A connection of a kind that's **no longer supported** isn't read from any more. **Settings → Photos → Photo source** and the
  Server card say so in plain words: "*Service* is no longer supported because ... Your photos already on this
  server stay. Switch to one of: ...". Its row has a **Remove its saved sign-in** button, which deletes that
  connection and its saved password, key or sign-in from the server's settings file (`rclone.conf`), even while
  it's the photo source. Nothing else changes.
- A **Google Drive or OneDrive** sign-in with more than read access (made by hand, or with rclone's default
  permissions) says **needs reconnecting (read-only)** and isn't used until you do: **Reconnect read-only** removes
  the old sign-in and starts a new, read-only one. Then pick the folder again. Cancel the old access in your account
  too ([Google](#google-drive-read-only), [Microsoft](#onedrive-read-only)).
- A connection set up to run a program on the server (an rclone `ssh` or `*_command` option) is treated as no longer
  supported.
- **Your photos, sightings, forecasts and settings already on the server are untouched.** Only reading new photos
  from that connection stops.

![The Photo source card with a Dropbox connection from before: the notice that it's no longer supported and what to switch to, its "Remove its saved sign-in" button, and a Google Drive sign-in that needs reconnecting read-only, with "Reconnect read-only" and "Remove its saved sign-in"](images/settings-source-unsupported.webp)

Also cancel the access in the old service itself (its connected apps, app passwords or keys), as the server can't
do that for you.

## Connections made in a terminal

The rclone settings live in `data/rclone/rclone.conf`, so they survive updates. The web app is easier, but you can
set up a connection of a supported kind (`sftp`, `smb`, `webdav`, `s3`, `b2`, `drive` with `scope = drive.readonly`,
`onedrive` with the read-only `access_scopes` above) once by hand:

```sh
docker compose run --rm forecast rclone config --config /data/rclone/rclone.conf
docker compose run --rm forecast rclone lsf --config /data/rclone/rclone.conf -R nas: | head
# .env:  PHOTO_SOURCE=rclone:nas:trailcam            (the connection's name, a colon, then the folder, if any)
docker compose up -d
```

Use a read-only login or key as described above. For SFTP, set `known_hosts_file` so the host key is checked. Any
other kind is paused as in [Connections from before](#connections-from-before).

## Troubleshooting

| Symptom | What to check |
|---|---|
| "... is no longer supported because ..." | See [Connections from before](#connections-from-before): remove it and connect a [supported](#why-only-these) source |
| "... needs reconnecting (read-only)" | **Reconnect read-only** next to it in **Settings → Photos → Photo source** |
| "the server's host key isn't the one you trusted" (SFTP) | The SFTP server's key changed. If you reinstalled it or changed its key, remove the connection and add it again, checking the new fingerprint. If not, don't connect: something else may be answering at that address |
| "the server's TLS certificate isn't trusted" (WebDAV) | A self-signed certificate (common on a NAS), or one made for another name |
| Nextcloud: "the remote url looks incorrect" | The address must end in `/remote.php/dav/files/<user>/`: copy it from Files → Files settings → WebDAV |
| "the server refused the user name, password or key" | Check them (**Change** next to the connection); for Nextcloud and ownCloud use an app password |
| S3: "this key or link isn't allowed to read that folder" | Fill in **Bucket**: a key limited to one bucket usually can't list the others |
| "Can't read the photo source: couldn't list the photos ..." | The sign-in was canceled or expired, the password changed or the folder moved: fix it with **Change** next to the connection ([Change a connection](#change-a-connection)). In a terminal, the `rclone lsf` test above shows the engine's own message (it's also in the server log) |
| "the connection this photo source used was removed" | Choose a new photo source in **Settings → Photos → Photo source** |
| Share link: "This link needs a password" / "Wrong password" | Type the share's password in **Link password** (or fix it with **Change** next to the connection) |
| Share link: "nothing was found at that address" | The link expired or was removed, or (Nextcloud) the server doesn't allow public WebDAV access: its admin turns on "Allow users on this server to send shares to other servers" |
| "Paused: this photo source is a public share link ..." | The warning changed in an update: **Settings → Photos → Photo source → Read and accept** |
| `didn't find section in config file` | The connection name in `PHOTO_SOURCE` doesn't match the name you gave in `rclone config` |
| Photos show up under the wrong camera | They aren't in a per-camera top folder (see [How to lay out the folders](#how-to-lay-out-the-folders)) |
| Nothing is processed, the queue keeps growing | The models aren't installed yet: press **Download models** in Settings → Advanced → Detection models (README, "Models") |
