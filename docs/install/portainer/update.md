[Start](../start.md) › [Portainer](README.md) › **Update**

# Update the Portainer stack

Change the version in the stack and redeploy. The volumes, with your settings, photos and results, are kept.

1. [Download a backup](../../howto/download-a-backup.md) first (Settings → Backup & restore).
2. **No `- photos:/drive` line in your stack?** Stacks from v0.1.24 or older didn't have it, and then the update
   deletes photos kept on the server: [Keep your photos when you update](../../howto/keep-your-photos-when-you-update.md)
   first.
3. In Portainer: **Stacks → cheaphunter-forecast → Editor**.
4. Change the version at the end of the `image:` line to the newest on the
   [Releases](https://github.com/ilikehamradio/CheapHunterForecast/releases) page (without the `v`), e.g.
   `ghcr.io/ilikehamradio/cheaphunter-forecast:0.1.58`.
5. Click **Update the stack**, with **Re-pull image and redeploy** turned on.
6. Reload the web page. **Settings → Status → This server** shows the new version.

**What you'll see:** Portainer's "Stack successfully deployed", then the container **running** and **healthy**
again, as in [step 6](06-running.md).

![The cheaphunter-forecast stack's page: Stack details with Stop this stack and Delete this stack, and the Containers list](../images/portainer-06-deployed.webp)

<details>
<summary>On a NAS without Portainer</summary>

Open the server's project (or compose) page in your NAS's container app (Synology Container Manager, QNAP
Container Station, ...), change the same `image:` line, and redeploy or rebuild the project. Keep the volumes.
</details>

<details>
<summary>Never delete the volumes</summary>

Don't delete the stack to update it, and never delete the volumes `cheaphunter-forecast-data` (your database,
admin token and models) or `cheaphunter-internal-storage` (photos kept on this server). More:
[Updating the stack](../../setup-guide.md#portainer-updating-the-stack).
</details>

---

[← Back](README.md) · [All the ways to update](../update.md)
