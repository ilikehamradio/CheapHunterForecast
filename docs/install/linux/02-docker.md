<!-- nav -->
[Start](../start.md) › [Linux computer](README.md) › **Step 2 of 7**
<!-- /nav -->

# Let it install Docker

If Docker isn't installed yet, the installer explains and asks. Press **Enter** (yes).

![The installer: Docker isn't installed; it can install Docker Engine and the compose plugin with Docker's official script, get.docker.com. Install Docker now? [Y/n]](../images/linux-02-docker-question.webp)

**What you'll see:** "Install Docker now? [Y/n]". Docker already installed? Then this question is skipped.

<details>
<summary>If it doesn't work</summary>

- **"Podman", "snap" or "Docker Desktop" found:** the installer explains the catch and asks. A normal Docker
  Engine is the tested choice.
- **Your Linux isn't listed by Docker's script:** install Docker by
  [Docker's own instructions](https://docs.docker.com/engine/install/), then run the installer again.
</details>

<!-- nav-bottom -->
---

[← Back](01-run.md) · [Next →](03-photos.md)
<!-- /nav-bottom -->
