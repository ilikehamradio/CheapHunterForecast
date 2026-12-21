<!-- nav -->
[Start](../start.md) › [Portainer](README.md) › **Step 7 of 10**
<!-- /nav -->

# Nginx Proxy Manager: add a proxy host

**No reverse proxy? Skip to [step 9](09-container.md).**

In Nginx Proxy Manager: **Hosts → Proxy Hosts → Add Proxy Host**, then:

1. **Domain Names:** your domain, e.g. `forecast.example.com` (its DNS must already point at this server).
2. **Forward Hostname / IP:** `cheaphunter-forecast`. **Forward Port:** `80`. Scheme `http`.
3. Turn on **Block Common Exploits**.

![Add Proxy Host, Details tab: forecast.example.com, scheme http, forward to cheaphunter-forecast port 80, Block Common Exploits on](../images/npm-02-details.webp)

**What you'll see:** the form filled in. Don't save yet.

<!-- nav-bottom -->
---

[← Back](06-running.md) · [Next →](08-ssl.md)
<!-- /nav-bottom -->
