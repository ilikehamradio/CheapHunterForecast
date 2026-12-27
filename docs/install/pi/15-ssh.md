<!-- nav -->
[Start](../start.md) › [Raspberry Pi](README.md) › **Step 15 of 23**
<!-- /nav -->

# Connect from your computer

1. Open a terminal on your computer: on **Windows**, **PowerShell** (Start menu, type `PowerShell`); on a **Mac**,
   **Terminal** (Spotlight, type `Terminal`); on Linux, your terminal.
2. Type this, with your user name, and press Enter:

   ```sh
   ssh hunter@trailcam.local
   ```

3. The first time, it asks whether to trust the Pi. Type `yes` and press Enter.

![A terminal: ssh hunter@trailcam.local, then The authenticity of host 'trailcam.local' can't be established, its ED25519 key fingerprint, and Are you sure you want to continue connecting (yes/no/[fingerprint])?](../images/pi-ssh-hostkey.webp)

**What you'll see:** the question about the fingerprint, only the first time.

<details>
<summary>If it doesn't work</summary>

- **"Could not resolve hostname trailcam.local":** use the Pi's address instead: `ssh hunter@192.168.50.50`.
  Some Windows versions and routers don't find `.local` names.
- **"Connection refused" or it waits:** the Pi is still starting. Wait 2 minutes and try again.
- **"REMOTE HOST IDENTIFICATION HAS CHANGED":** you wrote the card again. Run
  `ssh-keygen -R trailcam.local`, then connect again.
</details>

<!-- nav-bottom -->
---

[← Back](14-start-pi.md) · [Next →](16-sign-in.md)
<!-- /nav-bottom -->
