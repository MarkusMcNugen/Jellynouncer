<div align="center">

<img src="images/Jellynouncer_Full.png" alt="Jellynouncer logo" width="360"/>

# Jellynouncer

**Discord notifications for what changes in a Jellyfin library.**

[![Docker Hub](https://img.shields.io/docker/pulls/markusmcnugen/jellynouncer?style=flat-square)](https://hub.docker.com/r/markusmcnugen/jellynouncer)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg?style=flat-square)](LICENSE)
[![Python](https://img.shields.io/badge/python-3.13-3776AB.svg?style=flat-square)](https://www.python.org/)

[Configuration guide](config/README.md) | [Template guide](templates/README.md) | [API reference](docs/API.md) | [Changelog](CHANGELOG.md)

Jellyfin's Webhook plugin tells Jellynouncer each time an item is added or deleted. Jellynouncer compares the item with its own copy of the library and posts to Discord only what is news: a new movie, episode or album, a file replaced by a better one, or a deletion.

</div>

---

<details>
<summary><b>Table of contents</b></summary>

- [Features](#features)
- [Quick start](#quick-start)
- [Why Jellynouncer](#why-jellynouncer)
- [How a notification is decided](#how-a-notification-is-decided)
- [Security](#security)
- [Configuration](#configuration)
- [Ports and endpoints](#ports-and-endpoints)
- [Troubleshooting](#troubleshooting)
- [Repository layout](#repository-layout)
- [Building and testing](#building-and-testing)
- [Documentation](#documentation)
- [Credits](#credits)
- [License](#license)
- [Contributing](#contributing)

</details>

---

## Features

<details open>
<summary><b>What you get</b></summary>

- Notifications for new movies, episodes, seasons, series, albums and songs, with details from Jellyfin and optional ratings from OMDb, TMDb and TVDB.
- Upgrade notifications when a file returns at a higher resolution, with another codec, more audio channels or HDR, and none when it returns worse.
- A deletion and a re-addition of the same title within 30 seconds read as one replaced or renamed file.
- Separate Discord webhooks for movies, TV and music, with a default for the rest.
- [Grouping](config/README.md) of each webhook's notifications by event, by content type or both, sent together after a delay.
- [Jinja2 templates](templates/README.md) for every notification, edited in the browser and rendered in a sandbox.
- Sends queued through Discord's rate limits, with retries.
- Notices when Jellyfin goes down and when it comes back, with how long it was gone.
- A web interface for settings, templates, notification history, logs and backups, with optional sign-in and HTTPS.
- Scheduled backups of the configuration, databases, templates and certificates, restored from the web interface.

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

The Jellyfin API key comes from Dashboard → API Keys, and the user ID from the address bar on that user's page under Dashboard → Users. A Discord webhook URL comes from Server Settings → Integrations → Webhooks.

Then point Jellyfin at it. Install the Webhook plugin from Dashboard → Plugins → Catalog, restart Jellyfin, and add a Generic Destination under Dashboard → Plugins → Webhook:

| Setting | Value |
|---|---|
| Webhook URL | `http://<jellynouncer-host>:1984/webhook` |
| Notification Type | Item Added and Item Deleted |
| Item Type | each kind to announce: Movies, Episodes, Seasons, Series, Albums, Songs |
| Send All Properties (ignores template) | on |

The plugin sends nothing for an item type left unticked. Add something to a library and it appears in Discord. The web interface is at `http://<jellynouncer-host>:1985` and has no sign-in until you turn it on; see [Security](#security).

## Why Jellynouncer

The Webhook plugin can post to Discord itself, one message per event. It keeps no record of the library, so it cannot tell a new film from a better copy of one you had, say what changed, or hold a season's episodes for a single message.

Jellynouncer keeps that record. It reads the whole library from Jellyfin at its first start and again every six hours, stores each item's resolution, codecs, audio channels and HDR format in SQLite, and checks every webhook against it. A sync stores what it finds without announcing it, so a restart or a missed webhook never floods a channel.

## How a notification is decided

- **Item Added**: Jellynouncer fetches the item from Jellyfin. An item it has not stored is announced as new. A stored item is announced as upgraded when a watched property changed, listing the changes, unless its resolution, audio channels or HDR got worse. Otherwise it is stored without a notification.
- **Item Deleted**: the deletion is held for 30 seconds. An Item Added for the same title in that time is the file being replaced: with the same content it is a rename and is not announced, otherwise it is compared with the old item as above. A deletion nothing replaces is announced.
- **Any other event** the plugin sends, such as playback or user events, is ignored.

The watched properties are resolution, video codec, audio codec, audio channels and HDR format, all on by default, plus file size and subtitles, off by default. Each can be switched under Configuration → Notifications. Turning off `filter_deletes` announces deletions at once, and turning off `filter_renames` announces renamed files.

## Security

- **Web interface sign-in** is off until you turn it on under Configuration → Web Interface. Turn it on before the interface can be reached from anywhere you do not trust.
- **HTTPS** for the web interface is set up under Configuration → SSL/Security, from a PEM or PFX certificate, a certificate signing request, or a self-signed certificate made there. From the next restart the interface listens on port 9000 over HTTPS instead of on 1985. If the certificate and key cannot be loaded, it stays on HTTP on 1985 and logs why.
- **Webhook authentication** is off by default. With Require Webhook Authentication on, under Configuration → Web Interface, a webhook is accepted only with a webhook API key created on that page: give the plugin's destination a request header `Authorization` with the value `ApiKey <key>`.
- **The webhook service's admin routes**, `/sync`, `/stats` and `/validate-templates`, always need a webhook API key.
- **Behind a reverse proxy**, a client's address is taken from `X-Forwarded-For` only when the proxy's own address is in `FORWARDED_ALLOW_IPS`, which defaults to loopback and the private ranges `10.0.0.0/8`, `172.16.0.0/12`, `192.168.0.0/16` and `fc00::/7`.

The webhook service on port 1984 serves plain HTTP; keep it on a network Jellyfin reaches directly, or put it behind a proxy that terminates TLS.

## Configuration

Settings come from the defaults, then `/app/config/config.json`, then environment variables, the later winning. The web interface edits `config.json`, and a save applies without a restart, apart from the `server`, `web_interface` and `ssl` settings (HSTS aside) and the database location, which apply at the next start. A setting that also has an environment variable keeps the variable's value. The [configuration guide](config/README.md) covers every setting.

<details>
<summary><b>Environment variables</b></summary>

| Variable | Sets |
|---|---|
| `JELLYFIN_SERVER_URL`, `JELLYFIN_API_KEY`, `JELLYFIN_USER_ID` | the Jellyfin server, an API key for it, and the user whose view of the library is read |
| `DISCORD_WEBHOOK_URL` | the default Discord webhook |
| `DISCORD_WEBHOOK_URL_MOVIES`, `DISCORD_WEBHOOK_URL_TV`, `DISCORD_WEBHOOK_URL_MUSIC` | the webhooks for movies, TV and music |
| `OMDB_API_KEY`, `TMDB_API_KEY`, `TVDB_API_KEY`, `TVDB_SUBSCRIBER_PIN` | keys for OMDb, TMDb and TVDB, each switched on under Configuration → External APIs |
| `LOG_LEVEL` | `DEBUG`, `INFO` (the default), `WARNING`, `ERROR` or `CRITICAL` |
| `LOG_DIR` | where every process writes its log, `/app/logs` by default, in place of `server.log_dir` |
| `DATA_DIR` | where the web database, the sign-in secret, the template cache and the HTTPS files are kept, `/app/data` by default, in place of `server.data_dir` |
| `TZ` | the time zone of log times and backup schedules |
| `PUID`, `PGID` | the user and group the services run as, 1000 by default |
| `JELLYNOUNCER_RUN_MODE` | `all` (the default), `webhook` or `web`: which services the container runs; the image's health check follows it |
| `JWT_SECRET_KEY` | the secret that signs sign-in tokens; when unset, one is generated once and kept in the data directory |
| `FORWARDED_ALLOW_IPS` | the proxy addresses trusted for `X-Forwarded-*` headers, as addresses or CIDR ranges separated by commas |
| `FILTER_RENAMES`, `FILTER_DELETES` | `false` announces renamed files, or deletions without the 30-second hold |
| `BACKUP_ENABLED`, `BACKUP_SCHEDULE`, `BACKUP_TIME`, `BACKUP_RETENTION_DAYS`, `BACKUP_MAX_COUNT` | the backup schedule (`hourly`, `daily`, `weekly` or `disabled`), its time of day, and how many backups to keep |
| `DEBUG` | `true` turns on the container entrypoint's own debug messages |

</details>

## Ports and endpoints

| Port | Service | Endpoints |
|---|---|---|
| 1984 | webhook service, HTTP | `POST /webhook` from Jellyfin, `GET /health`, and `POST /sync`, `GET /stats` and `GET /validate-templates` with a webhook API key |
| 1985 | web interface, HTTP | the interface, its API under `/api`, and `GET /api/health` |
| 9000 | web interface, HTTPS, once configured | the same as 1985 |

The [API reference](docs/API.md) lists every endpoint with its parameters and responses.

## Troubleshooting

- **Nothing reaches Discord**: check that the plugin's destination has Item Added ticked, the item's kind ticked under Item Type, and Send All Properties on. With `LOG_LEVEL=DEBUG` the log shows each webhook as it arrives and what was done with it.
- **Jellyfin's webhooks get 401**: webhook authentication is on and the destination sends no `Authorization: ApiKey <key>` header, or its key was revoked.
- **The web interface stopped answering on 1985**: HTTPS was configured, and the interface now listens on 9000.
- **The logs** are under `/app/logs` and on the web interface's Logs page; `docker logs jellynouncer` shows the same lines.

## Repository layout

| Path | Holds |
|---|---|
| `jellynouncer/` | the Python package: the webhook service, the web API, Discord delivery, change detection, the Jellyfin and metadata clients, and the databases |
| `main.py` | the launcher that starts the webhook service and the web interface |
| `web/` | the React web interface, built into the image |
| `templates/` | the Jinja2 notification templates shipped with the image |
| `config/` | the default `config.json` and the configuration guide |
| `docs/` | the API reference |
| `tests/` | the pytest suite |
| `tools/` | `template_hashes.py`, which records the hash of every shipped template version |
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
```

Python 3.13 and Node.js 20 are what the image builds with. The backend tests run against real SQLite databases in a temporary directory, with Jellyfin and Discord replaced by in-memory stand-ins, so they need neither.

## Documentation

- [Configuration guide](config/README.md): every setting in `config.json`, with its default.
- [Template guide](templates/README.md): the variables, filters and layouts available to notification templates.
- [API reference](docs/API.md): the endpoints of both services.
- [Changelog](CHANGELOG.md): what changed in each release.

## Credits

- [Jellyfin](https://jellyfin.org/) and its [Webhook plugin](https://github.com/jellyfin/jellyfin-plugin-webhook), whose events drive every notification, and [jellyfin-apiclient-python](https://github.com/jellyfin/jellyfin-apiclient-python) for the Jellyfin API.
- [FastAPI](https://fastapi.tiangolo.com/) and [Uvicorn](https://uvicorn.dev/) for both services, [Jinja2](https://jinja.palletsprojects.com/) for the templates, and [aiosqlite](https://github.com/omnilib/aiosqlite) for the databases.
- [OMDb](https://www.omdbapi.com/), [TMDb](https://www.themoviedb.org/) and [TheTVDB](https://thetvdb.com/) for ratings and artwork. This product uses the TMDB API but is not endorsed or certified by TMDB.
- [React](https://react.dev/), [Vite](https://vite.dev/) and [Tailwind CSS](https://tailwindcss.com/) for the web interface.

## License

MIT, see [LICENSE](LICENSE).

## Contributing

Issues and pull requests are welcome at [github.com/MarkusMcNugen/Jellynouncer](https://github.com/MarkusMcNugen/Jellynouncer). Run the checks under [Building and testing](#building-and-testing) before sending a change.
