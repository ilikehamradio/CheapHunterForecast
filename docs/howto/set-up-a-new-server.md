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
2. **Where are your cameras?** Click **📍 Use my location**, or type or paste the latitude and longitude. Click
   **Save and continue**. This step can't be skipped: sunrise, sunset, the weather and the typical rut date all
   come from it. It's saved for your first property too.
3. **Your time zone:** type a city and pick it.
4. **Where will your phone use it?** Pick **Only at home, on my Wi-Fi** (picked for you, with your server's home
   address filled in) or **Anywhere (I have a web address)** and type your `https://` address. Not sure? Pick
   **Only at home**: you can change it later.
5. **Your photos:** check that the camera folders it found look right and click **Looks right**. No photos yet? Pick how you'll add
   them: **Upload them from this computer or phone**, **Put the cameras' SD cards into the server**, **Copy them over
   your home network**, or **They're on a NAS or in the cloud**. At the end, **Open my forecast** opens that place.
6. **Which animals live where your cameras are?** Uncheck the ones that don't, then click **Save and continue**.
7. **Animal detection:** click **Download models** (about 390 MB, once), or do it later.
8. **You're all set:** click **Save key as a file** or **Print it** ([how](save-your-admin-token.md)), then click
   **Open my forecast**.

![The setup page on a phone: Welcome to CheapHunter Forecast, the setup code filled in from the link, and a Continue button](../images/setup-code.webp)

- Moving from another server? On the first question click **Moving from another server? Restore a backup instead**
  ([how](move-to-a-new-server.md)).
- On a keyboard, **Enter** in a box moves on to the next step.
- A Raspberry Pi, or a server with a USB drive plugged in, gets one more question: **Use an external drive for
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
