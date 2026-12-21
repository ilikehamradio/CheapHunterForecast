<!-- nav -->
[Start](../start.md) › [Docker Compose](README.md) › **Step 1 of 6**
<!-- /nav -->

# Install Docker

Already have Docker? Skip to [step 2](02-check.md). Otherwise, with Docker's own install script:

```sh
curl -fsSL https://get.docker.com -o get-docker.sh
sudo sh get-docker.sh
```

![The end of Docker's install script: the versions of containerd, runc and docker-init, notes about rootless mode and the Docker daemon, and the prompt](../images/compose-01-docker.webp)

**What you'll see:** a few minutes of output, ending with version numbers and notes you can ignore.

<details>
<summary>Other systems</summary>

Docker's script covers Debian, Ubuntu, Raspberry Pi OS, Fedora, CentOS and RHEL. For others, see
[docs.docker.com/engine/install](https://docs.docker.com/engine/install/).
</details>

<!-- nav-bottom -->
---

[← Back](README.md) · [Next →](02-check.md)
<!-- /nav-bottom -->
