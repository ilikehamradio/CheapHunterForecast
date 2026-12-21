<!-- nav -->
[Start](../start.md) › [Docker Compose](README.md) › **Step 5 of 6**
<!-- /nav -->

# Start the server

```sh
sudo docker compose pull
sudo docker compose up -d
```

![The terminal: docker compose pull shows the image Pulled; docker compose up -d shows the network, the volumes and the container Created and Started](../images/compose-05-up.webp)

**What you'll see:** "Pulled", then the network, volumes and container **Created** and **Started**.

<details>
<summary>If it doesn't work</summary>

- **"port is already allocated":** something else uses port 80. Set `HTTP_PORT=8080` in `.env` and run
  `sudo docker compose up -d` again; the address gets `:8080` at the end.
</details>

<!-- nav-bottom -->
---

[← Back](04-settings.md) · [Next →](06-link.md)
<!-- /nav-bottom -->
