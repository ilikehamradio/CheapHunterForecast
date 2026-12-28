---
title: Open the new pages first
summary: Settings → Advanced → Open the new pages first; your server's address then opens the pages that look like the CheapHunter app.
keywords: new pages, older pages, old look, new look, switch, app look, web app
synonyms: make it look like the app, change the look, go back to the old page, where did the old page go, page looks different
section: Getting started
order: 12
image: new-pages.webp
disclaimers: forecast-limits
---
Your server has two sets of pages. The older pages are one long report with tabs. The new pages use the same screens as
the CheapHunter app. Both show the same photos, cameras and forecast, and you can use either one.

1. To try the new pages without changing anything, click **Open the new pages** at the top of the older pages.
2. To make them the ones that open first, go to **Settings → Advanced** (click it to unfold), then
   **Detection and counting**.
3. Turn on **Open the new pages first** and click **Save**.

![This week in the new pages on a computer: the menu on the left, When deer are moving, and Deer times, last 14 days](../images/new-pages.webp)

To go back:

- **Just now:** in the new pages, tap **Settings → Open the older pages**. On a phone it's near the bottom of the list.
- **For good, if you turned the switch on:** in the new pages, open **Settings → Advanced** and turn off **Open these
  pages first**. It saves by itself.

![The new pages on a phone: the Forecast screen, with This week, Season log, Gallery, Patterns and Settings along the bottom](../images/new-pages-phone.webp)

![The new pages' Settings on a phone, scrolled down to The older pages: Open the older pages. You stay signed in.](../images/new-pages-back.webp)

- The switch is **off** until you turn it on. Only the owner can change it.
- **What changes:** the address of your server, your bookmarks and **Server settings** in the CheapHunter app open the
  new pages. A bookmark to one part, like Settings or the Season log, opens the same part there.
- **What stays:** your photos, settings, share keys and sign-in. Nothing is moved or counted again.
- A friend with a share key sees the new pages too, with only what you shared.
- The older pages are always at your server's address with `/old` at the end.

**Where things are in the new pages** (Settings has the same sections in both):

- **This week**, **Season log**, **Gallery**, **Patterns** and **Settings** are along the bottom, or down the left side on a computer.
- In the **Gallery**, the camera list, the calendar (**Go to date**) and **Select** are at the top right.
- **Photos** (each animal's visits) and **Teach** are in **Settings**, and so are **How to** and **How it works**.
- The **Cameras** list is at the top of **This week**, **Season log** and **Patterns**. The mix of cameras called
  **Custom…** in the older pages is **Pick cameras…** there. The animals are a list too, not buttons.
- Each camera's photo count and newest photo are in **Settings → Cameras & properties**.
- Today's sunrise, sunset and moon: tap today under **Next 7 days**.
- **Photo source** is **Photo storage**, at the top of **Settings → Photos**. **Detection and counting** is
  **Checking and counting**, in **Settings → Advanced**.

<details>
<summary>More detail</summary>

The new pages are always at your server's address with `/next/` at the end. The switch can also start on from the
server's `.env` file: `NEW_PAGES=true`. A brand-new server started that way does its first setup in the new pages too,
with the same steps: it asks about a photo drive on a Raspberry Pi or with a drive plugged in, and the last step shows the
phone's code and prints your access key. The how-tos and their pictures show the older pages, with a line about the new
pages where the steps differ.

</details>
