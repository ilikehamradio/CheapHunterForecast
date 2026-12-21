<!-- nav -->
[Start](../start.md) › [Raspberry Pi](README.md) › **Step 17 of 23**
<!-- /nav -->

# Install Docker

Docker runs the server. Install it with Docker's own install script: type these two lines (or copy and paste them),
pressing Enter after each. When it asks for `[sudo] password for hunter`, type your password from step 8.

```sh
curl -fsSL https://get.docker.com -o get-docker.sh
sudo sh get-docker.sh
```

![The terminal on the Pi: the two commands, and the question [sudo] password for hunter](../images/pi-docker-command.webp)

**What you'll see:** the password question, then many lines while it installs. It takes **5 to 15 minutes** on a
Pi.

<details>
<summary>What does this do?</summary>

It's Docker's official install script for Debian and Raspberry Pi OS: it adds Docker's package source and installs
Docker Engine and the Compose plugin. Details:
[docs.docker.com/engine/install/debian](https://docs.docker.com/engine/install/debian/).
</details>

<!-- nav-bottom -->
---

[← Back](16-sign-in.md) · [Next →](18-docker-done.md)
<!-- /nav-bottom -->
