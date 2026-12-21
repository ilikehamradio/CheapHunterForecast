<!-- nav -->
[Start](../start.md) › [Cloud server](README.md) › **Step 2 of 5**
<!-- /nav -->

# Open ports 80 and 443

In the hosting company's **firewall** settings (also called "security group" or "firewall rules"), allow incoming
**TCP 80** and **TCP 443** from anywhere. Keep **22** (SSH) open for yourself. Don't open 8080.

**What you'll see:** the three ports in the list of allowed ports.

*(Text only: every hosting company's page looks different.)*

<details>
<summary>Why both?</summary>

Let's Encrypt checks port 80 before it gives the certificate, and the app uses 443 (`https://`).
</details>

<!-- nav-bottom -->
---

[← Back](01-create.md) · [Next →](03-run.md)
<!-- /nav-bottom -->
