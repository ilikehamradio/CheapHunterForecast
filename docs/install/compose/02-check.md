<!-- nav -->
[Start](../start.md) › [Docker Compose](README.md) › **Step 2 of 6**
<!-- /nav -->

# Check Docker Compose

```sh
docker compose version
```

![The terminal: docker compose version prints Docker Compose version v5.8.1](../images/compose-02-check.webp)

**What you'll see:** `Docker Compose version` with **2.24 or newer**.

<details>
<summary>If it doesn't work</summary>

- **"docker: 'compose' is not a docker command":** you have only the old `docker-compose`. Install the plugin:
  `sudo apt-get install docker-compose-plugin`.
- **"permission denied":** put `sudo` in front of the Docker commands in these steps (they all have it).
</details>

<!-- nav-bottom -->
---

[← Back](01-docker.md) · [Next →](03-files.md)
<!-- /nav-bottom -->
