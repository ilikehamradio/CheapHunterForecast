<!-- nav -->
[Start](../start.md) › [Docker Compose](README.md) › **Step 3 of 6**
<!-- /nav -->

# Download the files

Make the install folder and download `docker-compose.yml` and the settings template from the newest release
(see the [Releases](https://github.com/ilikehamradio/CheapHunterForecast/releases) page):

```sh
VERSION=v0.1.33
sudo mkdir -p /opt/cheaphunter-forecast && cd /opt/cheaphunter-forecast
sudo curl -fsSLO https://github.com/ilikehamradio/CheapHunterForecast/releases/download/$VERSION/docker-compose.yml
sudo curl -fsSL -o .env.example https://github.com/ilikehamradio/CheapHunterForecast/releases/download/$VERSION/env.example
sudo cp .env.example .env && sudo chmod 600 .env
ls -la
```

![The terminal: the commands, then ls -la lists .env, .env.example and docker-compose.yml in /opt/cheaphunter-forecast](../images/compose-03-files.webp)

**What you'll see:** three files: `.env`, `.env.example` and `docker-compose.yml`.

<details>
<summary>If it doesn't work</summary>

- **"curl: (22) ... 404":** the version doesn't exist. Check the number on the Releases page; it starts with `v`.
</details>

<!-- nav-bottom -->
---

[← Back](02-check.md) · [Next →](04-settings.md)
<!-- /nav-bottom -->
