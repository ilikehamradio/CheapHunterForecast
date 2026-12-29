---
title: Connect Google Drive or OneDrive (read-only)
summary: Pick Google Drive or OneDrive, press Get the sign-in link, allow read-only access, then paste the localhost address back and press Finish.
keywords: google drive, onedrive, microsoft, sign in, oauth, read-only, localhost 53682
synonyms: use my google drive, connect onedrive, photos are in google drive, google sign in, localhost won't load, page won't load after sign in
section: Photo source
order: 30
image: settings-cloud-drive-start.webp
disclaimers: privacy, secrets
---
1. Open **Settings → Photos & storage → Add photo storage**. Under **Cloud sign-in, read-only**, pick **Google Drive** or
   **OneDrive**.
2. Press **Get the sign-in link**, then **Open the … sign-in page**.
3. Sign in on Google's or Microsoft's own page and allow the access.
4. Your browser goes to a `localhost:53682` address that won't load. That's expected.
5. Copy that whole address from the address bar, paste it into the box and press **Finish**.
6. [Choose the folder](choose-the-photo-folder.md) that holds your camera folders.

![The Google Drive sign-in: the server asks only to read, how to cancel the access in your Google Account, Advanced: use your own sign-in app, and Get the sign-in link](../images/settings-cloud-drive-start.webp)

- Your password never reaches the server. The sign-in is **read-only**: it can't change or delete anything, so
  uploads can't be saved there.
- The page says how to cancel the access in your Google or Microsoft account.

<details>
<summary>More detail</summary>

![Step two of the sign-in, for OneDrive: three numbered instructions, a button to open the sign-in page, a box for the localhost:53682 address, and the Finish and Cancel the sign-in buttons](../images/settings-cloud-signin-finish.webp)

The standard shared Google sign-in app is being retired during 2026. For a Google Drive connection that keeps
working, make your own free sign-in app (an OAuth client of type **Desktop app**), press **Advanced: use your own
sign-in app** and paste its **Client ID** and **Client secret**:
[your own Google OAuth client](../sources.md#your-own-google-oauth-client). OneDrive works with the standard
app; your own app's ID is optional.

![Advanced opened for Google Drive: the note that the standard app is being retired during 2026, and the Client ID and Client secret boxes](../images/settings-cloud-own-app.webp)

A Google Drive or OneDrive sign-in made with more than read access says it **needs reconnecting (read-only)**: tap it
under **Where your photos are** in **Settings → Photos & storage** and press **Sign in again**.

</details>
