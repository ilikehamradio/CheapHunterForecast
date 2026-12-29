---
title: Use the server's commands (advanced)
summary: Run chforecast commands in the container, e.g. docker compose exec forecast chforecast status.
keywords: commands, terminal, cli, chforecast, docker compose exec, pair, backup, status, retry
synonyms: command line, terminal commands, ssh into server, run a command, retry failed photos, cli
section: Server and security
order: 60
image: settings-server-status.webp
disclaimers: secrets
---
Everything is in the web app; these are for people who like a terminal. Run them in the server's folder:

1. `docker compose exec forecast chforecast status`: the queue, properties, cameras and forecast.
2. `chforecast pair`: the pairing QR code and the admin access key (`--rotate` makes a new one).
3. `chforecast setup-link`: the first-run setup link, on a server not set up yet.
4. `chforecast share list`, `share create`, `share revoke`, `share delete`: share keys.
5. `chforecast backup`, `restore FILE`, `merge-results FILE`: backups.
6. `chforecast models status`, `models download`, `models check`: the detection models.
7. `chforecast retry`: try failed photos again. `chforecast recount`: count visits again.

![The Status screen in Settings: what the server is doing right now, photo counts, the version and updates](../images/settings-server-status.webp)

- `chforecast pair` prints your admin access key: run it where nobody can see your screen.
- Portainer: the container's **Console**, then the command without `docker compose exec forecast`.

Every command and option: [Commands in the README](../../README.md#commands).
