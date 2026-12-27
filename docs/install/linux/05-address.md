<!-- nav -->
[Start](../start.md) › [Linux computer](README.md) › **Step 5 of 7**
<!-- /nav -->

# The address, then "Go ahead"

1. **Address CheapHunter will use:** type `http://` and this computer's address on your network, e.g.
   `http://192.168.50.50`, or press Enter to set it later in the browser.
2. It lists what it's about to do. Press **Enter** at **Go ahead? [Y/n]**.

![The installer: the address http://192.168.50.50 typed, a warning that it isn't https, the list of what it will do (create /opt/cheaphunter-forecast, write .env, create the photo folder, pull the image and start it on port 80, create the data volume), and Go ahead? [Y/n]](../images/linux-05-go-ahead.webp)

**What you'll see:** a warning that `http://` isn't encrypted (fine at home), and the list of changes.

<details>
<summary>Find this computer's address</summary>

Run `hostname -I`: the first number, like `192.168.50.50`. Give the computer a fixed address in your router
("DHCP reservation") so it never changes.
</details>

<!-- nav-bottom -->
---

[← Back](04-https.md) · [Next →](06-models.md)
<!-- /nav-bottom -->
