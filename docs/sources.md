# Photo sources

The server reads your trail-camera photos from one place, set by `PHOTO_SOURCE` in `.env`. It only ever lists and
reads files: it never writes, moves or deletes anything there. It checks for new photos every `POLL_MINUTES`
(default 5).

| `PHOTO_SOURCE` | Where photos come from |
|---|---|
| `local:/photos` | A folder on the machine, mounted read-only (`PHOTO_DIR` in `.env`). The default. |
| `rclone:<remote>:<folder>` | Cloud storage or your own server, connected in the web app (**Settings → Photo source**): Dropbox, Google Drive, OneDrive, pCloud, Box, MEGA, Nextcloud, ownCloud, Seafile, WebDAV, SFTP, FTP/FTPS, SMB, S3-compatible, B2, a pasted share link, and more. The server uses [rclone](https://rclone.org/) for this; you never have to. |

## How to lay out the folders

- **One folder per camera.** The top folder's name is the camera's id: `water/`, `creek/`, `ridge/`. Folders
  inside it are fine (`water/2026-11-02/...`).
- Card dumps named by date (`10-03-2026/`) and photos at the top level belong to camera `main`.
- Only `.jpg` and `.jpeg` files are read. Folders starting with `.` or `_` are skipped, so `_trash/` or `_old/` are
  ignored.
- Copying the same card twice is fine: duplicates are detected and counted once.
- You can give a camera a display name later (API: `PATCH /api/v1/cameras/<id>`); the folder name stays the id.

## Local folder or NAS share

In `.env`:

```sh
PHOTO_SOURCE=local:/photos
PHOTO_DIR=/mnt/nas/trailcam      # the host folder; docker-compose.yml mounts it read-only at /photos
```

Then `docker compose up -d`. For a NAS share, mount it on the host first, or connect it in the web app instead
([SMB / Samba](#smb--samba-windows-share-nas), [SFTP](#sftp-ssh), [FTP / FTPS](#ftp--ftps)): then nothing is
mounted on the host.

## Cloud folders: from the web app (easiest)

Open the web app → **Settings → Photo source → Choose your storage**. One searchable list has every way in, grouped:
**Cloud sign-in** (Dropbox, Google Drive, OneDrive, pCloud, Box, MEGA, Koofr, Jottacloud, Yandex
Disk, ...), **Your own server or NAS** (Nextcloud, ownCloud, a web folder (WebDAV), Seafile, SFTP, FTP/FTPS, a
Windows or NAS share (SMB)), **Object storage** (S3-compatible, Backblaze B2, Azure, Google Cloud Storage) and
**More services** (everything else the server can reach: [Any other provider](#any-other-provider)). Above them,
**[Paste a share link](#paste-a-share-link)** reads a shared folder from its link. You pick the service and fill in
plain boxes; the server sets up the connection itself. No terminal, no config file. The full walkthrough, with
screenshots and from a server with no photo folder (including Portainer), is in the setup guide:
[Photos from cloud storage](setup-guide.md#photos-from-cloud-storage). In short:

![Choose your storage: a search box, "Paste a share link", then groups of services (Cloud sign-in, Your own server or NAS, Object storage, More services), each with a one-line description](images/settings-storage-picker.webp)

- **Services you sign in to in the browser** (Dropbox, Google Drive, OneDrive, pCloud, Box, Yandex, Zoho, ...):
  click **Sign in**, then **Open the sign-in page**, sign in and choose Allow. Your browser then lands on a
  `http://localhost:53682/...` address that doesn't load. That's expected: copy the whole address from the address
  bar, paste it into the box and click **Finish**. (The server has no browser of its own, so this is how the approval
  gets back to it.) Your password never reaches the server.
- **Everything else:** fill in the form ([what to enter for each provider](#what-to-enter-for-each-provider)) and
  click **Test connection** (or **Connect**). If the service asks something more (a two-step sign-in code, a choice,
  a second password), the page asks you, one question at a time. The server signs in and lists the top folders; if
  that fails it says why in plain words, what to do next, and keeps nothing.
- Then pick the folder whose subfolders are your cameras, click **Check this folder** to count the photos, and
  **Use as photo source**.

Google Drive and OneDrive are connected read-only. Dropbox needs the write permissions rclone asks for (see below),
but the server itself only ever lists and reads.

For Google Drive, use your own Google OAuth client: rclone's shared one stops working during 2026. See
[Your own Google OAuth client](#your-own-google-oauth-client).

With a cloud source, `PHOTO_DIR` in `.env` can stay empty: nothing from the host is mounted then. Each provider's
API terms, and what the server sends, are in [data-sources.md](data-sources.md#cloud-storage-through-rclone).

### Read-only is best

The server only ever lists folders and reads photos: it never uploads, moves, changes or deletes anything, and it
asks rclone for nothing more (`lsjson` to list, `cat` to read). Even so, give it the least it needs, so a leaked
password can't harm your photos:

- a **read-only account, app password, share or key** where the provider has one (each section below says how);
- **only the camera folder** where you can limit it (a dedicated share, bucket, library or user home).

Where rclone has a setting for it, the connection is also set up read-only or quiet: Google Drive and OneDrive ask
for read-only permission, SFTP runs no shell commands on your server and checks no hashes (`shell_type = none`,
`disable_hashcheck = true`), and S3 never tries to create the bucket (`no_check_bucket = true`). WebDAV, FTP, SMB,
Seafile and B2 have no such switch in rclone: there the read-only login is what enforces it.

### Use a limited login (recommended)

Every form that asks for a password or a secret key shows one line about this, with a **How?** link here. The idea:
don't give the server your main password. Give it a separate login that can only read the camera photos. If the
server is ever lost, stolen or broken into, you cancel just that one login, and your main account and your other
files stay safe.

| Service | The limited login to use |
|---|---|
| Nextcloud | An **app password**: **Personal settings → Security → Devices & sessions → Create new app password**. For only the camera folder, share it read-only with a separate user and connect as that user. |
| ownCloud | An **app password** (**Settings → Security**), or a separate user with a read-only share. |
| WebDAV, FTP / FTPS | A user that can only read the photo folder. |
| SFTP | A **read-only user** limited to the photo folder, signing in with a **key** instead of a password ([SFTP](#sftp-ssh) says how). |
| SMB (Windows or NAS share) | A **read-only user** on the camera share. |
| S3, Backblaze B2 and other bucket storage | A **read-only key limited to the one bucket** ([S3](#s3-and-s3-compatible-storage), [B2](#backblaze-b2)). |
| Seafile | A separate user with the camera library shared read-only, or an API token. |
| Filen | Filen has no limited login: see [Filen](#filen). |
| Other services | An app password or read-only key, where the service offers one. |

Services you sign in to in the browser (Dropbox, Google Drive, OneDrive, pCloud, Box, ...) never give the server
your password at all: it gets a sign-in token, which you can cancel in that service's security settings. Google
Drive and OneDrive tokens are read-only.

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
default** (AES-256; "Protect with a password" starts ticked); `chforecast backup` in a terminal encrypts when you add
`--encrypt` or `--password-file`. The web app never shows a saved secret again (a saved
password shows as `••••••••`), the API never returns one, and they're taken out of error messages and logs.

## What to enter for each provider

The hand-made forms in **Settings → Photo source**. The server names each connection itself (shown nowhere but in
`PHOTO_SOURCE`, as `rclone:<name>:<folder>`); the web app shows the service, the account or address, and the folder.

### Nextcloud

| Field | What to enter |
|---|---|
| Server address | Your Nextcloud's WebDAV address: `https://cloud.example.com/remote.php/dav/files/USER/`. Find it in the Files app → **Files settings** (bottom left) → **WebDAV**. It must end in `/remote.php/dav/files/<your user>/`. |
| User name | Your Nextcloud user name (as in that address). |
| App password | **Personal settings → Security → Devices & sessions → Create new app password**. Name it e.g. `trail-cam forecast`. |

Use an **app password**, not your login password: you can revoke it alone, it works with two-factor sign-in, and the
server never learns your real password. Nextcloud app passwords can't be limited to reading, so for the least
access, share only the camera folder with a separate Nextcloud user (read-only share) and connect as that user.
Connected as rclone's `webdav` backend with `vendor = nextcloud`.

### ownCloud

Like Nextcloud: the address from the Files app's settings (gear, bottom left) → **WebDAV**, usually
`https://cloud.example.com/remote.php/dav/files/USER/` (older servers: `.../remote.php/webdav/`), your user name, and
an app password (**Settings → Security → App passwords**) rather than your login password. A read-only share to a
separate user limits it to the camera folder. rclone `webdav` with `vendor = owncloud`.

### WebDAV

Any other WebDAV server: a NAS's WebDAV service (Synology, QNAP, TrueNAS...), Apache or nginx WebDAV, SeafDAV,
Koofr, and so on. Enter the full address of the folder (`https://dav.example.com/photos/`), and either a user name
and password or a **bearer token**. Prefer a user that can only read. rclone `webdav` with `vendor = other`.

### Seafile

| Field | What to enter |
|---|---|
| Server address | Your Seafile's address, e.g. `https://seafile.example.com` |
| Email or user name, Password | Your Seafile login. |
| API token | Instead of the password, where your Seafile shows one (newer versions: **Settings → Web API Auth Token**). Needed for accounts with **two-factor sign-in**, which this form can't complete. |
| Library | Optional: the one library to see. Leave empty to see all your libraries. |
| Encrypted library's password | Only for an **encrypted library**, which works only when you name that library here. |

For the least access, share the camera library read-only with a separate Seafile user and connect as that user.
rclone's `seafile` backend.

### SFTP (SSH)

| Field | What to enter |
|---|---|
| Server, Port | Your server's name or IP address, and its SSH port (22 unless you changed it). No `sftp://`. |
| User name | The account to sign in as. |
| Password **or** Private key | Either the password, or a private key: paste it, or load the file (OpenSSH format, `-----BEGIN OPENSSH PRIVATE KEY-----`; a PuTTY `.ppk` key must be exported to OpenSSH format with PuTTYgen first). Never the `.pub` file. |
| Key passphrase | Only if the key has one. |

**Checking the server's fingerprint.** SSH servers prove who they are with a host key. The first time, the server
reads that key and shows its fingerprint, e.g. `SHA256:swc8lhbOCNzdZY7c53CKuwrp66ntLWjF3H6T/TtnsB0`, before it sends
any password. Compare it with the one your server reports:

```sh
ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub      # on the SFTP server (or ..._ecdsa_key.pub, ..._rsa_key.pub)
```

A NAS often shows it in its SSH or SFTP settings, and your own computer showed it too the first time you connected
with `ssh` (and keeps it in `~/.ssh/known_hosts`). If they match, tick **It matches: trust this server**. The key is
then saved for this connection (a `known_hosts` file in `data/rclone/ssh/`), and from then on rclone refuses any
other key: someone on the network pretending to be your server gets nothing. This is "trust on first use", but only
after you've confirmed it, never by switching host-key checking off. If they don't match, stop: you may be talking
to the wrong machine. If you reinstall the server or change its key on purpose, remove the connection and add it
again to confirm the new fingerprint.

A private key is kept in `data/rclone/ssh/<name>.key` (mode 0600), named in rclone.conf as
`${RCLONE_CONFIG_DIR}/ssh/<name>.key` so a restored backup still finds it. It is never shown or returned. Best: a
**separate account that can only read** the camera folder, or an SFTP-only account (for OpenSSH, a `Match User`
block with `ForceCommand internal-sftp -R`, read-only). The server runs no shell commands on the SFTP server.

### FTP / FTPS

| Field | What to enter |
|---|---|
| Server, Port | Name or IP address. The port defaults to 21 (990 for implicit FTPS). |
| User name, Password | An FTP account; a read-only one is best. |
| Encryption | **FTPS: explicit TLS** (the default, and what most NAS and servers call "FTPS" or "FTP over TLS"), **implicit TLS** (older, port 990), or **None**. |
| Self-signed certificate | Tick it if your NAS uses its own certificate (common): the connection is still encrypted, but the certificate isn't checked. Without it a self-signed certificate is refused. |

**Plain FTP** (Encryption: None) sends your password and every photo unencrypted, readable by anyone on the way.
The form warns before allowing it, like the app's warning for `http://` server addresses: milder for a private or
local IP address (your home network), and strongly for anything else (across the internet). It connects only after
you tick **Send it unencrypted**. Prefer FTPS or SFTP.

![The FTP / FTPS form with Encryption set to None for the address 192.168.1.20: a red notice that the password and photos travel unencrypted on the home network, and the "Send it unencrypted" tick box](images/settings-cloud-ftp-plain.webp) The same warning and tick apply to an `http://` address in
the Nextcloud, ownCloud, WebDAV and Seafile forms and an `http://` S3 endpoint.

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
use that. SMB2/3 is used, as rclone's `smb` backend supports; SMB1 is not.

### S3 and S3-compatible storage

| Field | What to enter |
|---|---|
| Provider | Amazon S3, Cloudflare R2, MinIO, Wasabi, DigitalOcean Spaces, Hetzner, IDrive e2, Scaleway, Synology C2, Ceph, Storj, or **Other** for anything else S3-compatible (Backblaze B2's S3 API, Garage, SeaweedFS...). |
| Endpoint | Not needed for Amazon S3. Otherwise your provider's S3 endpoint, e.g. Cloudflare R2: `https://<account id>.r2.cloudflarestorage.com`; Backblaze S3: `s3.us-west-004.backblazeb2.com`; Wasabi: `s3.us-east-1.wasabisys.com`; MinIO on your network: `https://minio.example.lan:9000`. |
| Region | Your bucket's region (`us-east-1`...). R2: `auto`. Often optional. |
| Access key ID, Secret access key | A key made for this, see below. |
| Bucket | Optional: start the folder picker in this bucket (needed when the key can't list buckets). |

Create a key that can **only read one bucket**: AWS IAM, a policy with only `s3:ListBucket` and `s3:GetObject` on the
bucket; R2, an API token with **Object Read only** for the bucket; Backblaze, an application key restricted to the
bucket with read-only access; MinIO, a user or access key with the `readonly` policy (or a policy limited to the
bucket); Wasabi, a sub-user with a read-only bucket policy.

### Backblaze B2

The **Key ID** and **Application key** of an application key restricted to your bucket, with **Read Only** access
(Backblaze → **Application Keys → Add a New Application Key**). Optionally the bucket name, to start there.

### Any other provider

Every other service the server's storage engine (rclone) supports is in the list too, under **Cloud sign-in** for
the best-known ones and **More services** for the rest (search finds them all). Its form is built from the engine's
own description of the service:

- the boxes you must fill in come first; the rest are folded under **More options** (most people leave them alone);
- passwords and keys are password boxes, saved obscured or as the service needs them, never shown again;
- fixed choices (a region, a sub-service) are dropdowns, with the usual value already picked;
- the help under each box is the engine's own, shortened, with a **What's this?** for longer notes, and a link to
  that service's setup notes;
- services you sign in to in the browser (pCloud, Box, Jottacloud, Yandex, Zoho, HiDrive, kDrive, put.io, ...) get the
  same sign-in as Dropbox: click **Next: sign in**, sign in on the service's own page, paste the `localhost:53682`
  address back;
- anything the service asks while connecting (a two-step code for MEGA, a second password,
  Jottacloud's one-time login code, which team for Zoho) is asked in the page, one question at a time.

![The MEGA form: user name, password and two-step code boxes, "More options" folded, the tip to use an app password or read-only key with its "How?" link, a link to the setup notes, and Connect and Back buttons](images/settings-cloud-generated.webp)

![A question asked while connecting: "Two-step sign-in code", a line of help, a box and a Next button](images/settings-cloud-question.webp)

What's left out, on purpose: anything that would read this server's own disk (`local`), wrap or merge other
connections by path (`alias`, `union`, `combine`, `crypt`, `chunker`, `hasher`, `compress`, `cache`), memory, plain
web indexes and archive readers (`http`, `archive`, `doi`), Google Photos (its API only lets other apps see photos
they uploaded themselves), and every option that runs a program (`ssh`, `*_command`), reads a file on the server
(`*_file`, `*_path`) or uses the server's own cloud identity (`env_auth`, MSI). The server checks this again on what
the browser sends, so a form can't be edited into one of them.

| Kind of service | Examples | How you connect |
|---|---|---|
| Browser sign-in | Dropbox, Google Drive, OneDrive, pCloud, Box, Yandex Disk, Zoho WorkDrive, HiDrive, kDrive, put.io, premiumize.me, ShareFile, Mail.ru, Huawei Drive, Google Cloud Storage | Sign in on the service's page, paste the `localhost:53682` address back |
| Password (and maybe a code) | MEGA, Koofr, Filen, Internxt, OpenDrive, PikPak, Files.com, Linkbox | User name and password; the page asks for a two-step code if the service wants one |
| One-time code from the website | Jottacloud | Choose "Standard", then paste the personal login token from Jottacloud's security settings |
| API key or token | 1Fichier, Gofile, Pixeldrain, Drime, dosya.dev, Storj, Sia, FileLu | Paste the key from the service's account page |
| Business storage | Azure Blob/Files, OpenStack Swift, Oracle Object Storage, Akamai NetStorage, QingStor, Hadoop (HDFS), Enterprise File Fabric | The account, key or address your administrator gives you |

**Not in the list on purpose.** iCloud Drive and Proton Drive don't offer other apps an official way in (the
storage engine would have to use their private web interfaces), so the list leaves them out. Move the camera folder to
a service from the list instead. Google Photos is left out too: its API no longer lets other apps read your photos.

### Filen

Filen has no browser sign-in and no read-only option, so the form asks for your Filen **email**, **password** and an
**API key**. Get the API key in 3 steps:

1. Download the Filen CLI from <https://github.com/FilenCloudDienste/filen-cli> (open **Releases** and pick the file
   for your computer).
2. Install it, then open a terminal and run `filen export-api-key`.
3. Sign in with your Filen email and password when it asks. Copy the key it shows and paste it into the form as the
   **API key**.

**This gives the server full access to your whole Filen account**: your email, password and API key are kept on
the server (stored as described in [Where passwords are kept](#where-passwords-are-kept)), and Filen has no way to
limit them to reading or to one folder. The server itself only lists and reads, but a lost or stolen server would
hold the keys to everything in that account.

**Safer:** sync the camera folder from Filen to a NAS or PC with the Filen CLI (cloud to local), then connect that
computer here with [SFTP](#sftp-ssh) or a [Windows share (SMB)](#smb--samba-windows-share-nas) and a read-only user.
Your Filen password then never reaches this server.

![The Filen form: a red notice that the server gets full access to the whole Filen account and Filen has no read-only option, the safer way (sync to a NAS or PC, then SFTP or SMB), the 3 steps to get the API key, and the email, password and API key boxes](images/settings-cloud-filen.webp)

**Filen share links don't work**, even public ones without a password. Filen encrypts everything end to end,
public links too, and the server can only open Filen files through a Filen account. Pasting one says so and offers
the Filen form instead.

### Expert: paste a config section

At the bottom of the list, **Expert: paste a connection's settings** takes a section you set up with `rclone config`
on another computer (or in the container, see below), from its rclone.conf (`rclone config file` shows where it is):

```ini
[mypcloud]
type = pcloud
token = {"access_token":"...","token_type":"bearer","expiry":"..."}
```

The server checks it against rclone's own list of backends and options, and refuses backends that would read the
server's own disk (`local`, `alias`, `union`...) and options that run a program (`ssh`, `*_command`). Passwords
stay as rclone wrote them (obscured); a plain one is obscured when saved. Like the forms, it's stored only in
rclone.conf, tested by listing the top folders, and never shown again. Prefer a read-only login where the
provider has one.

## Paste a share link

Someone (or you) shared a folder of trail-camera photos as a link? **Choose your storage → Paste a share link**,
paste it and click **Check link**. The server looks at the link only (it contacts nothing yet) and says what it is:

- **A link it can read without signing in:** it shows the kind of link and the host, an optional **Link password
  (if the link has one)** box, and the warning below, which you must tick before **Connect** works. The server then
  lists the folder through the service's own file protocol or API, as a connection like any other.
- **A link that needs its service's sign-in:** it says so plainly and offers that service's sign-in instead.
- **A link it doesn't know:** it lists the kinds that work and points you to the list.

It never reads a share link's web page, never scrapes, and never works around a provider's sign-in.

| Link | Works without signing in? | How the server reads it |
|---|---|---|
| Nextcloud `https://host/s/TOKEN` (also `/index.php/s/TOKEN`, `?path=/folder`) | **Yes** (also with a share password) | WebDAV at `https://host/public.php/dav/files/TOKEN` (Nextcloud 29 and later), user `anonymous` plus the share password if it has one |
| ownCloud, and older Nextcloud, same link | **Yes** (also with a share password) | WebDAV at `https://host/public.php/webdav`, the token as user and the share password as password (tried when the first way fails) |
| Azure storage container with a SAS token (`https://ACCOUNT.blob.core.windows.net/CONTAINER?sv=…&sig=…`) | **Yes** | The SAS URL (give it read and list permission, and an expiry) |
| Azure container with public access (same address, no `sig=`) | **Yes** | The account name, anonymously |
| Amazon S3 public bucket (`https://BUCKET.s3.REGION.amazonaws.com/…`, `https://s3.REGION.amazonaws.com/BUCKET/…`) | **Yes**, if the bucket allows public listing | S3 without keys |
| Google Cloud Storage public bucket (`https://storage.googleapis.com/BUCKET/…`, the console's `storage/browser/BUCKET`) | **Yes**, if the bucket allows public listing | GCS anonymous access |
| Pixeldrain shared folder (`https://pixeldrain.com/d/ID`) | **Yes** | Pixeldrain's shared-directory access |
| Internet Archive item (`https://archive.org/details/ID`) | **Yes** | Internet Archive without keys |
| Google Drive, Dropbox, OneDrive / SharePoint | No | Sign in to that service instead (read-only where it allows) |
| MEGA, Box, pCloud, Yandex Disk, Koofr, Jottacloud, Internxt, Gofile, kDrive, HiDrive, Zoho | No | Sign in to that service instead |
| Filen (also public links without a password) | No: Filen encrypts everything end to end, links too, and the server can only open Filen files through an account | Connect your Filen account ([Filen](#filen) says how, and a safer way) |
| Seafile `https://host/d/…` (with or without a password) | No: Seafile documents no official way for another app to read a share link without signing in | Connect with your Seafile account instead (best: one that can only read the camera library) |
| Synology `gofile.me` / QuickConnect share links | No | Connect to the NAS itself (SMB, SFTP or WebDAV), with a read-only account |
| Google Photos shared albums | No: Google Photos doesn't let other apps read shared albums | Move the photos to a storage service in the list |
| WeTransfer, MediaFire and other download pages | No | Pick your storage service from the list |

**Password-protected links.** For Nextcloud and ownCloud, type the share's password in **Link password**. A link
that needs one says "This link needs a password"; a wrong one says "Wrong password". The password is a secret like
any other: stored obscured, taken out of every message and log, never shown or returned again. To change it later,
use **Link password** next to the connection: the box says "saved: leave blank to keep", and a new password is
tested before it replaces the old one.

![Paste a share link: the link box, "Nextcloud or ownCloud share on cloud.example.com", the Link password box, the warning with its tick box, and a Connect button that stays off until it's ticked](images/settings-share-link.webp)

![A Dropbox link pasted: "Dropbox: this link needs a sign-in", why, and a "Sign in to Dropbox instead" button](images/settings-share-link-signin.webp)

![A Filen public link pasted: "Filen: this link needs a sign-in", that Filen encrypts everything end to end, links too, and a "Connect your Filen account instead" button](images/settings-share-link-filen.webp)

### Public share links: read this first

The web app shows this before a share link can be saved, and **Connect** stays off until you tick that you've read
it. The server refuses a share link without that tick too.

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
of it you accepted. **Settings → Photo source** shows it ("Public link: you accepted the warning on ..."), and while a
share link is the photo source a reminder stays on that card, on the Server card and at the top of the page; it
can't be dismissed. If a later update changes the warning, a share-link source **pauses** (nothing is listed or
read) until you read and accept the new one (**Read and accept**). That's on purpose: the acceptance always matches
the text you saw.

![The Photo source card reading from a share link: the reminder that anyone with the link can see the photos, the date the warning was accepted, and the connection with its Link password, Choose folder and Remove buttons](images/settings-share-link-reminder.webp)

The link only ever goes from your server to the host in the link, to list and read photos. It's stored like a
password (it is one: whoever has it can read the folder), shown nowhere but as its host name, and taken out of every
message and log.

## Cloud folders with rclone in a terminal

The rclone settings live in `data/rclone/rclone.conf`, so they survive updates. Set up a remote once:

```sh
docker compose run --rm forecast rclone config --config /data/rclone/rclone.conf
```

Then test it, and set `PHOTO_SOURCE`:

```sh
docker compose run --rm forecast rclone lsf --config /data/rclone/rclone.conf -R dropbox: | head
# .env:  PHOTO_SOURCE=rclone:dropbox:            (the remote name, a colon, then the folder, if any)
docker compose up -d
```

### Signing in from a server with no browser

`rclone config` asks **"Use web browser to automatically authenticate rclone with remote?"**. On a VM or NAS,
answer **n**. rclone then prints a command such as:

```sh
rclone authorize "dropbox" "<client id>" "<client secret>"
```

Run that on any computer with a web browser and [rclone installed](https://rclone.org/install/) (one file, no
setup). It opens the sign-in page, and after you approve it prints a token. Paste the token back into the server's
`rclone config` prompt. The token stays in your `data/` folder; nothing passes through this project.

### Dropbox (start here)

Use a Dropbox app with **App folder** access, so the server can only see one folder, `Apps/<app name>/`, and none
of the rest of your Dropbox.

1. Go to <https://www.dropbox.com/developers/apps> → **Create app** → **Scoped access** → **App folder**. Name it,
   e.g. `TrailCamForecast-yourname` (the name must be unique across Dropbox).
2. **Permissions tab:** tick `account_info.read`, `files.metadata.write`, `files.content.write`,
   `files.content.read` and `sharing.write`, then **Submit**. rclone asks for these when it signs in and fails if
   any are missing. The server itself only reads; the App folder is what limits what it can reach.
3. **Settings tab:** add the redirect URI `http://localhost:53682/`. Copy the **App key** and **App secret**.
4. Run `rclone config` as above: **n** (new remote), name `dropbox`, type `dropbox`, paste the App key as
   `client_id` and the App secret as `client_secret`, keep the other defaults, and sign in as described in
   [Signing in from a server with no browser](#signing-in-from-a-server-with-no-browser). Use the same client id
   and secret in the `rclone authorize` command.
5. Put one folder per camera in `Dropbox/Apps/<app name>/`. Inside the app folder they're the top level, so:
   `PHOTO_SOURCE=rclone:dropbox:`

A truly read-only Dropbox sign-in will need the server's own Dropbox client instead of rclone. That's planned.

### Google Drive

In `rclone config` choose type `drive`, and at **scope** choose **`drive.readonly`** (read-only). For
**root_folder_id**, paste the id of your trail-cam folder (the last part of its URL in Drive) so rclone sees only
that folder. Then `PHOTO_SOURCE=rclone:gdrive:`.

rclone's built-in Google client is shared by every rclone user and gets slowed down at busy times, and rclone's
docs say it [is being retired and stops working during 2026](https://rclone.org/drive/#making-your-own-client-id).
Make your own client (below) and paste its client ID and secret: in the web app under **Use your own Google OAuth
client**, or at rclone's `client_id` and `client_secret` prompts. Left empty, rclone's shared client is used for as
long as it works.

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
5. In the web app, pick **Google Drive**, paste the client ID and secret under **Use your own Google OAuth
   client**, and **Start sign-in**. The sign-in is still Google's own page in your own browser.

The secret is stored only in `data/rclone/rclone.conf` (mode 0600), as rclone keeps it. The web app shows only
the start of the client ID and `••••••••` for the secret, and the API never returns it. To move a Drive connection
made with rclone's shared client to your own: connect again under a new name with your client, pick the same
folder and **Use as photo source**, then remove the old one.

### OneDrive

In `rclone config` choose type `onedrive`. In the advanced settings, set **access_scopes** to the read-only option,
`Files.Read Files.Read.All Sites.Read.All offline_access`. Then `PHOTO_SOURCE=rclone:onedrive:TrailCam` (your
folder's path).

### S3, Backblaze B2, Cloudflare R2, and the others

The web app's forms (above) are easiest. In a terminal, add an rclone remote of type `s3`, `b2`, `webdav`, `sftp`,
`ftp`, `smb`, `seafile` or any other, with a read-only key or login as described in
[What to enter for each provider](#what-to-enter-for-each-provider), and set e.g.
`PHOTO_SOURCE=rclone:b2:my-trailcam-bucket`. For SFTP in a terminal, set `known_hosts_file` so the host key is
checked.

## Troubleshooting

| Symptom | What to check |
|---|---|
| "the server's host key isn't the one you trusted" (SFTP) | The SFTP server's key changed. If you reinstalled it or changed its key, remove the connection and add it again, checking the new fingerprint. If not, don't connect: something else may be answering at that address |
| "the server's TLS certificate isn't trusted" (FTPS, WebDAV) | A self-signed certificate (common on a NAS), or one made for another name. For FTPS, tick **self-signed certificate** |
| Nextcloud: "the remote url looks incorrect" | The address must end in `/remote.php/dav/files/<user>/`: copy it from Files → Files settings → WebDAV |
| "the server refused the user name, password or key" | Check them; for Nextcloud and ownCloud use an app password; for Seafile with two-factor sign-in use an API token |
| "Can't read the photo source: couldn't list the photos ..." | The sign-in expired, the password changed or the folder moved: connect again. In a terminal, the `rclone lsf` test above shows the engine's own message (it's also in the server log) |
| Share link: "This link needs a password" / "Wrong password" | Type the share's password in **Link password** (or fix it with **Link password** next to the connection) |
| Share link: "nothing was found at that address" | The link expired or was removed, or (Nextcloud) the server doesn't allow public WebDAV access: its admin turns on "Allow users on this server to send shares to other servers" |
| "Paused: this photo source is a public share link ..." | The warning changed in an update: **Settings → Photo source → Read and accept** |
| `didn't find section in config file` | The remote name in `PHOTO_SOURCE` doesn't match the name you gave in `rclone config` |
| Token expired or `invalid_grant` | Run `rclone config` again, choose the remote, **e** (edit), keep the settings and sign in again |
| Dropbox: `invalid_scope` while signing in | A permission from Dropbox step 2 is missing; tick it, **Submit**, sign in again |
| Photos show up under the wrong camera | They aren't in a per-camera top folder (see [How to lay out the folders](#how-to-lay-out-the-folders)) |
| Nothing is processed, the queue keeps growing | The models aren't installed yet: press **Download models** in Settings → Detection models (README, "Models") |
