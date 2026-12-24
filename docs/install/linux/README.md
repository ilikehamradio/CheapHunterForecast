[Start](../start.md) › **Linux computer**

# Set up the server on a Linux computer, with the installer

One command downloads and runs the installer. It checks the computer, offers to install Docker, asks a few
questions and starts the server. Seven short steps, about 15 minutes.

**What you need**

- A 64-bit computer (x86 or ARM) running **Debian, Ubuntu** or a similar Linux, with 2 GB of memory or more. An
  old PC is fine. It must stay on.
- A terminal on it: at its keyboard, or from your own computer over SSH (`ssh you@your-computer`).
- A user that can use `sudo`.

### [Start with step 1 →](01-run.md)

Already set up? [Update it to a new version](update.md).

<details>
<summary>About the screenshots</summary>

They come from a real run of the installer in a throwaway Ubuntu 24.04 virtual machine. The computer's name
(`forecast-pc`), user (`hunter`) and address (`192.168.1.50`) are made up, and they show an older version: use the newest.
</details>

---

[← Back to the start](../start.md) · Want to do the same by hand? [Docker Compose steps](../compose/README.md) ·
All the installer's questions and options: [Installer reference](../../setup-guide.md#installer-reference)
