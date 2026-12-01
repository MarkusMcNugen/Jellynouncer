# Jellynouncer API reference

Jellynouncer runs two HTTP services:

| Service | Port | Used by |
|---|---|---|
| Webhook service | 1984, HTTP | Jellyfin's Webhook plugin, health checks, scripts |
| Web interface | 1985 over HTTP, or 9000 over HTTPS once HTTPS is configured | the browser interface and scripts |

Request and response bodies are JSON unless an endpoint says otherwise. An error answers with its status code and a body of the form `{"detail": "..."}`; a request body that fails validation answers 422 with `detail` as a list of `{"loc", "msg", "type"}` objects.

<details>
<summary><b>Contents</b></summary>

- [Authentication](#authentication)
- [Webhook service](#webhook-service)
- [Web interface: sign-in and accounts](#web-interface-sign-in-and-accounts)
- [Web interface: webhook API keys](#web-interface-webhook-api-keys)
- [Web interface: overview and notifications](#web-interface-overview-and-notifications)
- [Web interface: configuration and connection tests](#web-interface-configuration-and-connection-tests)
- [Web interface: templates](#web-interface-templates)
- [Web interface: logs](#web-interface-logs)
- [Web interface: HTTPS certificates](#web-interface-https-certificates)
- [Web interface: backups](#web-interface-backups)
- [Web interface: health](#web-interface-health)
- [Rate limits and bans](#rate-limits-and-bans)

</details>

## Authentication

### Web interface sign-in

Sign-in is off until it is turned on, by `POST /api/auth/setup` for the first account or under Configuration → Web Interface. While it is off, the web interface's routes answer without a token, except `POST /api/auth/register` and `PUT /api/auth/password`, which always need a signed-in user.

With sign-in on, every route except the ones marked "none" below needs an access token:

```http
Authorization: Bearer <access_token>
```

| Token | Lifetime | Use |
|---|---|---|
| Access token | 30 minutes | the `Authorization` header of each request |
| Refresh token | 7 days | `POST /api/auth/refresh` for a new pair; each refresh token works once |

A request without a valid token answers 401.

### Webhook API keys

Webhook API keys are created in the web interface, under Configuration → Web Interface, or with `POST /api/webhook-keys`. A key is shown once, when it is created, and is sent as:

```http
Authorization: ApiKey <key>
```

The webhook service's `/sync`, `/stats` and `/validate-templates` always need a key. `/webhook` needs one only while Require Webhook Authentication is on; sign-in tokens are not accepted there. A missing, unknown or revoked key answers 401 with `WWW-Authenticate: ApiKey`.

### Client addresses behind a proxy

The client address used for rate limits, bans and logs comes from `X-Forwarded-For` only when the connection comes from an address in `FORWARDED_ALLOW_IPS`: a comma-separated list of addresses and CIDR ranges, by default `127.0.0.0/8,::1,10.0.0.0/8,172.16.0.0/12,192.168.0.0/16,fc00::/7`.

## Webhook service

| Method and path | Authentication | Purpose |
|---|---|---|
| `POST /webhook` | an API key while webhook authentication is on | receives Jellyfin's events |
| `GET /health` | none | health of the service and the parts it depends on |
| `GET /stats` | API key | service, database, Discord and Jellyfin statistics |
| `POST /sync` | API key | starts a library sync |
| `GET /validate-templates` | API key | renders every template with sample data |

Every route answers 503 with `"Service not ready - still initializing"` while the service starts.

### POST /webhook

The body is what the Jellyfin Webhook plugin sends from a Generic Destination with Send All Properties on: one flat JSON object.

| Field | Type | Meaning |
|---|---|---|
| `ItemId` | string, required | the Jellyfin item id |
| `Name` | string, required | the item's name |
| `ItemType` | string, required | `Movie`, `Episode`, `Season`, `Series`, `Audio`, `MusicAlbum` and so on |
| `NotificationType` | string | `ItemAdded` or `ItemDeleted`; any other type is ignored, and a payload without one is handled as `ItemAdded` |
| `SeriesName`, `SeasonNumber`, `EpisodeNumber` | string, integer, integer | pair a deletion with the addition of the same episode |
| `Provider_imdb`, `Provider_tmdb`, `Provider_tvdb`, `Provider_tvdbslug` | string | external ids used for ratings and links |
| `ServerId`, `ServerName`, `ServerVersion`, `ServerUrl` | string | the Jellyfin server, shown in notifications |

The plugin's other properties (`Overview`, `Year`, `Genres`, the `Video_0_*`, `Audio_0_*` and `Subtitle_0_*` stream fields and so on) are accepted; Jellynouncer reads an item's details from Jellyfin itself.

The answer is 200 with what was done:

| Field | Meaning |
|---|---|
| `status` | `success`, `ignored` or `error` |
| `action` | `new_item`, `upgraded_item`, `metadata_updated` (stored without a notification), `deletion_queued` (held 30 seconds for a replacement), `item_deleted`, `rename_filtered`, `not_a_library_change`, or for errors `fetch_failed`, `deletion_failed` and `processing_failed` |
| `item_id`, `item_name` | the item |
| `changes` | for `upgraded_item`, how many changes were announced |
| `message` | a description, for errors and ignored events |
| `processing_time` | seconds |

Other answers: 400 for a body that is not a readable payload, 401 for a missing or invalid API key while webhook authentication is on, 500 when processing fails unexpectedly.

### GET /health

Answers 200 when the status is `healthy` or `degraded`, and 503 when it is `unhealthy` or `error`, which is the case while Jellyfin cannot be reached.

| Field | Meaning |
|---|---|
| `status` | `healthy`, `degraded`, `unhealthy` or `error` |
| `timestamp` | UTC, ISO 8601 |
| `components.jellyfin` | `status`, `connected`, and `server_name` and `version` when connected, or `error` |
| `components.database` | `status`, `total_items`, `db_size_mb`, `wal_mode` |
| `components.discord` | `status` (`healthy` with at least one webhook, else `warning`) and `enabled_webhooks`, the webhooks that are enabled and have a URL |
| `components.metadata_services` | `status`, `enabled`, and `cache_duration_hours` when enabled |
| `service_status` | `sync_in_progress`, `initial_sync_complete`, `server_was_offline`, `uptime_seconds` |

### GET /stats

| Field | Meaning |
|---|---|
| `service` | `version`, `uptime_seconds`, `sync_in_progress`, `initial_sync_complete` |
| `database` | item counts and database size |
| `webhooks` | `configured_webhooks`, and per webhook (`default`, `movies`, `tv`, `music`) its `name`, `enabled` and `has_url`; no URLs |
| `notification_queue` | the Discord queue: its size, and counts of queued, sent, failed and retried notifications and rate-limit hits |
| `jellyfin` | `connected`, `server_url`, `server_was_offline` |
| `timestamp`, `service_info` | when the figures were read, and the service's name and version |

### POST /sync

Starts a full library sync in the background and answers at once with `{"status": "success", "message": "Library sync started", "sync_in_progress": true}`. A sync stores what it finds without announcing it. A request while a sync runs answers 409. `GET /stats` shows when it has finished.

### GET /validate-templates

Renders every template with sample data and checks that each produces valid JSON.

| Field | Meaning |
|---|---|
| `status` | `success`, or `errors_found` when any template fails |
| `summary` | `total_templates`, `valid_templates`, `invalid_templates` |
| `templates` | per template file, its `status` and, for a failure, the `error` with its `line` and `column` when known |
| `timestamp` | UTC, ISO 8601 |

## Web interface: sign-in and accounts

| Method and path | Authentication | Body or parameters | Answer |
|---|---|---|---|
| `POST /api/auth/login` | none | `{"username", "password"}` | a token pair; 401 for wrong credentials |
| `POST /api/auth/refresh` | none | `{"refresh_token"}` | a new token pair; the refresh token sent stops working; 401 when it is not valid |
| `POST /api/auth/logout` | none | `{"refresh_token"}` | `{"message"}`; the refresh token stops working |
| `GET /api/auth/status` | none | | `{"auth_enabled", "require_webhook_auth", "has_admin"}` |
| `POST /api/auth/setup` | none | `{"username", "password", "email"}` | creates the first account, turns sign-in on, and answers `{"message"}` with a token pair; 400 once any account exists |
| `PUT /api/auth/settings` | sign-in | query parameters `auth_enabled` and `require_webhook_auth`, both `true` or `false` | `{"message", "auth_enabled", "require_webhook_auth"}` |
| `PUT /api/auth/password` | a signed-in user | `{"current_password", "new_password"}` | a token pair for this session; every other session of the account ends; 400 when the current password is wrong |
| `POST /api/auth/register` | a signed-in user | `{"username", "password", "email"}` | 201 with `{"message", "user_id"}`; 400 when the name is taken |

A token pair is `{"access_token", "refresh_token", "token_type": "Bearer", "expires_in"}`, with `expires_in` in seconds. A username is 3 to 50 letters, digits, `_` and `-`; a password has at least 8 characters; `email` may be left out.

## Web interface: webhook API keys

These routes need a signed-in user while sign-in is on, and none while it is off or before any account exists.

| Method and path | Body | Answer |
|---|---|---|
| `GET /api/webhook-keys` | | `{"keys": [...]}`, the active keys without their values: `id`, `name`, `description`, `created_at`, `last_used`, `usage_count`, `last_ip` |
| `POST /api/webhook-keys` | `{"name", "description"}`; a name of 1 to 100 characters | `{"success", "key", "id", "name", "message"}`; `key` is the only time the key is shown |
| `DELETE /api/webhook-keys/{key_id}` | | `{"success", "message"}`; 404 when no active key has that id |

## Web interface: overview and notifications

| Method and path | Parameters | Answer |
|---|---|---|
| `GET /api/overview` | | the dashboard's figures: `total_items`, `items_today`, `items_week`, `discord_webhooks`, `recent_notifications`, `queue_stats`, `system_health`, `jellyfin_stats`, `historical_stats` (hourly counts for 24 hours), `synced_items` (the database's item counts and, while a library sync runs, `is_syncing`, `sync_progress`, `items_processed`, `items_total`, `items_per_second`, `eta_seconds` and `sync_started_at`), `webhook_stats`, `notification_stats`, `filtering_stats`, `channel_routing` |
| `POST /api/overview/refresh` | | refreshes the Jellyfin statistics in the background and answers `{"success", "message", "stats"}` with the current figures |
| `GET /api/notifications` | `page` (from 1), `limit` (1 to 100, default 50), `hours` (1 to 24, default 4) | `{"notifications", "page", "limit", "total", "total_pages"}`, newest first |

Each notification has `id` (the Jellyfin item id), `name`, `type`, `event` (`new`, `upgraded` or `deleted`), `status` (`sent` or `failed`), `discord_webhook` (the webhook's name: `default`, `movies`, `tv` or `music`), `error_message`, `timestamp` (UTC with its offset), `processing_time_ms`, and `metadata` when there is any.

## Web interface: configuration and connection tests

| Method and path | Body | Answer |
|---|---|---|
| `GET /api/config` | | the configuration, with every secret replaced by `***HIDDEN***` |
| `PUT /api/config` | `{"section", "key", "value"}` | `{"success", "message"}`; 400 when the value is rejected |
| `PUT /api/config/full` | a configuration object, whole or in part | `{"success", "message"}`; 422 with the rejected fields |
| `GET /api/jellyfin/item/{item_id}` | | the item's details as Jellyfin reports them, with its codecs, resolution and image URLs; 404 when Jellyfin does not have it |
| `POST /api/test/jellyfin` | `{"server_url", "api_key", "user_id"}` | `{"success", "message", "server_name", "version"}`; 400 when the connection fails |
| `POST /api/test/discord/{webhook_name}` | `{"url"}` | posts a test message and answers `{"success", "message"}`; 400 for an address that is not a Discord webhook URL or a failed post |

A full save is merged over the stored file and validated as the application will run it before it is written. Sent back as `***HIDDEN***`, a secret keeps its stored value; the same placeholder stands for the saved API key in the Jellyfin test, but only for the saved server, and for the saved webhook's URL in the Discord test.

The webhook service applies saved settings before it handles its next webhook, without a restart. The `server`, `web_interface` and `ssl` settings and the database location take effect at the next start.

## Web interface: templates

| Method and path | Body | Answer |
|---|---|---|
| `GET /api/templates` | | the `.j2` files in the template directory: `name`, `filename`, `size`, `modified` (Unix time), `is_default` |
| `GET /api/templates/{name}` | | `{"name", "content"}`; 404 for no such template |
| `PUT /api/templates/{name}` | `{"name", "content"}` | `{"success", "message"}`; 400 when the content is not valid Jinja2 |
| `POST /api/templates/{name}/restore` | | puts back the template shipped under that name; 404 when none was shipped |

A saved template is used from the next notification on.

## Web interface: logs

| Method and path | Body or parameters | Answer |
|---|---|---|
| `GET /api/logs/files` | | `{"files": [...]}`, the log files in the log directory: `name`, `size`, `modified` (Unix time), `size_readable` |
| `GET /api/logs/recent` | `limit` (1 to 1000, default 100), `level` | `{"logs", "count"}`, the latest entries of `jellynouncer-web.log` |
| `POST /api/logs` | `{"file", "lines", "level", "component", "search"}` | `{"logs", "count"}`; each entry has `timestamp`, `level`, `component`, `message` |
| `POST /api/logs/raw` | the same | `{"content", "type": "raw"}`, the matching lines as text |
| `POST /api/logs/client` | `{"logs": [...], "sessionId", "timestamp"}` | none: writes the browser's log entries to the server log and answers `{"success", "processed", "sessionId"}` |

`file` is a log file's plain name, such as `jellynouncer.log` or `jellynouncer.log.2`, and defaults to `jellynouncer.log`; any other name, a path included, answers 404. `lines` is at most 1000 and defaults to 100. The filters narrow together: `level` matches exactly, `component` and `search` match part of the entry. A browser log entry has `timestamp`, `level`, `sessionId`, `url`, `message`, and optional `metadata` and `userAgent`; its line breaks are written escaped.

## Web interface: HTTPS certificates

| Method and path | Body | Answer |
|---|---|---|
| `POST /api/ssl/upload` | multipart form: `file`, and `type` of `cert` or `key` | `{"status", "path"}`, and for a certificate `key_path`, the stored key it was issued for or null; 400 for anything but a PEM certificate or an unencrypted PEM key |
| `POST /api/ssl/generate-csr` | `{"commonName", "country", "state", "locality", "organization", "organizationalUnit", "email", "sanList"}` | `{"status", "csr", "private_key_path"}` |
| `POST /api/ssl/generate-self-signed` | `{"commonName", "days"}`, defaults `localhost` and 365 | `{"status", "cert_path", "key_path", "valid_days"}`, and turns HTTPS on |

Certificates and keys are kept in the `ssl` folder of the data directory, and keys are written readable by their owner only. The web interface serves HTTPS on port 9000 from its next restart.

## Web interface: backups

| Method and path | Body or parameters | Answer |
|---|---|---|
| `GET /api/backup/status` | | `{"enabled", "config", "statistics", "estimated_size", "estimated_size_mb", "next_backup"}` |
| `GET /api/backup/list` | | `{"backups": [...]}`, newest first: `filename`, `size`, `created_at`, `type` (`manual`, `auto`, `pre-restore` or `test`), `compressed` |
| `POST /api/backup/create` | form field `description` | `{"success", "backup", "message"}` |
| `POST /api/backup/restore/{backup_name}` | query parameter `components`, repeated: any of `config`, `database`, `templates`, `ssl`, `logs`; default config, database and templates | backs up the current state first, then answers `{"success", "pre_restore_backup", "restored_components", "message"}`; 400 for a name that is not a backup's, 404 for a missing one, 500 naming what failed and the pre-restore backup |
| `DELETE /api/backup/{backup_name}` | | `{"success", "message"}`; 404 for a missing backup |
| `PUT /api/backup/config` | any of `enabled`, `schedule` (`hourly`, `daily`, `weekly`, `disabled`), `backup_time` (`HH:MM`), `retention_days`, `max_backups`, `compress`, `backup_config`, `backup_database`, `backup_templates`, `backup_ssl`, `backup_logs`, `backup_dir` | saves and applies the settings, answering `{"success", "message", "config"}`; 422 when they are rejected |
| `POST /api/backup/test` | | writes a configuration-only backup, deletes it, and answers `{"success", "message"}` |

These routes answer 503 until the backup system has started.

## Web interface: health

`GET /api/health`, without authentication, answers `{"status": "healthy", "timestamp", "service", "webhook_service"}`. `webhook_service` is what the webhook service's own health check on this host says:

| Value | Meaning |
|---|---|
| `online` | it answered 200 |
| `unhealthy` | it answered with a health report of a failing part, such as Jellyfin being unreachable |
| `starting` | it is still initializing |
| `offline` | nothing answered |
| `unknown` | the web interface has not loaded the configuration that names the port yet |

## Rate limits and bans

These apply to the web interface; the webhook service has neither.

- Each client may make 300 requests a minute. Past that, requests answer 429 with `Retry-After`, `X-RateLimit-Limit`, `X-RateLimit-Remaining` and `X-RateLimit-Reset`. `/api/health`, `/api/auth/status`, `/api/overview` and `/api/config` are not counted.
- Five 401 answers from `/api/auth/*` within ten minutes ban the client for 30 minutes. A banned client's requests answer 403 with `{"detail": "IP address is temporarily banned", "retry_after"}` and a `Retry-After` header.
