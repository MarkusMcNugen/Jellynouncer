<div align="center">

<img src="https://raw.githubusercontent.com/MarkusMcNugen/Jellynouncer/main/images/Jellynouncer_Full.png" alt="Jellynouncer logo" width="360"/>

# Jellynouncer

**Announces new and upgraded media from your Jellyfin library in Discord: a new movie, episode or album, or a better copy of one you already have (1080p to 4K, SDR to HDR, stereo to surround), with its ratings and artwork, posted to the channel for its kind or its library.**

[![Docker Hub](https://img.shields.io/docker/pulls/markusmcnugen/jellynouncer?style=flat-square)](https://hub.docker.com/r/markusmcnugen/jellynouncer)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg?style=flat-square)](https://github.com/MarkusMcNugen/Jellynouncer/blob/main/LICENSE)
[![Python](https://img.shields.io/badge/python-3.15-3776AB.svg?style=flat-square)](https://www.python.org/)

**[Wiki](https://wiki.variablyconstant.com/jellynouncer/)** | [Getting started](https://wiki.variablyconstant.com/jellynouncer/tutorial/Getting-Started/) | [Configuration](https://wiki.variablyconstant.com/jellynouncer/reference/Configuration-Reference/) | [Changelog](https://github.com/MarkusMcNugen/Jellynouncer/blob/main/CHANGELOG.md)

<picture>
<source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/MarkusMcNugen/Jellynouncer/main/wiki/static/screenshots/overview-dark.png">
<img src="https://raw.githubusercontent.com/MarkusMcNugen/Jellynouncer/main/wiki/static/screenshots/overview.png" alt="The web interface's Overview page: the items in Jellyfin and how many are synced, the server, the webhooks received and what was announced, and the last 24 hours">
</picture>

</div>

---

<details>
<summary><b>Table of contents</b></summary>

- [Features](#features)
- [Quick start](#quick-start)
- [Why Jellynouncer](#why-jellynouncer)
- [Ports](#ports)
- [Repository layout](#repository-layout)
- [Building and testing](#building-and-testing)
- [Wiki](#wiki)
- [Credits](#credits)
- [License](#license)
- [Contributing](#contributing)

</details>

---

## Features

<details open>
<summary><b>What you get</b></summary>

- Notifications for new movies, episodes, seasons, series, albums and songs, with details from Jellyfin and [ratings](https://wiki.variablyconstant.com/jellynouncer/how-to/How-To-Add-Ratings/) from OMDb, TMDb, TheTVDB and MDBList.
- [Books, audiobooks and music videos](https://wiki.variablyconstant.com/jellynouncer/how-to/How-To-Announce-Books-Audiobooks-And-Music-Videos/), which the Webhook plugin never sends, announced from Jellyfin's library events.
- [Upgrade notifications](https://wiki.variablyconstant.com/jellynouncer/how-to/How-To-Choose-What-Counts-As-An-Upgrade/) when a file returns at a higher resolution, with another codec, more audio channels or HDR, and none when it returns worse.
- A deletion and a re-addition of the same title within 30 seconds read as [one replaced or renamed file](https://wiki.variablyconstant.com/jellynouncer/explanation/Replacements-And-Deletions/).
- [Separate Discord webhooks](https://wiki.variablyconstant.com/jellynouncer/how-to/How-To-Send-Posts-To-Different-Channels/) for movies, TV and music, with a default for the rest, a setting for each Jellyfin library, and posts in forum channels.
- [Grouping](https://wiki.variablyconstant.com/jellynouncer/how-to/How-To-Group-Notifications/) of each webhook's new and upgraded items into one post, by event or by kind, after a delay.
- [Jinja2 templates](https://wiki.variablyconstant.com/jellynouncer/how-to/How-To-Change-What-A-Post-Shows/) for every notification, edited in the browser and rendered in a sandbox.
- Sends queued through Discord's rate limits, with retries.
- Notices when Jellyfin goes down and when it comes back, with how long it was gone.
- A [web interface](https://wiki.variablyconstant.com/jellynouncer/reference/Web-Interface/) for settings, templates, notification history, logs and backups, with optional [sign-in and HTTPS](https://wiki.variablyconstant.com/jellynouncer/how-to/How-To-Turn-On-Sign-In-And-HTTPS/).
- [Scheduled backups](https://wiki.variablyconstant.com/jellynouncer/how-to/How-To-Back-Up-And-Restore/) of the configuration, databases, templates and certificates, restored from the web interface.

</details>

## Quick start

Jellynouncer runs as one container. Save this as `docker-compose.yml` with your own values:

```yaml
services:
  jellynouncer:
    image: markusmcnugen/jellynouncer:latest
    container_name: jellynouncer
    restart: unless-stopped
    ports:
      - "1984:1984"   # webhook service, which Jellyfin posts to
      - "1985:1985"   # web interface
    environment:
      - JELLYFIN_SERVER_URL=http://jellyfin:8096
      - JELLYFIN_API_KEY=your-jellyfin-api-key
      - JELLYFIN_USER_ID=your-jellyfin-user-id
      - JELLYFIN_PUBLIC_URL=https://jellyfin.example.com
      - DISCORD_WEBHOOK_URL=https://discord.com/api/webhooks/your-webhook-id/your-webhook-token
      - TZ=America/New_York
    volumes:
      - ./config:/app/config
      - ./data:/app/data
      - ./logs:/app/logs
      - ./templates:/app/templates
```

```text
docker compose up -d
```

The Jellyfin API key comes from Dashboard → API Keys, and the user ID from the address bar on that user's page under Dashboard → Users. `JELLYFIN_PUBLIC_URL` is the address people open Jellyfin at, which posts link to; leave it out when `JELLYFIN_SERVER_URL` is that address already ([How To Set The Public Address](https://wiki.variablyconstant.com/jellynouncer/how-to/How-To-Set-The-Public-Address/)). A Discord webhook URL comes from Server Settings → Integrations → Webhooks.

Then install the Webhook plugin in Jellyfin from Dashboard → Plugins → Catalog, restart Jellyfin, and add a Generic Destination under Dashboard → Plugins → Webhook:

| Setting | Value |
|---|---|
| Webhook URL | `http://<jellynouncer-host>:1984/webhook` |
| Notification Type | Item Added and Item Deleted |
| Item Type | each kind to announce: Movies, Episodes, Seasons, Series, Albums, Songs |
| Send All Properties (ignores template) | on |

Add something to a library and it appears in Discord. Books, audiobooks and music videos need Quick Connect on in Jellyfin (Dashboard → General) instead of a plugin setting. The web interface is at `http://<jellynouncer-host>:1985` and has no sign-in until you turn it on. [Getting Started](https://wiki.variablyconstant.com/jellynouncer/tutorial/Getting-Started/) shows each step with the container's real output.

## Why Jellynouncer

The Webhook plugin can post to Discord itself, one message per event. It keeps no record of the library, so it cannot tell a new film from a better copy of one you had, say what changed, or hold a season's episodes for a single message.

Jellynouncer keeps that record. It reads the whole library from Jellyfin at its first start, then every 10 minutes only what Jellyfin saved since, with a full check once a day for removed items. It stores each item's resolution, codecs, audio channels and HDR format in SQLite and checks every webhook against it. A sync stores what it finds without announcing it, so a restart or a missed webhook never floods a channel. [How A Notification Is Decided](https://wiki.variablyconstant.com/jellynouncer/explanation/How-A-Notification-Is-Decided/) follows an event from Jellyfin to a post.

## Ports

| Port | Service | Used by |
|---|---|---|
| 1984 | webhook service, HTTP | Jellyfin's Webhook plugin, health checks and scripts |
| 1985 | web interface, HTTP | the browser and scripts |
| 9000 | web interface over HTTPS, in place of 1985 once HTTPS is set up | the same |

[Web API Reference](https://wiki.variablyconstant.com/jellynouncer/reference/Web-API-Reference/) lists every endpoint of both services, with answers from a real install.

## Repository layout

| Path | Holds |
|---|---|
| `jellynouncer/` | the Python package: the webhook service, the web API, Discord delivery, change detection, the Jellyfin and metadata clients, and the databases |
| `main.py` | the launcher that starts the webhook service and the web interface |
| `web/` | the React web interface, built into the image |
| `templates/` | the Jinja2 notification templates shipped with the image |
| `config/` | the default `config.json` |
| `wiki/` | the wiki: its pages, the screenshots of every web interface page and Discord post in light and dark, and a Hugo site for building it locally |
| `tests/` | the pytest suite |
| `tools/` | `template_hashes.py`, which records the hash of every shipped template version |
| `images/` | the logo |
| `Dockerfile`, `docker-entrypoint.sh`, `docker-compose.yml` | the image, its startup script, and a compose file that builds it |
| `CHANGELOG.md` | what changed in each release |

## Building and testing

```text
python -m venv .venv
.venv/bin/pip install -r requirements.txt -r dev-requirements.txt
.venv/bin/python -m pytest -q                        # the backend suite

cd web
npm ci
npx eslint . && npx vitest run && npx vite build     # the web interface's lint, tests and build

docker build -t jellynouncer .                       # the image, from the repository root
hugo --source wiki                                   # a local build of the wiki, with Hugo extended and Go
```

Python 3.15 and Node.js 26 are what the image builds with. The backend tests run against real SQLite databases in a temporary directory, with Jellyfin and Discord replaced by in-memory stand-ins, so they need neither.

## Wiki

The wiki is at **[wiki.variablyconstant.com/jellynouncer](https://wiki.variablyconstant.com/jellynouncer/)**, built from the pages in [`wiki/content/docs/`](https://github.com/MarkusMcNugen/Jellynouncer/tree/main/wiki/content/docs). Its pages are organized by the Diataxis framework:

- a tutorial, Getting Started, from the compose file to the first post;
- twelve how-to guides: the Webhook plugin, channels for each kind and library, grouping, ratings, templates, books, audiobooks and music videos, upgrades, the public address, sign-in and HTTPS, a forgotten password, backups, and troubleshooting;
- six explanations: how a notification is decided, the library sync, replacements and deletions, ratings and their sources, templates and the sandbox, and security;
- seven reference pages: every setting, every environment variable, every template variable, every API endpoint, every kind of Discord post, every page of the web interface, and the checks that scan the image.

Every page is written from the source, and the output on its pages comes from a real install.

## Credits

- [Jellyfin](https://jellyfin.org/) and its [Webhook plugin](https://github.com/jellyfin/jellyfin-plugin-webhook), whose events drive the notifications for movies, TV and music, and [jellyfin-apiclient-python](https://github.com/jellyfin/jellyfin-apiclient-python) for the Jellyfin API.
- [FastAPI](https://fastapi.tiangolo.com/) and [Uvicorn](https://uvicorn.dev/) for both services, [Jinja2](https://jinja.palletsprojects.com/) for the templates, and [aiosqlite](https://github.com/omnilib/aiosqlite) for the databases.
- [OMDb](https://www.omdbapi.com/), [TMDb](https://www.themoviedb.org/), [TheTVDB](https://thetvdb.com/) and [MDBList](https://mdblist.com/) for ratings and artwork, and [Wikidata](https://www.wikidata.org/) for the rating sites' pages. This product uses the TMDB API but is not endorsed or certified by TMDB.
- [React](https://react.dev/), [Vite](https://vite.dev/) and [Tailwind CSS](https://tailwindcss.com/) for the web interface, and [Hugo](https://gohugo.io/) with [Hextra](https://imfing.github.io/hextra/) for the wiki's local build.

## License

MIT, see [LICENSE](https://github.com/MarkusMcNugen/Jellynouncer/blob/main/LICENSE).

## Contributing

Issues and pull requests are welcome at [github.com/MarkusMcNugen/Jellynouncer](https://github.com/MarkusMcNugen/Jellynouncer). Run the checks under [Building and testing](#building-and-testing) before sending a change.
