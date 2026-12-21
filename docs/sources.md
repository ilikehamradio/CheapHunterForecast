# Photo sources

The server reads your trail-camera photos from one place, set by `PHOTO_SOURCE` in `.env`. It only ever lists and
reads files: it never writes, moves or deletes anything there. It checks for new photos every `POLL_MINUTES`
(default 5).

| `PHOTO_SOURCE` | Where photos come from |
|---|---|
| `local:/photos` | A folder on the machine, mounted read-only (`PHOTO_DIR` in `.env`). The default. |
| `rclone:<remote>:<folder>` | Any storage rclone supports: Dropbox, Google Drive, OneDrive, Nextcloud, ownCloud, Seafile, WebDAV, SFTP, FTP/FTPS, SMB, S3-compatible, B2 and more. |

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

Open the web app → **Settings → Photo source** and pick your storage: Dropbox, Google Drive or OneDrive (sign in),
Nextcloud, ownCloud, WebDAV, Seafile, SFTP, FTP/FTPS or SMB (your own server or NAS), S3-compatible storage or
Backblaze B2, or **Other (any rclone remote)**. The full
walkthrough, with screenshots and from a server with no photo folder (including Portainer), is in the setup guide:
[Photos from cloud storage](setup-guide.md#photos-from-cloud-storage). In short:

- **Dropbox, Google Drive, OneDrive:** click **Start sign-in**, then **Open the sign-in page**, sign in and approve.
  Your browser then lands on a `http://localhost:53682/...` address that doesn't load. That's expected: copy the
  whole address from the address bar, paste it into the box and click **Finish**. (The server has no browser of
  its own, so this is how the approval gets back to it.)
- **Everything else:** fill in the form ([what to enter for each provider](#what-to-enter-for-each-provider)) and
  click **Test connection**. The server signs in and lists the top folders; if that fails it says why and keeps
  nothing.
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

### Where passwords are kept

Passwords, keys and tokens are stored only on your server, in `data/rclone/rclone.conf` (mode 0600, in a folder
only the server can open). Passwords are written **obscured**, the way rclone requires (`rclone obscure`). Obscuring
is **not encryption**: it only keeps a password from being read at a glance, and anyone who can read the file can
turn it back with `rclone reveal`. Access keys, tokens and S3/B2 secrets are stored as rclone keeps them, in the
clear. So treat `/data` and every backup as secret: `chforecast backup` includes `rclone.conf` and `rclone/ssh/`
(SFTP keys), and writes backups readable only by their owner. The web app never shows a saved secret again (a saved
password shows as `••••••••`), the API never returns one, and they're taken out of error messages and logs.

## What to enter for each provider

The forms in **Settings → Photo source**. Each one asks for a **Name on this server** first: a label of your choice
(letters, digits, `-` and `_`), used in `PHOTO_SOURCE` as `rclone:<name>:<folder>`.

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

### Other (any rclone remote)

For anything else rclone supports: pCloud, Box, Mega, Proton Drive, Koofr, Jottacloud, Yandex Disk, Internet
Archive, and [many more](https://rclone.org/overview/). Set the remote up with `rclone config` on any computer (or
in the container, see below), then paste its section from rclone.conf (`rclone config file` shows where it is):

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
| Dashboard shows a poll error mentioning `rclone lsjson failed` | Run the `rclone lsf` test above: the remote name, folder or sign-in is wrong |
| `didn't find section in config file` | The remote name in `PHOTO_SOURCE` doesn't match the name you gave in `rclone config` |
| Token expired or `invalid_grant` | Run `rclone config` again, choose the remote, **e** (edit), keep the settings and sign in again |
| Dropbox: `invalid_scope` while signing in | A permission from Dropbox step 2 is missing; tick it, **Submit**, sign in again |
| Photos show up under the wrong camera | They aren't in a per-camera top folder (see [How to lay out the folders](#how-to-lay-out-the-folders)) |
| Nothing is processed, the queue keeps growing | The models aren't installed yet: press **Download models** in Settings → Detection models (README, "Models") |
