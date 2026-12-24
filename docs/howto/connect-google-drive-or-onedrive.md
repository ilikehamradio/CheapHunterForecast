---
title: Connect Google Drive or OneDrive (read-only)
summary: Click Sign in with Google Drive (or OneDrive), allow read-only access, then paste the localhost address back.
keywords: google drive, onedrive, microsoft, sign in, oauth, read-only, localhost 53682
synonyms: use my google drive, connect onedrive, photos are in google drive, google sign in, localhost won't load, page won't load after sign in
section: Photo source
order: 30
image: settings-cloud-drive-start.webp
disclaimers: privacy, secrets
---
1. Open **Settings → Photos → Photo source → Choose your storage** and pick **Google Drive** or **OneDrive**.
2. Click **Sign in with Google Drive** (or **OneDrive**), then **Open the … sign-in page**.
3. Sign in on Google's or Microsoft's own page and choose **Allow**.
4. Your browser goes to a `localhost:53682` address that won't load. That's expected.
5. Copy that whole address from the address bar, paste it into the box and click **Finish**.
6. [Choose the folder](choose-the-photo-folder.md) that holds your camera folders.

![The Google Drive sign-in form: read-only, how to cancel the access in your Google Account, and a folded Advanced section for your own Google sign-in app](../images/settings-cloud-drive-start.webp)

- Your password never reaches the server. The sign-in is **read-only**: it can't change or delete anything, so
  uploads can't be saved there.
- The card says how to cancel the access in your Google or Microsoft account.

<details>
<summary>More detail</summary>

![Step two of the sign-in: three numbered instructions, a button to open the sign-in page, and a box for the localhost:53682 address with a Finish button](../images/settings-cloud-signin-finish.webp)

The standard shared Google sign-in app is being retired during 2026. For a Google Drive connection that keeps
working, make your own free sign-in app (an OAuth client of type **Desktop app**) and paste its client ID and
secret under **Advanced: your own Google sign-in app** on the sign-in card: [your own Google OAuth client](../sources.md#your-own-google-oauth-client). OneDrive works with the standard
app; your own app's ID is optional.

A Google Drive or OneDrive sign-in made with more than read access says **needs reconnecting (read-only)**: click
**Reconnect read-only**.

</details>
