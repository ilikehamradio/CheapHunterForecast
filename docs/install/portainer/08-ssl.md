<!-- nav -->
[Start](../start.md) › [Portainer](README.md) › **Step 8 of 10**
<!-- /nav -->

# Nginx Proxy Manager: the certificate

1. Open the **SSL** tab.
2. **SSL Certificate:** **Request a new Certificate**.
3. Turn on **Force SSL** and **HTTP/2 Support**.
4. Click **Save**. It gets a free certificate from Let's Encrypt.

![Add Proxy Host, SSL tab: Request a new Certificate, Force SSL and HTTP/2 Support on](../images/npm-03-ssl.webp)

**What you'll see:** the proxy host listed as **Online**. `https://forecast.example.com/api/v1/health` then shows
`{"ok":true,...}`.

<details>
<summary>If it doesn't work</summary>

- **"Internal Error" when saving:** Let's Encrypt couldn't reach your server: check the domain's DNS and that ports
  80 and 443 reach Nginx Proxy Manager.
- **502 Bad Gateway:** Nginx Proxy Manager isn't on the stack's network, or the forward name isn't
  `cheaphunter-forecast`.

Other proxies, access lists and single sign-on: [reverse-proxy.md](../../reverse-proxy.md).
</details>

<!-- nav-bottom -->
---

[← Back](07-proxy.md) · [Next →](09-container.md)
<!-- /nav-bottom -->
