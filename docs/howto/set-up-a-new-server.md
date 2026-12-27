---
title: Set up a new server in your browser
summary: Open the setup link the server shows, prove it's yours, then answer seven short questions.
keywords: first run, setup wizard, setup link, setup code, home network, install, welcome
synonyms: just installed it what now, setup page, setup code, how do I start, first time, new server, wizard
section: Getting started
order: 20
image: setup-code.webp
disclaimers: privacy, http, secrets, regs
---
A new server shows a **setup link** once, when it first starts (in the installer, or the server's log). Not
installed yet? Start with the [step-by-step setup](../install/start.md).

1. Open the setup link in a browser. The setup code is filled in for you: click **Continue**. On the same home
   network as the server you don't need the code: click **Set up this server**.
2. **Where are your cameras?** Click **Use my location**, or paste the two numbers your map app shows for the spot.
   Click **Continue**. This step can't be skipped: sunrise, sunset, the weather and the usual rut date all come
   from it. It's saved for your first property too.
3. **What time zone are the cameras in?** It's picked from your device. Change it in the list if it's wrong.
4. **Where will your phone use it?** Pick **Only at home, on my Wi-Fi** (picked for you, with your server's home
   address) or **Anywhere** and type your `https://` address. Not sure? Pick **Only at home**: you can change it
   later.
5. **Are these your cameras?** Check the camera folders it found and click **Looks right**. No photos yet? It asks
   **How will you add your photos?** Pick one, or **Decide later**. When setup is done, the place for it opens.
6. **Which animals live where your cameras are?** Uncheck the ones that don't, then click **Continue**.
7. **Find the animals in your photos?** Click **Download models** (about 390 MB, once), or **Do it later**.
8. **Save your key:** click **Save it as a file** ([more](save-your-admin-token.md)), then **Open my forecast**.

![The setup page on a phone: Welcome, the setup code filled in from the link, and a Continue button](../images/setup-code.webp)

- **Setup ends in the server's new pages**, which look like the CheapHunter app. These guides and their pictures show
  the older pages: to follow along, open **Settings → Open the older pages**
  ([more](open-the-new-pages.md)).
- Moving from another server? On the first question click **Moving from another server? Restore a backup instead**
  ([how](move-to-a-new-server.md)).
- On a keyboard, **Enter** in a box moves on to the next step.
- A USB drive for the photos, on a Raspberry Pi say? Setup doesn't ask about it. Right after setup,
  [tell the server to use the drive](use-a-usb-photo-drive.md).

<details>
<summary>More detail</summary>

Each step has its own page in the [setup steps](../install/setup/README.md). **Use my location** asks your
browser (which may use its maker's location service), rounds the position to 2 decimals (about half a mile) on your
device, and sends it only to your own server. First-run setup contacts nothing outside your server, except the
model download if you choose it.

The setup code stops working once setup is done. Lost the link? Run `docker compose exec forecast chforecast
setup-link` on the server; it shows the link and a QR code ([how the server knows you're at
home](../setup-guide.md#how-the-server-knows-youre-at-home)).

</details>
