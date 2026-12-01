# Changelog

What changed in each Jellynouncer release.

## 2.0.0

### Upgrading

- The webhook service's `/sync`, `/stats` and `/validate-templates` now need a webhook API key, sent as `Authorization: ApiKey <key>`. Create one under Configuration → Web Interface.
- With webhook authentication on, Jellyfin's webhooks must send a webhook API key; sign-in tokens are no longer accepted there.
- Subtitle changes are no longer announced by default. An existing `config.json` keeps its setting until it is changed under Configuration → Notifications.
- Passwords are stored in a new form. Each existing account's password is converted at its next sign-in, with nothing to do.
- Client addresses behind a reverse proxy are read from `X-Forwarded-For` only when the proxy's address is in `FORWARDED_ALLOW_IPS`, which defaults to loopback and the private networks.
- Statistics recorded before this release counted some events several times and left others out. Hours recorded after the upgrade are counted correctly, and the earlier hours leave the dashboard's 24-hour view within a day.
- The image no longer sets `PORT`, `LOG_LEVEL` or `JELLYNOUNCER_RUN_MODE`, so `config.json`'s `server.port`, `server.log_level` and `server.run_mode` now take effect; a container that relied on the image's values gets the same defaults from the code. Set `JELLYNOUNCER_RUN_MODE` for a single-service container, since the health check follows it.
- Settings saved in the web interface now apply without a restart, apart from the `server`, `web_interface` and `ssl` settings and the database location.
- Settings nothing read are retired: `discord.routing`, `discord.rate_limit`, `server.host`, `server.environment`, `server.development_mode`, `server.show_docker_interfaces`, `server.allowed_hosts`, `web_interface.enabled`, `web_interface.host`, `web_interface.jwt_secret`, `web_interface.auth_enabled`, `web_interface.username`, `web_interface.password`, `ssl.force_https`, the OMDb, TMDb and TVDB `base_url`, `tvdb.access_mode`, `backup.notification_on_success` and `backup.notification_on_failure`, and the `HOST` environment variable. A `config.json` that holds them still loads; the log names them once, and saving the Configuration page removes them. The [configuration guide](config/README.md#retired-settings) says what does each job instead.
- HTTPS responses carry HSTS only with `ssl.hsts_enabled` on, which is off by default, for `ssl.hsts_max_age` seconds; they always carried it for a year. Turn it on under Configuration → SSL/Security for an install with a certificate browsers trust.
- `server.data_dir` and `server.log_dir` now place every file and log, with `DATA_DIR` and `LOG_DIR` overriding them. The web database, the sign-in secret and the template cache followed `DATA_DIR` alone, and the launcher's and web interface's logs `LOG_DIR` alone, so an install that changed either setting without its variable finds those in the configured folder from now on.
- The first start of a new version backs up the configuration, the databases and the templates before anything migrates them, this upgrade included, as `backup.auto_backup_before_upgrade` always promised. A backup that fails is logged and the start goes on.

### Security

- Notification templates render in a sandbox. A template edited in the web interface could run code in the container.
- The log viewer reads only log files from the log directory. A file name such as `../config/config.json` could read any file in the container, every API key included.
- The web API refuses requests when it cannot read its security settings, where it used to answer them without checking sign-in.
- Webhook API keys can be managed without signing in only while no user account exists.
- Sign-in tokens could be forged: the webhook service checked them against a published default secret, and the bundled compose file left the secret empty. Both services now use one secret, `JWT_SECRET_KEY` when it is set and otherwise one generated once and kept in `/app/data`, so a restart no longer signs everyone out.
- Refresh tokens work once and are stored hashed, and passwords and refresh tokens travel in request bodies instead of URLs.
- Passwords are hashed so that every character counts; only the first 72 bytes counted before.
- The web interface hides every secret in the configuration, and saving the configuration page unchanged no longer replaces stored API keys with the placeholder text.
- API keys, Discord webhook URLs, passwords and tokens are kept out of the logs: out of request logging, which now records header and parameter names only, out of the browser's log reports, out of Discord delivery messages, and out of the container's startup output with `DEBUG=true`.
- Notification history records the name of the webhook a notification went to instead of its URL, and URLs stored before are removed.
- A browser log report can no longer add lines that read as the server's own.
- The Discord test posts only to Discord webhook URLs, and the Jellyfin test sends the stored API key only to the stored server.
- With webhook authentication on, the webhook endpoint accepts only webhook API keys.
- Responses carry a stricter Content-Security-Policy and `X-XSS-Protection: 0`, and HSTS, while it is on, covers the host alone.
- Routes that skipped sign-in are gone: the SSL settings, CSR, certificate upload and test routes that were registered at startup without authentication.
- Saving the Configuration page no longer turns webhook authentication off, or sign-in that was turned on at first-run setup: the page now shows and keeps the settings in force.
- Only a signed-in user can create another account. While sign-in was off, anyone who could reach the web interface could create one that kept working once sign-in was turned on.

### Fixed

- Every webhook was answered with an error and nothing was announced.
- Items already in the database were treated as new, so upgrade detection and rename filtering never ran, and webhooks for stored items and every deletion failed.
- Nine of the fourteen shipped templates, the upgrade template among them, could not produce a notification. A quote, backslash or line break in a title broke the message, and values came out HTML-escaped.
- Notification grouping did nothing. Each webhook's grouping mode (by event, by content type, or both) now collects its new and upgraded items and sends them together when the delay after the first one ends or the item limit is reached.
- Deletions are sent with the deleted-item template.
- Discord webhook URLs from the Canary and PTB clients, older `discordapp.com` URLs and versioned API paths are accepted.
- Templates you never edited are brought up to date at startup, and template edits take effect without a restart.
- Backups, restores and backup settings work. Only the backup list and status did before.
- The raw log view applies its search, level and component filters together.
- Notification times are stored in UTC and show correctly in a browser in another time zone.
- Dashboard statistics are counted once per event, in one row per hour, and a statistics write that fails no longer fails the webhook.
- The web interface serves HTTPS when it is configured; it used to move to its HTTPS port and serve plain HTTP there. The `ssl` settings apply when enabled, otherwise the `web_interface.ssl_*` ones, from the next restart, and generating a certificate signing request works.
- Library syncs no longer hang, no longer hold webhooks back while they run, and write only the items that changed. `/sync` starts a sync and returns at once.
- The overview shows a library sync while it runs, with its progress, speed and time left, and the log reports the items stored after each batch. In a container a sync was silent from its start to its end.
- The notice that Jellyfin is back says how long it was down.
- A deletion pairs with an addition of the same episode of the same series, not with any item of the same name, and a replaced file is announced as an upgrade.
- A notification Discord rate-limits, a Jellyfin status notice included, is queued and sent when Discord allows instead of being dropped. A notification waiting for its retry no longer holds up the rest of the queue, and one Discord refuses for good is dropped at once instead of retried.
- Only real upgrades are announced. A file that comes back at a lower resolution, with fewer audio channels or without HDR is stored without a notification, and other downgrades are left out of an upgrade's list of changes.
- The log keeps tracebacks, labels times with the right time zone, rotates once instead of once per process, and is written to `LOG_DIR` by every process.
- One Jellyfin statistics snapshot is kept instead of one every five minutes.
- A webhook body that cannot be read is answered with 400 instead of 500.
- A stop signal is no longer reported as a crash.
- The overview reports real uptime, and its refreshes no longer block the page or pile up.
- Background tasks stop at shutdown, and deletions still waiting for a matching addition are logged.
- Requests to Jellyfin, OMDb and TMDb no longer stall webhooks and the web interface while they wait.
- Webhooks other than Item Added and Item Deleted, such as playback events, are ignored. Each one used to cost a Jellyfin request and a database write, and could announce an item as new.
- Setting `PORT` with the bundled `docker-compose.yml` no longer leaves the webhook service unreachable, and the webhook service listens on `server.port` or `PORT`, where the web interface and the health check look for it.
- The container's health check passes with HTTPS on and in the `webhook` and `web` run modes.
- The header's webhook status says "unhealthy" while Jellyfin is down and "starting" while the service starts, instead of "offline".
- `/health` counts the enabled Discord webhooks; it always reported none.
- The notification history lists every notification of its window; it stopped at 1,000.
- `GET /api/logs/recent` returns the web interface's log up to its `limit`.
- TVDB logs in with the subscriber PIN, so a user-supported key works, and uses `tvdb_cache_ttl_hours`, `request_timeout_seconds` and `retry_attempts`.
- A notification over Discord's size limits, a large group above all, is shortened to fit instead of refused and lost.
- Cached ratings expire after `cache_duration_hours`.
- TVDB logs in again when it stops accepting its token, instead of failing every lookup until a restart, and a TVDB rate limit holds a notification for at most `rate_limit_wait_seconds`, 60 by default and set under Configuration → External APIs, where it could hold one for an hour. The TVDB subscriber PIN can be entered there too.
- Jellyfin lists Jellynouncer under the configured client and device names.
- The database is compacted every `database.vacuum_interval_hours`; it was weekly whatever the setting.
- `TVDB_CACHE_TTL_HOURS` no longer stops the service at startup, `OMDB_API_KEY` and `TMDB_API_KEY` work on a configuration without a `metadata_services` section, and a TMDb key saved in the web interface is no longer replaced by the running one.
- An image built from a Windows checkout starts: shell scripts keep Unix line endings on every checkout.
- A new install names itself Jellynouncer to Jellyfin, and leaves the HTTPS private key and the logs out of its backups and color codes out of its container log, as the configuration guide documents; the shipped `config.json` still said JellyNotify and turned all three on.
- The overview reports the library database's size and the data directory's disk usage; it measured a database file that does not exist.
- The Configuration page shows the default notification colors when `config.json` sets none.
- The container no longer makes an empty `certificates` folder, owned by root, in the data directory; HTTPS files are kept in its `ssl` folder.
- `LICENSE` holds the MIT license text.

### Removed

- `/docs` and `/redoc` on the web interface, which the Content-Security-Policy would block.
- `/webhook/debug` on the webhook service.
- `/api/notifications/history`, a copy of `/api/notifications`.
- The availability percentage on the overview, which no measurement supported.
- The Configuration page's Host, Environment, Allowed Hosts, Development Mode and Show Docker Interfaces fields, and the Web Interface tab's Enable, Host, Username, Password and JWT Secret fields, none of which did anything.
