<!-- nav -->
[Start](../start.md) › [Portainer](README.md) › **Step 6 of 10**
<!-- /nav -->

# The stack is running

Portainer opens the stack's page. Further down, the **cheaphunter-forecast** container is listed.

![The cheaphunter-forecast stack's page: Stack details with Stop this stack and Delete this stack, and the Containers list](../images/portainer-06-deployed.webp)

**What you'll see:** the stack, and its container **running**, then **healthy** after a minute.

<details>
<summary>Don't delete the volume</summary>

To update later, change the version and click **Update the stack**. Never delete the volumes
`cheaphunter-forecast-data` (your database, token and models) or `cheaphunter-internal-storage` (photos kept on
this server: uploads, the SFTP inbox and SD cards).
[Updating the stack](../../setup-guide.md#portainer-updating-the-stack).
</details>

<!-- nav-bottom -->
---

[← Back](05-deploy.md) · [Next →](07-proxy.md)
<!-- /nav-bottom -->
