# Photo sources

The server reads your trail-camera photos from one place, set by `PHOTO_SOURCE` in `.env`. It only ever lists and
reads files: it never writes, moves or deletes anything there. It checks for new photos every `POLL_MINUTES`
(default 5).

| `PHOTO_SOURCE` | Where photos come from |
|---|---|
| `local:/photos` | A folder on the machine, mounted read-only (`PHOTO_DIR` in `.env`). The default. |
| `rclone:<remote>:<folder>` | Any cloud rclone supports: Dropbox, Google Drive, OneDrive, S3, B2, WebDAV, SMB and more. |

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

Then `docker compose up -d`. For a NAS share, mount it on the host first (or use an rclone `smb` remote instead).

## Cloud folders: from the web app (easiest)

Open the web app → **Settings → Photo source** and pick Dropbox, Google Drive, OneDrive, S3 or B2. The full
walkthrough, with screenshots and from a server with no photo folder (including Portainer), is in the setup guide:
[Photos from cloud storage](setup-guide.md#photos-from-cloud-storage). In short:

- **Dropbox, Google Drive, OneDrive:** click **Start sign-in**, then **Open the sign-in page**, sign in and approve.
  Your browser then lands on a `http://localhost:53682/...` address that doesn't load. That's expected: copy the
  whole address from the address bar, paste it into the box and click **Finish**. (The server has no browser of
  its own, so this is how the approval gets back to it.)
- **S3 / B2:** paste a key that can only read the one bucket.
- Then pick the folder whose subfolders are your cameras, click **Check this folder** to count the photos, and
  **Use as photo source**.

Google Drive and OneDrive are connected read-only. Dropbox needs the write permissions rclone asks for (see below),
but the server itself only ever lists and reads.

For Google Drive, use your own Google OAuth client: rclone's shared one stops working during 2026. See
[Your own Google OAuth client](#your-own-google-oauth-client).

With a cloud source, `PHOTO_DIR` in `.env` can stay empty: nothing from the host is mounted then. Each provider's
API terms, and what the server sends, are in [data-sources.md](data-sources.md#cloud-storage-through-rclone).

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

### S3, Backblaze B2, Cloudflare R2

Create a key that can **only read** one bucket (B2: an application key restricted to the bucket with read-only
access; S3: a policy with `s3:ListBucket` and `s3:GetObject` only). Then add an rclone remote of type `s3` or
`b2` with it, and set `PHOTO_SOURCE=rclone:b2:my-trailcam-bucket`.

### Anything else

rclone supports WebDAV (Nextcloud), SMB, SFTP, Filen and dozens more: see <https://rclone.org/overview/>. Prefer a
read-only login where the provider offers one.

## Troubleshooting

| Symptom | What to check |
|---|---|
| Dashboard shows a poll error mentioning `rclone lsjson failed` | Run the `rclone lsf` test above: the remote name, folder or sign-in is wrong |
| `didn't find section in config file` | The remote name in `PHOTO_SOURCE` doesn't match the name you gave in `rclone config` |
| Token expired or `invalid_grant` | Run `rclone config` again, choose the remote, **e** (edit), keep the settings and sign in again |
| Dropbox: `invalid_scope` while signing in | A permission from Dropbox step 2 is missing; tick it, **Submit**, sign in again |
| Photos show up under the wrong camera | They aren't in a per-camera top folder (see [How to lay out the folders](#how-to-lay-out-the-folders)) |
| Nothing is processed, the queue keeps growing | No detector model installed yet (see the README's "Models") |
