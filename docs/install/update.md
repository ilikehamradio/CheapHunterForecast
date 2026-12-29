[Start](start.md) › **Update**

# Update the server to a new version

A new version is out? Your settings, photos and results are kept: an update only swaps the program.

**Before you start:** [download a backup](../howto/download-a-backup.md) (Settings → Backup & restore), just in
case.

## How did you install it?

### [With the one-line installer, on a Linux computer →](linux/update.md)

You ran `curl ... install.sh | sudo bash`. Also a [cloud server](vps/update.md).

### [On a Raspberry Pi, with the Raspberry Pi steps →](pi/update.md)

The server's files are in `~/cheaphunter` on the Pi.

### [With Docker Compose, by hand →](compose/update.md)

You downloaded `docker-compose.yml` into `/opt/cheaphunter-forecast` yourself.

### [As a Portainer stack, or on a NAS →](portainer/update.md)

You pasted a stack in Portainer, or in your NAS's container app.

### [On Windows or Mac, with Docker Desktop →](desktop/update.md)

You made a `docker-compose.yml` in a folder on your computer.

<details>
<summary>Not sure?</summary>

On the server, `~/cheaphunter` means the Raspberry Pi steps, and `/opt/cheaphunter-forecast` the installer or
Docker Compose (both ways of updating work there). If you open Portainer to see the server, it's a stack.
</details>

<details>
<summary>Want to be told when a new version is out?</summary>

Turn on **Check for new versions** in Settings → Status → Updates. Once a day the server asks GitHub for the
newest version number (nothing about you is sent) and **This week** shows **Update your server** at the top when there's a newer one:
[Get told when a new version is out](../howto/get-told-when-a-new-version-is-out.md). It's off by default.
</details>

---

[← Back to the start](start.md) · All the details on one page: [Updates](../setup-guide.md#updates)
