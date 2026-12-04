---
title: Web API Reference
weight: 4
---

Jellynouncer runs two HTTP services:

| Service | Port | Used by |
|---|---|---|
| Webhook service | 1984, HTTP | Jellyfin's Webhook plugin, health checks, scripts |
| Web interface | 1985 over HTTP, or 9000 over HTTPS once HTTPS is set up | the browser interface and scripts |

`GET /` on the web interface's port serves the interface itself; an image built without its pages answers it with 503 and the steps to build them.

Request and response bodies are JSON unless an endpoint says otherwise. An error returns its status code and a body of the form `{"detail": "..."}`; a request body that fails validation returns 422 with `detail` as a list of `{"loc", "msg", "type"}` objects.

The examples are real answers from Jellynouncer 2.1.0 on a library of about 101,000 items. Jellyfin's address is replaced with an example, a webhook key shows as `wh_<key>`, and long lists are cut to their first entries.

## Authentication

### Web interface sign-in

Sign-in is off until it is turned on, by `POST /api/auth/setup` for the first account or on the Configuration page's Web interface tab. While it is off, the web interface's routes work without a token, except `POST /api/auth/register` and `PUT /api/auth/password`, which always need a signed-in user. `GET /api/auth/status` says which, and needs no token:

```json
{
  "auth_enabled": false,
  "require_webhook_auth": false,
  "has_admin": true,
  "can_change": true,
  "username": "jntest"
}
```

With sign-in on, every route except the ones marked "none" below needs an access token:

```http
Authorization: Bearer <access_token>
```

An account is an admin or view-only. The first account, from `POST /api/auth/setup`, is an admin, and `POST /api/auth/register` makes either kind. A view-only account can use every route that reads, but a route that changes something answers it 403: saving the configuration, the templates and the backup settings, making, restoring and deleting backups, the certificate routes, webhook API keys, the connection tests, new accounts and the sign-in settings. It can still sign in and out, renew its session, change its own password, query the logs and refresh the overview. `can_change` in `GET /api/auth/status` says whether the account the token names may change things; while sign-in is off, anyone may. A removed account's tokens stop working at once.

| Token | Lifetime | Use |
|---|---|---|
| Access token | 30 minutes | the `Authorization` header of each request |
| Refresh token | 7 days | `POST /api/auth/refresh` for a new pair; each refresh token works once |

A request without a valid token is refused with 401.

### Webhook API keys

Webhook API keys are made with Create a webhook key under Webhook keys on the Configuration page's Web interface tab, or with `POST /api/webhook-keys`. A key is shown once, when it is made, and is sent as:

```http
Authorization: ApiKey <key>
```

The webhook service's `/sync`, `/stats` and `/validate-templates` always need a key. `/webhook` needs one only while Require a webhook key from Jellyfin is on; sign-in tokens are not accepted there. A request with a missing, unknown or revoked key is refused with 401:

```http
HTTP/1.1 401 Unauthorized
WWW-Authenticate: ApiKey

{"detail": "Send 'Authorization: ApiKey <key>' with a webhook API key created in the web interface"}
```

### Client addresses behind a proxy

The client address used for rate limits, bans and logs comes from `X-Forwarded-For` only when the connection comes from an address in `FORWARDED_ALLOW_IPS`: a comma-separated list of addresses and CIDR ranges, by default `127.0.0.0/8,::1,172.16.0.0/12`, which is loopback and the range Docker gives its bridge networks. A proxy at any other address, such as one on another machine on the LAN, is trusted only once `FORWARDED_ALLOW_IPS` names it; until then every client it passes on shares the proxy's address for the limits and bans.

## Webhook service

| Method and path | Authentication | Purpose |
|---|---|---|
| `POST /webhook` | an API key while webhook authentication is on | receives Jellyfin's events |
| `GET /health` | none | health of the service and the parts it depends on |
| `GET /stats` | API key | service, database, Discord and Jellyfin statistics |
| `POST /sync` | API key | starts a library sync |
| `GET /validate-templates` | API key | renders every template with sample data |

Every route returns 503 with `"Service not ready - still initializing"` while the service starts. The service has no other routes: no interactive API pages and no OpenAPI schema.

### POST /webhook

The body is what the Jellyfin Webhook plugin sends from a Generic Destination with Send All Properties on: one flat JSON object.

| Field | Type | Meaning |
|---|---|---|
| `ItemId` | string, required | the Jellyfin item id |
| `Name` | string, required | the item's name |
| `ItemType` | string, required | `Movie`, `Episode`, `Season`, `Series`, `Audio`, `MusicAlbum` and so on |
| `NotificationType` | string | `ItemAdded` or `ItemDeleted`; any other type is ignored, and a payload without one is handled as `ItemAdded` |
| `SeriesName`, `SeasonNumber`, `EpisodeNumber` | string, integer, integer | pair a deletion with the addition of the same episode |
| `Provider_imdb`, `Provider_tmdb`, `Provider_tvdb`, `Provider_tvdbslug` | string | external IDs used for ratings and links |
| `ServerId`, `ServerName`, `ServerVersion`, `ServerUrl` | string | the Jellyfin server, shown in notifications |

The plugin's other properties (`Overview`, `Year`, `Genres`, the `Video_0_*`, `Audio_0_*` and `Subtitle_0_*` stream fields and so on) are accepted; Jellynouncer reads an item's details from Jellyfin itself.

The response is 200 with what was done:

| Field | Meaning |
|---|---|
| `status` | `success`, `ignored` or `error` |
| `action` | `new_item`, `upgraded_item`, `metadata_updated` (stored without a notification), `deletion_queued` (held 30 seconds for a replacement), `item_deleted`, `rename_filtered`, `not_a_library_change`, or for errors `fetch_failed`, `deletion_failed` and `processing_failed` |
| `item_id`, `item_name` | the item |
| `changes` | for `upgraded_item`, how many changes were announced |
| `message` | a description, for errors and ignored events |
| `processing_time` | seconds |

An `ItemAdded` for a movie Jellynouncer already has, with nothing changed, is stored without a post:

```json
{
  "status": "success",
  "action": "metadata_updated",
  "item_id": "659c52c72686071df92399851565b840",
  "item_name": "The Wrecking Crew",
  "processing_time": 0.218
}
```

The same webhook as a `PlaybackStart` is ignored:

```json
{
  "status": "ignored",
  "action": "not_a_library_change",
  "item_id": "659c52c72686071df92399851565b840",
  "item_name": "The Wrecking Crew",
  "message": "PlaybackStart webhooks are not announced"
}
```

Other responses: 400 for a body that is not a readable payload, 401 for a missing or invalid API key while webhook authentication is on, 500 when processing fails unexpectedly.

### GET /health

Returns 200 when the status is `healthy` or `degraded`, and 503 when it is `unhealthy` or `error`, which is the case while Jellyfin cannot be reached.

| Field | Meaning |
|---|---|
| `status` | `healthy`, `degraded`, `unhealthy` or `error` |
| `timestamp` | UTC, ISO 8601 |
| `components.jellyfin` | `status`, `connected`, and `server_name` and `version` when connected, or `error` |
| `components.database` | `status`, `total_items`, `db_size_mb`, `wal_mode` |
| `components.discord` | `status` (`healthy` with at least one webhook, else `warning`) and `enabled_webhooks`, the webhooks that are enabled and have a URL |
| `components.metadata_services` | `status`, `enabled`, and `cache_duration_hours` when enabled |
| `service_status` | `sync_in_progress`, `initial_sync_complete`, `server_was_offline`, `uptime_seconds` |

<details>
<summary><b>Example</b></summary>

```json
{
  "status": "healthy",
  "timestamp": "2026-12-03T01:21:00.478561+00:00",
  "components": {
    "jellyfin": {
      "status": "healthy",
      "connected": true,
      "server_name": "McNugen Entertainment",
      "version": "12.4.0"
    },
    "database": {
      "status": "healthy",
      "total_items": 101034,
      "db_size_mb": 443.57421875,
      "wal_mode": true
    },
    "discord": {
      "status": "healthy",
      "enabled_webhooks": 1
    },
    "metadata_services": {
      "status": "healthy",
      "enabled": true,
      "cache_duration_hours": 168
    }
  },
  "service_status": {
    "sync_in_progress": false,
    "initial_sync_complete": true,
    "server_was_offline": false,
    "uptime_seconds": 47.94
  }
}
```

</details>

### GET /stats

| Field | Meaning |
|---|---|
| `service` | `version`, `uptime_seconds`, `sync_in_progress`, `initial_sync_complete` |
| `database` | `total_items` and `item_counts` by kind, `db_size_mb`, `wal_mode`, `recent_additions` (items stored in the last 24 hours), the last library sync's `last_sync_time`, `sync_type` and `sync_timestamp`, `last_full_check`, and `sync_progress` while a sync runs |
| `webhooks` | `configured_webhooks`, the webhooks that are enabled and have a URL; `webhook_types`, each webhook's (`default`, `movies`, `tv`, `music`) `name`, `enabled` and `has_url`, never its URL; `rate_limits`, the webhooks posted to since the service started; `session_initialized` and `templates_initialized`; and `template_performance`, the template renderer's counts since the start |
| `notification_queue` | the Discord queue since the service started: notifications queued, sent, failed and retried, rate-limit hits, its size now and its limits |
| `jellyfin` | `connected`, `server_url`, `server_was_offline` |
| `timestamp`, `service_info` | when the figures were read, and the service's name, version and author |

<details>
<summary><b>Example</b>, a minute after a start</summary>

```json
{
  "service": {
    "version": "2.1.0",
    "uptime_seconds": 47.95,
    "sync_in_progress": false,
    "initial_sync_complete": true
  },
  "database": {
    "total_items": 101034,
    "item_counts": {
      "Episode": 90622,
      "Season": 5943,
      "Movie": 2899,
      "Series": 1570
    },
    "db_size_mb": 443.57421875,
    "wal_mode": true,
    "recent_additions": 68,
    "last_sync_time": "2026-12-03T01:20:20.461133+00:00",
    "sync_type": "changes",
    "sync_timestamp": "2026-12-03T01:20:20.461133+00:00",
    "last_full_check": "2026-12-02T08:00:24.654599+00:00",
    "sync_progress": null
  },
  "webhooks": {
    "configured_webhooks": 1,
    "webhook_types": {
      "default": {
        "enabled": true,
        "name": "General",
        "has_url": true
      },
      "movies": {
        "enabled": false,
        "name": "Movies",
        "has_url": false
      },
      "tv": {
        "enabled": false,
        "name": "TV Shows",
        "has_url": false
      },
      "music": {
        "enabled": false,
        "name": "Music",
        "has_url": false
      }
    },
    "rate_limits": 0,
    "session_initialized": true,
    "templates_initialized": true,
    "template_performance": {
      "render_count": 0,
      "cache_hits": 0,
      "cache_misses": 0,
      "slowest_render_ms": 0.0,
      "slowest_template": "",
      "avg_render_time_ms": 0,
      "cache_hit_rate": 0
    }
  },
  "notification_queue": {
    "total_queued": 0,
    "total_sent": 0,
    "total_failed": 0,
    "total_retried": 0,
    "current_queue_size": 0,
    "rate_limit_hits": 0,
    "queue_utilization": 0.0,
    "success_rate": 100,
    "max_queue_size": 1000,
    "max_retries": 3
  },
  "jellyfin": {
    "connected": true,
    "server_url": "http://jellyfin:8096",
    "server_was_offline": false
  },
  "timestamp": "2026-12-03T01:21:00.934396+00:00",
  "service_info": {
    "name": "Jellynouncer",
    "version": "2.1.0",
    "author": "Mark Newton"
  }
}
```

</details>

### POST /sync

Starts a full library sync in the background and returns at once with `{"status": "success", "message": "Library sync started", "sync_in_progress": true}`. A sync stores what it finds without announcing it. A request while a sync runs is refused with 409. `GET /stats` shows when it has finished.

### GET /validate-templates

Renders every template with sample data and checks that each produces valid JSON.

| Field | Meaning |
|---|---|
| `status` | `success`, or `errors_found` when any template fails |
| `summary` | `total_templates`, `valid_templates`, `invalid_templates` |
| `templates` | per template file, its `status`: `✅ Valid`, or for a failure `❌ Template Syntax Error`, `❌ JSON Invalid` or `❌ Render Error` with the `error`, and its `line` and `column` when known |
| `timestamp` | UTC, ISO 8601 |

An answer, with the first three of its 14 templates:

```json
{
  "status": "success",
  "summary": {
    "total_templates": 14,
    "valid_templates": 14,
    "invalid_templates": 0
  },
  "templates": {
    "deleted_item.j2": {
      "status": "✅ Valid",
      "error": null
    },
    "new_item-compact.j2": {
      "status": "✅ Valid",
      "error": null
    },
    "new_item-full.j2": {
      "status": "✅ Valid",
      "error": null
    }
  },
  "timestamp": "2026-12-03T01:21:00.970025+00:00"
}
```

## Web interface: sign-in and accounts

| Method and path | Authentication | Body or parameters | Returns |
|---|---|---|---|
| `POST /api/auth/login` | none | `{"username", "password"}` | a token pair; 401 for wrong credentials |
| `POST /api/auth/refresh` | none | `{"refresh_token"}` | a new token pair; the refresh token sent stops working; 401 when it is not valid |
| `POST /api/auth/logout` | none | `{"refresh_token"}` | `{"message"}`; the refresh token stops working |
| `GET /api/auth/status` | none | | `{"auth_enabled", "require_webhook_auth", "has_admin", "can_change"}`, and while sign-in is off the first account's `"username"`; `can_change` is for the account a token names, if one is sent |
| `POST /api/auth/setup` | none | `{"username", "password", "email"}` | creates the first account, turns sign-in on, and returns `{"message"}` with a token pair; 400 once any account exists |
| `POST /api/auth/reset-password` | sign-in | `{"new_password"}` | while sign-in is off, gives the first account the new password and ends its sessions, and returns `{"username"}`; 403 while sign-in is on, 404 with no account |
| `PUT /api/auth/settings` | an admin | query parameters `auth_enabled` and `require_webhook_auth`, both `true` or `false` | `{"message", "auth_enabled", "require_webhook_auth"}` |
| `PUT /api/auth/password` | a signed-in user | `{"current_password", "new_password"}` | a token pair for this session; every other session of the account ends; 400 when the current password is wrong |
| `POST /api/auth/register` | an admin, signed in | `{"username", "password", "email", "is_admin"}`; without `is_admin`, a view-only account | 201 with `{"message", "user_id", "is_admin"}`; 400 when the name is taken |
| `GET /api/auth/accounts` | sign-in | | `{"accounts": [{"id", "username", "is_admin"}]}`, oldest first |
| `DELETE /api/auth/accounts/{user_id}` | an admin | | removes the account and ends its sessions, and returns `{"removed", "self"}`; 404 for no such account, 409 for the last admin |

A token pair is `{"access_token", "refresh_token", "token_type": "Bearer", "expires_in"}`, with `expires_in` in seconds. A username is 3 to 50 letters, digits, `_` and `-`; a password has at least 8 characters; `email` may be left out.

## Web interface: webhook API keys

These routes need a signed-in user while sign-in is on, and none while it is off or before any account exists.

| Method and path | Body | Returns |
|---|---|---|
| `GET /api/webhook-keys` | | `{"keys": [...]}`, the active keys without their values: `id`, `name`, `description`, `created_at` and `last_used` in UTC, `usage_count`, `last_ip` |
| `POST /api/webhook-keys` | `{"name", "description"}`; a name of 1 to 100 characters | `{"success", "key", "id", "name", "message"}`; `key` is the only time the key is shown |
| `DELETE /api/webhook-keys/{key_id}` | | `{"success", "message"}`; 404 when no active key has that id |

A key made with `{"name": "wiki capture", "description": "made and revoked by the wiki capture"}`:

```json
{
  "success": true,
  "key": "wh_<key>",
  "id": 8,
  "name": "wiki capture",
  "message": "API key created successfully. Save this key securely - it cannot be viewed again."
}
```

The same key in the list, once it had been used twice:

```json
{
  "keys": [
    {
      "id": 8,
      "name": "wiki capture",
      "description": "made and revoked by the wiki capture",
      "created_at": "2026-12-03 01:21:00",
      "last_used": "2026-12-03 01:21:00",
      "usage_count": 2,
      "last_ip": "127.0.0.1"
    }
  ]
}
```

And revoked:

```json
{
  "success": true,
  "message": "API key revoked successfully"
}
```

## Web interface: overview and notifications

| Method and path | Parameters | Returns |
|---|---|---|
| `GET /api/overview` | | the Overview page's figures, below |
| `POST /api/overview/refresh` | | reads Jellyfin's figures again in the background and returns `{"success", "message", "stats"}` with the current ones |
| `GET /api/notifications` | `page` (from 1), `limit` (1 to 100, default 50), `hours` (1 to 24, default 4) | `{"notifications", "page", "limit", "total", "total_pages"}`, newest first |

### GET /api/overview

| Field | Meaning |
|---|---|
| `total_items` | the items in the library database |
| `items_today` | the new and upgraded items announced in the last 24 hours |
| `recent_notifications` | the last 10 notifications of the last 24 hours, as `GET /api/notifications` lists them |
| `system_health` | `database`, whether the library database answered, and its size in `database_size_mb`; the web interface's `uptime_hours`; and the system's `cpu_usage` since the previous request (so the first request reads 0), `memory_usage` and `disk_usage`, in percent |
| `jellyfin_stats` | Jellyfin's own figures: the server's name, version and id, its users, its items by kind, each library's kind and item count, its plugins, and `last_check`; read again in the background once they are an hour old |
| `historical_stats` | hourly counts for the last 24 hours, newest first, in `hourly`, and their `totals` |
| `synced_items` | the library database's items by kind, its size, `last_sync_time`, `sync_type`, `last_full_check` and `recent_additions`, and while a library sync runs `is_syncing`, `sync_progress`, `items_processed`, `items_total`, `items_per_second`, `eta_seconds` and `sync_started_at` |
| `webhook_stats`, `notification_stats`, `filtering_stats`, `channel_routing` | the last 24 hours' totals: webhooks received and processed, notifications sent and failed, what was held back, and the posts each webhook sent |

<details>
<summary><b>Example</b></summary>

```json
{
  "total_items": 101034,
  "items_today": 68,
  "recent_notifications": [
    {
      "id": "bcb355668c1f14228e71dc8a11a0c64e",
      "name": "Chip Off the Old Butch",
      "type": "Episode",
      "event": "new",
      "status": "sent",
      "discord_webhook": "default",
      "error_message": null,
      "processing_time_ms": 502,
      "timestamp": "2026-12-03T00:02:24.297579+00:00",
      "metadata": {
        "series_name": "Stick",
        "season_number": 2,
        "episode_number": 3,
        "year": 2026
      }
    }
  ],
  "system_health": {
    "database": "connected",
    "database_size_mb": 443.57,
    "uptime_hours": 0.0,
    "cpu_usage": 0.0,
    "memory_usage": 46.1,
    "disk_usage": 7.8
  },
  "jellyfin_stats": {
    "id": 85,
    "timestamp": "2026-12-03 01:20:24",
    "server_name": "McNugen Entertainment",
    "server_version": "12.4.0",
    "server_id": "f77d64bf5b9e47a8ab795d37736e4fbe",
    "server_status": "online",
    "total_users": 22,
    "active_users": 2,
    "movie_count": 2899,
    "series_count": 1570,
    "season_count": 5943,
    "episode_count": 90615,
    "music_count": 0,
    "music_album_count": 0,
    "photo_count": 0,
    "book_count": 0,
    "total_items": 101027,
    "library_stats": {
      "Collections": {
        "type": "boxsets",
        "id": "9d7ad6afe9afa2dab1a2f6e00ad28fa6",
        "item_count": 0
      },
      "Movies": {
        "type": "movies",
        "id": "f137a2dd21bbc1b99aa5c0f6bf02a805",
        "item_count": 2062
      }
    },
    "plugin_stats": [
      {
        "name": "AniDB",
        "version": "13.0.0.0",
        "enabled": true
      }
    ],
    "last_check": "2026-12-03T01:20:24.483055+00:00"
  },
  "historical_stats": {
    "hourly": [
      {
        "hour": "2026-12-03T01:00:00+00:00",
        "webhooks_received": 2,
        "webhooks_processed": 2,
        "webhooks_failed": 0,
        "sent": 0,
        "failed": 0,
        "queued": 0,
        "new": 0,
        "upgraded": 0,
        "deleted": 0,
        "metadata_only": 2,
        "renames_filtered": 0,
        "deletes_filtered": 0,
        "mass_renames": 0,
        "library_items_filtered": 0,
        "movies": 2,
        "series": 0,
        "seasons": 0,
        "episodes": 0,
        "music": 0,
        "sent_default": 0,
        "sent_movies": 0,
        "sent_tv": 0,
        "sent_music": 0,
        "library_scans": 0
      }
    ],
    "totals": {
      "total_webhooks_received": 77,
      "total_webhooks_processed": 77,
      "total_webhooks_failed": 0,
      "total_sent": 73,
      "total_failed": 0,
      "total_queued": 0,
      "total_new": 62,
      "total_upgraded": 6,
      "total_deleted": 5,
      "total_metadata_only": 4,
      "total_renames_filtered": 0,
      "total_deletes_filtered": 0,
      "total_mass_renames": 0,
      "total_library_items_filtered": 0,
      "total_movies": 17,
      "total_tv_shows": 0,
      "total_series": 0,
      "total_seasons": 0,
      "total_episodes": 60,
      "total_music": 0,
      "total_sent_default": 73,
      "total_sent_movies": 0,
      "total_sent_tv": 0,
      "total_sent_music": 0,
      "total_library_scans": 0
    },
    "period_hours": 24
  },
  "synced_items": {
    "total": 101034,
    "by_type": {
      "Episode": 90622,
      "Season": 5943,
      "Movie": 2899,
      "Series": 1570
    },
    "database_size_mb": 443.57421875,
    "last_sync_time": "2026-12-03T01:20:20.461133+00:00",
    "sync_type": "changes",
    "last_full_check": "2026-12-02T08:00:24.654599+00:00",
    "recent_additions": 68,
    "is_syncing": false,
    "sync_progress": 0.0,
    "items_processed": 0,
    "items_total": 0,
    "items_per_second": 0.0,
    "eta_seconds": null,
    "sync_started_at": null
  },
  "webhook_stats": {
    "received": 77,
    "processed": 77,
    "failed": 0,
    "processing_rate": 100.0
  },
  "notification_stats": {
    "sent": 73,
    "failed": 0,
    "queued": 0,
    "success_rate": 100.0
  },
  "filtering_stats": {
    "renames_filtered": 0,
    "deletes_filtered": 0,
    "mass_renames_caught": 0,
    "library_items_filtered": 0,
    "metadata_only": 4
  },
  "channel_routing": {
    "default": 73,
    "movies": 0,
    "tv": 0,
    "music": 0
  }
}
```

</details>

### GET /api/notifications

Each notification has `id` (the Jellyfin item id), `name`, `type`, `event` (`new`, `upgraded` or `deleted`), `status` (`sent` or `failed`), `discord_webhook` (the webhook's name: `default`, `movies`, `tv` or `music`), `error_message`, `timestamp` (UTC with its offset), `processing_time_ms`, and `metadata` when there is any. `GET /api/notifications?limit=2&hours=24`, cut to its first notification, answers:

```json
{
  "notifications": [
    {
      "id": "bcb355668c1f14228e71dc8a11a0c64e",
      "name": "Chip Off the Old Butch",
      "type": "Episode",
      "event": "new",
      "status": "sent",
      "discord_webhook": "default",
      "error_message": null,
      "timestamp": "2026-12-03T00:02:24.297579+00:00",
      "processing_time_ms": 502,
      "metadata": {
        "series_name": "Stick",
        "season_number": 2,
        "episode_number": 3,
        "year": 2026
      }
    }
  ],
  "page": 1,
  "limit": 2,
  "total": 73,
  "total_pages": 37
}
```

## Web interface: configuration and connection tests

| Method and path | Body | Returns |
|---|---|---|
| `GET /api/config` | | the configuration, with every secret replaced by `***HIDDEN***` |
| `GET /api/config/environment` | | `{"overrides": {...}}`, each setting an environment variable sets, by its path in `config.json`, with the variable's name, never its value |
| `PUT /api/config` | `{"section", "key", "value"}` | `{"success", "message"}`; 400 when the value is rejected |
| `PUT /api/config/full` | a configuration object, whole or in part | `{"success", "message"}`; 422 with the rejected fields |
| `GET /api/jellyfin/item/{item_id}` | | the item's details as Jellyfin reports them, with its codecs, resolution and image URLs; 404 when Jellyfin does not have it |
| `GET /api/jellyfin/libraries` | | `{"libraries": [{"id", "name", "kind"}]}`, read from Jellyfin on each request; `kind` is Jellyfin's collection type (`movies`, `tvshows`, `music` and so on, `null` for a mixed library). 503 when Jellyfin is not connected, 502 when the libraries cannot be read |
| `POST /api/test/jellyfin` | `{"server_url", "api_key", "user_id"}` | `{"success", "message", "server_name", "version"}`; 400 when the connection fails |
| `POST /api/test/discord/{webhook_name}` | `{"url"}` | posts a test message and returns `{"success", "message"}`; 400 for an address that is not a Discord webhook URL or a failed post |
| `POST /api/test/metadata/{service}` | `{"api_key"}`, and for `tvdb` also `{"subscriber_pin"}` | checks the key with one request to the service, `omdb`, `tmdb`, `tvdb` or `mdblist`, and returns `{"success", "message"}`; 400 when no key is given or the service refuses it, 404 for any other service, 502 when the service cannot be reached |

In `GET /api/config`, the General webhook reads, at `discord.webhooks.default`:

```json
{
  "url": "***HIDDEN***",
  "name": "General",
  "enabled": true,
  "grouping": {
    "mode": "event",
    "delay_minutes": 1
  },
  "forum_tag_ids": []
}
```

A full save is merged over the stored file and validated as the application will run it before it is written. Sent back as `***HIDDEN***`, a secret keeps its stored value; the same placeholder stands for the saved API key in the Jellyfin test, but only for the saved server, for the saved webhook's URL in the Discord test, and for a service's saved key and PIN in its key test.

On an install whose Jellyfin connection, General webhook and three rating services' keys come from the environment, `GET /api/config/environment` answers:

```json
{
  "overrides": {
    "jellyfin.server_url": "JELLYFIN_SERVER_URL",
    "jellyfin.api_key": "JELLYFIN_API_KEY",
    "jellyfin.user_id": "JELLYFIN_USER_ID",
    "discord.webhooks.default.url": "DISCORD_WEBHOOK_URL",
    "metadata_services.omdb.api_key": "OMDB_API_KEY",
    "metadata_services.tmdb.api_key": "TMDB_API_KEY",
    "metadata_services.tvdb.api_key": "TVDB_API_KEY",
    "metadata_services.tvdb.subscriber_pin": "TVDB_SUBSCRIBER_PIN"
  }
}
```

`POST /api/test/metadata/omdb` with `{"api_key": "***HIDDEN***"}` tests the saved key:

```json
{
  "success": true,
  "message": "OMDb accepted the key"
}
```

and with a key OMDb does not know, it answers 400 with the service's own reason:

```json
{
  "detail": "OMDb refused the key: Invalid API key!"
}
```

The webhook service applies saved settings before it handles its next webhook, without a restart. The `server`, `web_interface` and `ssl` settings and the database location take effect at the next start.

`GET /api/jellyfin/libraries`, cut to its first two of 14 libraries:

```json
{
  "libraries": [
    {
      "id": "f137a2dd21bbc1b99aa5c0f6bf02a805",
      "name": "Movies",
      "kind": "movies"
    },
    {
      "id": "9403711afa65061e9967086eac702a66",
      "name": "Movies (Anime)",
      "kind": "movies"
    }
  ]
}
```

## Web interface: templates

| Method and path | Body | Returns |
|---|---|---|
| `GET /api/templates` | | the `.j2` files in the template directory: `name`, `filename`, `size`, `modified` (Unix time), and `is_default`, true for a template Jellynouncer ships, which Restore can put back |
| `GET /api/templates/{name}` | | `{"name", "content"}`; 404 for no such template |
| `PUT /api/templates/{name}` | `{"name", "content"}` | `{"success", "message"}`; 400 when the content is not valid Jinja2 |
| `POST /api/templates/{name}/restore` | | puts back the template shipped under that name; 404 when none was shipped |

A saved template is used from the next notification on. `GET /api/templates`, cut to its first two of 14 templates:

```json
[
  {
    "name": "deleted_item",
    "filename": "deleted_item.j2",
    "size": 6564,
    "modified": 1796192058.8701172,
    "is_default": true
  },
  {
    "name": "new_item",
    "filename": "new_item.j2",
    "size": 13643,
    "modified": 1796194266.2468462,
    "is_default": true
  }
]
```

## Web interface: logs

| Method and path | Body or parameters | Returns |
|---|---|---|
| `GET /api/logs/files` | | `{"files": [...]}`, the log files in the log directory: `name`, `size`, `modified` (Unix time), `size_readable` |
| `GET /api/logs/recent` | `limit` (1 to 1000, default 100), `level` | `{"logs", "count"}`, the latest entries of `jellynouncer-web.log` |
| `POST /api/logs` | `{"file", "lines", "level", "component", "search"}` | `{"logs", "count"}`; each entry has `timestamp`, `level`, `component`, `message` |
| `POST /api/logs/raw` | the same | `{"content", "type": "raw"}`, the matching lines as text |
| `POST /api/logs/client` | `{"logs": [...], "sessionId", "timestamp"}` | none: writes the browser's log entries to `jellynouncer-client.log` and returns `{"success", "processed", "sessionId"}` |

`file` is a log file's plain name, such as `jellynouncer.log` or `jellynouncer.log.2`, and defaults to `jellynouncer.log`; any other name, a path included, returns 404. `lines` is at most 1000 and defaults to 100: `/api/logs` reads the last `lines` × 3 lines and returns the last `lines` entries the filters keep, and `/api/logs/raw` returns the entries the filters keep among the last `lines` lines. The filters keep whole entries, each with the lines that continue it, such as a traceback, and ignore case: `level` is the entry's level, `component` part of its component, and `search` part of its component or message. A browser log entry has `timestamp`, `level`, `sessionId`, `url`, `message`, and optional `metadata` and `userAgent`; its line breaks are written escaped. `/api/logs/client` takes requests signed out, so an error on the sign-in page still arrives, and refuses with 422 a request of more than 100 entries or with an entry larger than 8,192 bytes serialized.

`GET /api/logs/files`:

```json
{
  "files": [
    {
      "name": "jellynouncer-web.log",
      "size": 4633,
      "modified": 1796260812.217772,
      "size_readable": "4.52 KB"
    },
    {
      "name": "jellynouncer.log",
      "size": 2572371,
      "modified": 1796260861.4335136,
      "size_readable": "2.45 MB"
    }
  ]
}
```

`POST /api/logs` with `{"lines": 2}`, from a log at the Debug level:

```json
{
  "logs": [
    {
      "timestamp": "2026-12-02 20:21:01 EST",
      "level": "DEBUG",
      "component": "jellynouncer.jellyfin",
      "message": "Returning cached server info"
    },
    {
      "timestamp": "2026-12-02 20:21:01 EST",
      "level": "DEBUG",
      "component": "jellynouncer.web_database",
      "message": "Retrieved Jellyfin stats from database: 101027 items, 5943 seasons"
    }
  ],
  "count": 2
}
```

## Web interface: HTTPS certificates

| Method and path | Body | Returns |
|---|---|---|
| `POST /api/ssl/upload` | multipart form: `file`, and `type` of `cert` or `key` | `{"status", "path"}`, and for a certificate `key_path`, the stored key it was issued for or null; 400 for anything but a PEM certificate or an unencrypted PEM key |
| `POST /api/ssl/generate-csr` | `{"commonName", "country", "state", "locality", "organization", "organizationalUnit", "email", "sanList"}` | `{"status", "csr", "private_key_path"}` |
| `POST /api/ssl/generate-self-signed` | `{"commonName", "days"}`, defaults `localhost` and 365 | `{"status", "cert_path", "key_path", "valid_days"}`, and turns HTTPS on |

Certificates and keys are kept in the `ssl` folder of the data directory, and keys are written readable by their owner only. The web interface serves HTTPS on port 9000 from its next restart.

## Web interface: backups

| Method and path | Body or parameters | Returns |
|---|---|---|
| `GET /api/backup/status` | | `{"enabled", "config", "statistics", "estimated_size", "estimated_size_mb", "next_backup"}` |
| `GET /api/backup/list` | | `{"backups": [...]}`, newest first: `filename`, `size`, `created_at`, `type` (`manual`, `auto`, `pre-upgrade`, `pre-restore` or `test`), `compressed`, `description` |
| `POST /api/backup/create` | form field `description` | `{"success", "backup", "message"}` |
| `POST /api/backup/restore/{backup_name}` | query parameter `components`, repeated: any of `config`, `database`, `templates`, `ssl`, `logs`; default config, database and templates | backs up the current state first, then returns `{"success", "pre_restore_backup", "restored_components", "message"}`; 400 for a name that is not a backup's, 404 for a missing one, 500 naming what failed and the pre-restore backup |
| `DELETE /api/backup/{backup_name}` | | `{"success", "message"}`; 404 for a missing backup |
| `PUT /api/backup/config` | any of `enabled`, `schedule` (`hourly`, `daily`, `weekly`, `disabled`), `backup_time` (`HH:MM`), `retention_days`, `max_backups`, `compress`, `backup_config`, `backup_database`, `backup_templates`, `backup_ssl`, `backup_logs`, `backup_dir` | saves and applies the settings and returns `{"success", "message", "config"}`; 422 when they are rejected |
| `POST /api/backup/test` | | writes a configuration-only backup, deletes it, and returns `{"success", "message"}` |

These routes return 503 until the backup system has started. `GET /api/backup/list`, with a nightly backup and the one made before the first start of a new version:

```json
{
  "backups": [
    {
      "filename": "jellynouncer_backup_auto_20261202_020000.tar.gz",
      "size": 350783556,
      "created_at": "2026-12-02T02:00:13.193144-05:00",
      "type": "auto",
      "compressed": true,
      "description": ""
    },
    {
      "filename": "jellynouncer_backup_pre-upgrade_20261201_211535.tar.gz",
      "size": 350575732,
      "created_at": "2026-12-01T21:15:47.933373-05:00",
      "type": "pre-upgrade",
      "compressed": true,
      "description": "Before the first start of 2.1.0, upgrading from 2.0.0"
    }
  ]
}
```

## Web interface: health

`GET /api/health`, without authentication, returns `{"status": "healthy", "timestamp", "service", "webhook_service"}`:

```json
{
  "status": "healthy",
  "timestamp": "2026-12-03T01:21:01.209453+00:00",
  "service": "Jellynouncer Web Interface",
  "webhook_service": "online"
}
```

`webhook_service` is what the webhook service's own health check on this host says:

| Value | Meaning |
|---|---|
| `online` | it returned 200 |
| `unhealthy` | it returned a health report of a failing part, such as Jellyfin being unreachable |
| `starting` | it is still initializing |
| `offline` | nothing responded |
| `unknown` | the web interface has not loaded the configuration that names the port yet |

## Rate limits and bans

These apply to the web interface; the webhook service has neither.

- Each client may make 300 requests a minute. Past that, requests are refused with 429 and `Retry-After`, `X-RateLimit-Limit`, `X-RateLimit-Remaining` and `X-RateLimit-Reset`. `/api/health`, `/api/auth/status`, `/api/overview` and `/api/config` are not counted.
- Signing in (`POST /api/auth/login`) is limited to 10 a minute for each client, adding an account (`POST /api/auth/register`) to 5 and refreshing a token (`POST /api/auth/refresh`) to 30, each counted apart from the client's other requests.
- Five 401 responses from `/api/auth/*` within ten minutes ban the client for 30 minutes. A banned client's requests are refused with 403 and `{"detail": "IP address is temporarily banned", "retry_after"}` and a `Retry-After` header.

Both services refuse a request whose body is larger than 1 MiB (1,048,576 bytes) with 413 and `{"detail": "The request body is larger than 1048576 bytes"}`, before reading any of it, whether the length is declared or the body is streamed.

Until sign-in is on, the web interface refuses a client whose address is public on the internet with 403: an `/api/` route answers `{"detail": "Sign-in is off, so this Jellynouncer answers only on its own network. ..."}` and any other path a page saying the same. Loopback, private, Docker, shared (`100.64.0.0/10`) and link-local addresses are answered, and so is `/api/health` from anyone.
