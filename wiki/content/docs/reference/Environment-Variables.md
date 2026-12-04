---
title: Environment Variables
weight: 2
---

Every environment variable the container reads. A variable that sets a `config.json` setting wins every time the configuration is read, so the setting keeps the variable's value whatever `config.json` or the Configuration page says, and the Configuration page shows it as set by its variable. [Configuration Reference](Configuration-Reference.md) describes each setting.

## Variables that set a setting

| Variable | Setting |
|---|---|
| `JELLYFIN_SERVER_URL`, `JELLYFIN_API_KEY`, `JELLYFIN_USER_ID`, `JELLYFIN_PUBLIC_URL` | `jellyfin.server_url`, `api_key`, `user_id`, `public_url` |
| `DISCORD_WEBHOOK_URL` | `discord.webhooks.default.url` |
| `DISCORD_WEBHOOK_URL_MOVIES`, `DISCORD_WEBHOOK_URL_TV`, `DISCORD_WEBHOOK_URL_MUSIC` | the `url` of `movies`, `tv` and `music` |
| `OMDB_API_KEY`, `TMDB_API_KEY`, `TVDB_API_KEY`, `MDBLIST_API_KEY` | `metadata_services.omdb.api_key`, `tmdb.api_key`, `tvdb.api_key`, `mdblist.api_key` |
| `TVDB_SUBSCRIBER_PIN`, `TVDB_CACHE_TTL_HOURS` | `metadata_services.tvdb.subscriber_pin`, `metadata_services.tvdb_cache_ttl_hours` |
| `FILTER_RENAMES`, `FILTER_DELETES` | `notifications.filter_renames`, `filter_deletes` (`true` or `false`) |
| `DATABASE_PATH`, `DATABASE_WAL_MODE` | `database.path`, `wal_mode` |
| `PORT`, `LOG_LEVEL` | `server.port`, `log_level` |
| `DATA_DIR`, `LOG_DIR` | `server.data_dir`, `log_dir` |
| `BACKUP_ENABLED`, `BACKUP_DIR`, `BACKUP_SCHEDULE`, `BACKUP_TIME` | `backup.enabled`, `backup_dir`, `schedule`, `backup_time` |
| `BACKUP_RETENTION_DAYS`, `BACKUP_MAX_COUNT`, `BACKUP_COMPRESS` | `backup.retention_days`, `max_backups`, `compress` |
| `BACKUP_INCLUDE_CONFIG`, `BACKUP_INCLUDE_DATABASE`, `BACKUP_INCLUDE_TEMPLATES`, `BACKUP_INCLUDE_SSL`, `BACKUP_INCLUDE_LOGS` | `backup.backup_config`, `backup_database`, `backup_templates`, `backup_ssl`, `backup_logs` |

## Variables with no setting

| Variable | Meaning |
|---|---|
| `JELLYNOUNCER_RUN_MODE` | which services the container starts, `all`, `webhook` or `web`, in place of `server.run_mode`; the image's health check follows it |
| `JWT_SECRET_KEY` | the secret that signs sign-in tokens, 32 bytes or more; when it is unset or shorter, one is generated once and kept in the data directory, and the log names a shorter one |
| `JELLYNOUNCER_RESET_SIGN_IN` | `1` turns sign-in off at start, so a new password can be set in the web interface; see [How To Reset A Forgotten Password](How-To-Reset-A-Forgotten-Password.md) |
| `FORWARDED_ALLOW_IPS` | the proxy addresses trusted for `X-Forwarded-*` headers, as addresses or CIDR ranges separated by commas; loopback and Docker's bridge networks (`127.0.0.0/8,::1,172.16.0.0/12`) by default, so a proxy at a LAN address must be named here |
| `PUID`, `PGID`, `TZ` | the user and group the services run as, and the time zone |
| `NO_COLOR`, `FORCE_COLOR` | log colors off or on |
| `DEBUG` | `true` turns on the container entrypoint's own debug messages, and writes its messages to `/app/logs/debug.log` too |
| `HOST` | the address the start log gives for sending webhooks and for the health check, in place of the one it detects; both services still listen on every interface |
| `JELLYNOUNCER_DISPLAY_DOCKER` | `true` adds Docker's own network interfaces to the other addresses the start log lists |
| `JELLYNOUNCER_PRODUCTION`, `JELLYNOUNCER_ALLOWED_HOSTS` | with `JELLYNOUNCER_PRODUCTION` set to any value, the web interface answers only requests for a host that `JELLYNOUNCER_ALLOWED_HOSTS` names, separated by commas; with no host named it answers every host and logs a warning |
| `JELLYNOUNCER_ENABLE_CORS`, `JELLYNOUNCER_ALLOWED_ORIGINS` | `true` lets a page from another origin call the web interface's API from a browser: the origins `JELLYNOUNCER_ALLOWED_ORIGINS` names, separated by commas, or `*` for any; without it, `http://localhost:3000`, `http://localhost:5173` and the same two on `127.0.0.1` |
| `JELLYNOUNCER_DEV_MODE` | `true` restarts the web interface when its code changes, over HTTP only; for development |
| `ENVIRONMENT` | `development` restarts the webhook service when its code changes; for development |
