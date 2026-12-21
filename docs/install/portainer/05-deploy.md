<!-- nav -->
[Start](../start.md) › [Portainer](README.md) › **Step 5 of 10**
<!-- /nav -->

# Deploy the stack

Scroll down. Leave **Environment variables** empty. Click **Deploy the stack**.

![The bottom of the Create stack page: Environment variables empty, Access control, and the Deploy the stack button](../images/portainer-05-deploy-button.webp)

**What you'll see:** "Deployment in progress", then the stack's page.

<details>
<summary>If it doesn't work</summary>

- **"network your-proxy-network declared as external, but could not be found":** the network name doesn't match a
  network that exists (step 4).
- **"pull access denied" or "manifest unknown":** the version in the `image:` line doesn't exist. Check it.
</details>

<!-- nav-bottom -->
---

[← Back](04-paste.md) · [Next →](06-running.md)
<!-- /nav-bottom -->
