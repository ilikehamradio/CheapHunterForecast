[Start](../start.md) › [Loose photos at the top](README.md) › **Read-only storage**

# The server can't write to this storage

Google Drive and OneDrive are connected **read-only**, a shared link is read-only, and a folder mounted into the
server is only read. The offer says so and doesn't move anything.

Pick one:

- **Pick their camera:** press **Pick their camera**, choose the camera in the **top folder** row and press **Save
  changes**. They're read where they are.
- **Move them yourself** into a camera folder (the Google Drive or OneDrive app, or your file manager). Photos the
  server had read keep their results.

<details>
<summary>An S3 or B2 key that can only read</summary>

The server can't tell a read-only key ahead of time. The move stops at the first photo with **the server isn't
allowed to write there**, and nothing is lost. Pick their camera instead, or use a key that can write and delete.
</details>

---

[← Back](README.md)
