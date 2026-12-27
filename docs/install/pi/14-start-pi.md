<!-- nav -->
[Start](../start.md) › [Raspberry Pi](README.md) › **Step 14 of 23**
<!-- /nav -->

# Start the Pi

1. Put the microSD card into the Pi (the slot under the board).
2. Plug in the network cable, if you use one.
3. Plug in the power. Wait about **5 minutes**: the first start sets everything up and restarts once.

![The emulated Pi's screen after starting: Debian GNU/Linux 13 trailcam tty1, My IP address is 192.168.50.50, and trailcam login](../images/pi-console.webp)

**What you'll see:** nothing, unless a screen is plugged in: then this, with the Pi's address ("My IP address
is ..."). You don't need a screen.

<details>
<summary>Find the Pi's address without a screen</summary>

Your router's web page lists connected devices: look for `trailcam`. While you're there, give it a **fixed
address** (often called "DHCP reservation" or "always use this address"), e.g. `192.168.50.50`, so the app and
your phone always find it.
</details>

<!-- nav-bottom -->
---

[← Back](13-erase.md) · [Next →](15-ssh.md)
<!-- /nav-bottom -->
