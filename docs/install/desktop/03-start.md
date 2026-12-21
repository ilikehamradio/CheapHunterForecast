<!-- nav -->
[Start](../start.md) › [Windows or Mac](README.md) › **Step 3 of 4**
<!-- /nav -->

# Start it

Open a terminal in that folder (**Windows:** right-click the folder in File Explorer → **Open in Terminal**;
**Mac:** Finder → the folder → right-click → **New Terminal at Folder**), and type:

```sh
docker compose up -d
docker compose logs forecast
```

**What you'll see:** the image downloading, then the container started, and in the log a setup link like
`http://YOUR-SERVER-ADDRESS/setup?code=...`. In Docker Desktop, **Containers** shows it running.

*(Text only, not tested.)*

<details>
<summary>Windows asks about the firewall</summary>

Allow it on **private networks** only, so your phone on your home Wi-Fi can reach it. Never on public networks.
</details>

<!-- nav-bottom -->
---

[← Back](02-file.md) · [Next →](04-open.md)
<!-- /nav-bottom -->
