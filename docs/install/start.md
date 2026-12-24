# Set up your CheapHunter Forecast server

A short question, then the next one, then one small step per page. Every page has a way back, so you can change
your mind at any point.

**What you're setting up:** a small program that runs on a computer you own. It reads your trail-camera photos,
spots the animals in them and makes the forecast the CheapHunter app shows. Your photos stay on your own
equipment.

## Where will your trail-camera photos be kept?

### [At home, on my own equipment →](home.md)

SD cards from the cameras, a USB drive, a computer or a NAS at home. Nothing goes to a cloud service.

### [In a cloud service →](cloud.md)

Nextcloud or ownCloud, a storage bucket (S3, Backblaze B2, Cloudflare R2), Google Drive or OneDrive.

<details>
<summary>Not sure?</summary>

Pick **At home**. The simplest setup is a Raspberry Pi with a USB drive: put a camera's SD card in, and the photos
are copied by themselves. You can connect a cloud service later too.
</details>

---

Already running? [Update it to a new version](update.md).

Prefer everything on one long page? [The full setup guide](../setup-guide.md) has every detail, and
[Photo sources](../sources.md) lists everything the server can read photos from.
