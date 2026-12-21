<!-- nav -->
[Start](../start.md) › [Raspberry Pi](README.md) › **Step 16 of 23**
<!-- /nav -->

# Sign in

Type the password from step 8 and press Enter. **Nothing shows while you type**: that's normal.

![The terminal after signing in: Linux trailcam, the Debian notice, and the prompt hunter@trailcam:~ $](../images/pi-ssh-login.webp)

**What you'll see:** a short welcome, and the prompt `hunter@trailcam:~ $`. What you type now runs on the Pi.

<details>
<summary>If it doesn't work</summary>

- **"Permission denied, please try again":** the password was wrong. Check Caps Lock. After three tries, run the
  `ssh` command again.
- **To leave the Pi later:** type `exit`.
</details>

<!-- nav-bottom -->
---

[← Back](15-ssh.md) · [Next →](17-docker.md)
<!-- /nav-bottom -->
