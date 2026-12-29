---
title: Set up a new server in your browser
summary: Open the setup link the server shows, prove it's yours, then go through seven short steps.
keywords: first run, setup wizard, setup link, setup code, home network, install, welcome
synonyms: just installed it what now, setup page, setup code, how do I start, first time, new server, wizard
section: Getting started
order: 20
image: setup-code.webp
disclaimers: privacy, http, secrets, regs
---
A new server shows a **setup link** once, when it first starts (in the installer, or the server's log). Not
installed yet? Start with the [step-by-step setup](../install/start.md).

First, open the setup link in a browser. The setup code is filled in for you: tap **Continue**. On the same home
network as the server you don't need the code: tap **Set up this server**. Then:

1. **Where are your cameras?** Tap **Use my location** (it shows on a secure https:// page), or paste the latitude and
   longitude. Tap **Continue**. This step can't be skipped: sunrise, sunset, the weather and the typical rut date all
   come from it. It's saved for your first property too.
2. **What time zone are the cameras in?** It's picked from your device. Change it if it's wrong, then tap **Continue**.
3. **Where will your phone use it?** Pick **Only at home, on my Wi-Fi** or **Anywhere** and type your `https://`
   address. Not sure? Pick **Only at home**: you can change it later. Or tap **Set it later**.
4. **Are these your cameras?** Check that the camera folders it found look right and tap **Looks right**. No photos
   yet? It asks **How will you add your photos?** Pick **Upload them from this phone or computer**, **Put the cameras'
   SD cards into the server**, **Copy them over my home network** or **They're on a NAS or in the cloud**, or tap
   **Decide later**. When setup is done, **Open my forecast** opens the page for the one you picked.
5. **Which animals live where your cameras are?** Uncheck the ones that don't, then tap **Continue**.
6. **Find the animals in your photos?** Tap **Download models** (about 390 MB, once), or **Do it later**. The download
   keeps going while you finish.
7. **You're all set:** connect your phone if you like, tap **Save it as a file** or **Print it**
   ([how](save-your-admin-token.md)), then tap **Open my forecast**.

![The first setup page: Welcome, the setup code filled in from the link, and a Continue button](../images/setup-code.webp)

- Moving from another server? On the first step tap **Moving from another server? Restore a backup instead**
  ([how](move-to-a-new-server.md)).
- **Back** takes you to the step before.
- A Raspberry Pi, or a server with a USB drive plugged in, gets one more step: **Use an external drive for
  photos**.

<details>
<summary>More detail</summary>

Each step has its own page in the [setup steps](../install/setup/README.md). **Use my location** asks your
browser (which may use its maker's location service), rounds the position to 2 decimals (about 1 km) on your
device, and sends it only to your own server. First-run setup contacts nothing outside your server, except the
model download if you choose it.

The setup code stops working once setup is done. Lost the link? Run `docker compose exec forecast chforecast
setup-link` on the server; it shows the link and a QR code ([how the server knows you're at
home](../setup-guide.md#how-the-server-knows-youre-at-home)).

</details>
