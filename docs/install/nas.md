[Start](start.md) › **NAS**

# A NAS

> **Not tested step by step.** These pages have no screenshots of NAS apps: we haven't run the server on a NAS
> while writing them. The server is an ordinary Docker container, so it works on any NAS that runs Docker
> containers on a 64-bit processor (x86 or ARM).

1. **Check that your NAS runs Docker containers.** Synology: the **Container Manager** package. QNAP: **Container
   Station**. Unraid and TrueNAS SCALE: built in. Many of them can also run Portainer.
2. **Easiest: use Portainer** if your NAS has it (or can install it), and follow the
   [Portainer steps](portainer/README.md). Otherwise use your NAS's "project" or "compose" page with the stack
   from the Portainer steps: it's the same file.
3. **Keep the server's data on the NAS's own disks**, in the Docker volumes the stack makes (its data, and
   `photos` for photos kept on the server). Don't point them at a share mounted from another machine.
4. **Port 80 taken?** NAS web pages often use it. In the stack without a reverse proxy (it's folded under the main one),
   change `"80:80"` to `"8080:80"`; the address becomes
   `http://192.168.50.50:8080` (your NAS's address).

Then [set it up in the browser](setup/README.md). To update it later: [Update the Portainer stack](portainer/update.md)
(the same steps work in your NAS's own project page).

<details>
<summary>Photos already on the NAS?</summary>

Either mount the photo folder read-only into the container (Stack 2 in the
[full guide](../setup-guide.md#stack-2-a-photo-folder-behind-a-reverse-proxy)), or run the server somewhere else
and let it read the NAS over SFTP, SMB or WebDAV with a read-only account: [your own NAS](photos/nas.md).
</details>

---

[← Back to the start](start.md)
