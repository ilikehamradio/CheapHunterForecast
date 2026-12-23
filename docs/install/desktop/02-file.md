<!-- nav -->
[Start](../start.md) › [Windows or Mac](README.md) › **Step 2 of 4**
<!-- /nav -->

# Make the compose file

1. Make a folder, e.g. **Documents → cheaphunter**.
2. In it, make a text file named **`docker-compose.yml`** (not `.txt`) with this:

```yaml
services:
  forecast:
    image: ghcr.io/ilikehamradio/cheaphunter-forecast:0.1.24   # the newest version on the Releases page
    restart: unless-stopped
    ports:
      - "8080:80"
    volumes:
      - forecast-data:/data
volumes:
  forecast-data:
    name: cheaphunter-forecast-data
```

**What you'll see:** one file in the folder.

*(Text only, not tested.)* Port 8080 is used because port 80 is often taken on a desktop computer.

<!-- nav-bottom -->
---

[← Back](01-install.md) · [Next →](03-start.md)
<!-- /nav-bottom -->
