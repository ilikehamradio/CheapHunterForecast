<!-- nav -->
[Start](../start.md) › [Set it up in the browser](README.md) › **Step 8 of 8**
<!-- /nav -->

# Save your admin access key

1. Tap **Save it as a file**, or **Copy** it into a password manager. It's the key to your server: keep it somewhere
   safe.
2. **Open my forecast** stays faded until the key is saved. Saving the file does it. If you copied the key, check
   **I saved my key somewhere safe**.
3. Tap **Open my forecast**.

<img src="../../images/setup-done.webp" width="320" alt="Step 7 of 7, Save your key: the admin access key hidden, Save it as a file, Copy and Show, the I saved my key somewhere safe box, a note to check your state's regulations, and a faded Open my forecast">

**What you'll see:** your server's new pages, signed in already. They look like the CheapHunter app. The file is made
on your device: nothing is sent anywhere.

**One more tap:** the rest of this guide, and its pictures, show the server's **older pages**. To follow along, tap
**Settings** at the bottom (on the left on a computer), then **Open the older pages**. Both show the same photos and
settings: [more about the two sets of pages](../../howto/open-the-new-pages.md).

<img src="../../images/new-pages-back.webp" width="320" alt="The new pages' Settings on a phone, scrolled down to The older pages: Open the older pages. You stay signed in.">

<details>
<summary>Lost the access key later?</summary>

Any browser still signed in shows it under **Connect your phone** (top of the page) → **Type the address instead**. Or on the server:
`docker compose exec forecast chforecast pair` (Portainer: the container's **Console**, then `chforecast pair`).
</details>

<!-- nav-bottom -->
---

[← Back](08-models.md) · [Next →](../photos/README.md)
<!-- /nav-bottom -->
