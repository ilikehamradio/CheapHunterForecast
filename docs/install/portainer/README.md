[Start](../start.md) › **Portainer**

# Set up the server as a Portainer stack

All in Portainer's web page: paste a ready-made stack, deploy it, read the setup link from the log. Optionally
put it behind Nginx Proxy Manager for an `https://` address. Ten short steps.

**What you need**

- Portainer (Community Edition is fine) managing a 64-bit Docker host (x86 or ARM).
- For `https://` from anywhere: Nginx Proxy Manager on the same Docker host, and a domain name pointed at it.

**Everything the server keeps goes in two Docker volumes**: `cheaphunter-forecast-data` (settings, results,
models) and `cheaphunter-internal-storage` (photos kept on this server). Nothing is put on the host's own disk.

### [Start with step 1 →](01-open.md)

Already set up? [Update it to a new version](update.md).

<details>
<summary>About the screenshots</summary>

They come from Portainer CE 2.45 LTS and Nginx Proxy Manager 2.17 in a throwaway Ubuntu 24.04 virtual machine,
with made-up names and addresses. The Let's Encrypt certificate in step 8 was not requested there. Portainer and
Nginx Proxy Manager are their makers' products; this project isn't connected with them.
</details>

---

[← Back](../docker.md) · All on one page: [Portainer (stacks)](../../setup-guide.md#portainer-stacks)
