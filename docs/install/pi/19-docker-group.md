<!-- nav -->
[Start](../start.md) › [Raspberry Pi](README.md) › **Step 19 of 23**
<!-- /nav -->

# Let your user run Docker

So you don't need `sudo` for every Docker command, add yourself to the `docker` group, then sign out and in again:

```sh
sudo usermod -aG docker $USER
exit
ssh hunter@trailcam.local
docker compose version
```

![The terminal: usermod, exit, Connection to trailcam.local closed, ssh again, the password, the welcome, then docker compose version prints Docker Compose version v5.8.1](../images/pi-docker-group.webp)

**What you'll see:** after signing in again, `Docker Compose version v2.24` or newer.

<details>
<summary>If it doesn't work</summary>

- **"permission denied while trying to connect to the Docker daemon socket":** you didn't sign out and in again.
  Type `exit`, then `ssh hunter@trailcam.local`.
</details>

<!-- nav-bottom -->
---

[← Back](18-docker-done.md) · [Next →](20-drive.md)
<!-- /nav-bottom -->
