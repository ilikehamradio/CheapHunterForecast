<!-- nav -->
[Start](../start.md) › [Raspberry Pi](README.md) › **Step 13 of 23**
<!-- /nav -->

# Confirm, and wait

1. Imager warns that it will erase the card. Click **I understand, erase and write**.
2. Wait. It downloads the system (about 560 MB), writes it and checks it: 5 to 20 minutes.
3. When it says **Write complete!**, click **Finish** and take the card out.

![A warning box: You are about to ERASE all data on: Generic SD Card Reader. This action is PERMANENT and CANNOT be undone. Buttons Cancel and I understand, erase and write](../images/pi-imager-13-confirm.webp)

**What you'll see:** first this warning, then a progress bar, then "Write complete!":

![Write complete! Your choices, and Customisations applied: hostname, localisation, user account, Wi-Fi configured, SSH enabled. The storage device was ejected automatically](../images/pi-imager-15-done.webp)

<details>
<summary>If it doesn't work</summary>

- **It asks for your computer's password:** that's normal. Imager needs it to write to the card.
- **Write failed or verification failed:** try again; if it fails twice, the card is probably bad. Use another one.
</details>

<!-- nav-bottom -->
---

[← Back](12-write.md) · [Next →](14-start-pi.md)
<!-- /nav-bottom -->
