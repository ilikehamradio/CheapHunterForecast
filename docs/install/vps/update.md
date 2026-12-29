[Start](../start.md) › [Cloud server](README.md) › **Update**

# Update the server on a cloud server

The same as on any Linux computer: run the installer one-liner again on the server, and answer `y` to
**Update it?**. It keeps the built-in HTTPS (Caddy) and your certificate.

1. [Download a backup](../../howto/download-a-backup.md) first (Settings → Backup & restore).
2. Sign in to the server with `ssh`, and run:

   ```sh
   curl -fsSL https://github.com/ilikehamradio/CheapHunterForecast/releases/latest/download/install.sh | sudo bash
   ```

3. Type `y` at **Update it?**.
4. Reload the web page. **Settings → Status → This server** shows the new version.

**What you'll see:** the same as the [Linux update](../linux/update.md).

*(Text only.)*

---

[← Back](README.md) · [All the ways to update](../update.md)
