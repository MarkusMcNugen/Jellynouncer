// Configuration field descriptions for tooltips
export const configDescriptions = {
  jellyfin: {
    server_url: "Full URL of your Jellyfin server including protocol and port (e.g., http://jellyfin:8096). This is where webhooks will be received from.",
    api_key: "API key from Jellyfin Dashboard → API Keys. Required for fetching library data and media metadata.",
    user_id: "Your Jellyfin user ID for API access. Found in Dashboard → Users → Select User → ID in URL.",
    client_name: "Identifier for this application in Jellyfin logs. Helps track API usage.",
    client_version: "Version string sent to Jellyfin. Used for compatibility tracking.",
    device_name: "Device name shown in Jellyfin active sessions.",
    device_id: "Unique identifier for this webhook service instance."
  },
  
  discord: {
    webhooks: {
      default: {
        url: "Discord webhook URL for general notifications. This is the fallback for all content types.",
        enabled: "Enable or disable this webhook without removing the URL.",
        grouping: {
          mode: "How to group multiple notifications: none (individual), time (batch by delay), or smart (group similar content).",
          delay_minutes: "Wait time before sending grouped notifications. Useful for library scans.",
          max_items: "Maximum items per grouped message. Discord limits embed count."
        }
      },
      movies: {
        url: "Dedicated webhook for movie notifications. Leave empty to use default.",
        enabled: "Route movie notifications to this dedicated channel.",
      },
      tv: {
        url: "Dedicated webhook for TV show and episode notifications.",
        enabled: "Route TV content to this dedicated channel.",
      },
      music: {
        url: "Dedicated webhook for music and audio content.",
        enabled: "Route music notifications to this dedicated channel.",
      }
    }
  },
  
  notifications: {
    watch_changes: {
      resolution: "Notify when video resolution improves (720p → 1080p → 4K).",
      video_codec: "Notify when video codec improves (H.264 → H.265/HEVC).",
      audio_codec: "Notify when audio codec changes (AAC → DTS → TrueHD).",
      audio_channels: "Notify when audio channels increase (Stereo → 5.1 → 7.1).",
      hdr_status: "Notify when HDR is added (SDR → HDR10 → Dolby Vision).",
      file_size: "Notify when file size changes significantly (>10% difference).",
      subtitles: "Notify when subtitle tracks are added (off by default: subtitle downloads would announce items as upgraded)."
    },
    colors: {
      new_item: "Discord embed color for new content (decimal format).",
      resolution_upgrade: "Color for resolution improvements.",
      codec_upgrade: "Color for codec improvements.",
      audio_upgrade: "Color for audio improvements.",
      hdr_upgrade: "Color for HDR upgrades."
    },
    filter_renames: "Detect and ignore mass renames to prevent notification spam.",
    filter_deletes: "Hide deletion notifications. Useful during library maintenance."
  },
  
  metadata_services: {
    enabled: "Enable external metadata fetching for richer notifications.",
    omdb: {
      enabled: "Fetch IMDb ratings and additional movie data.",
      api_key: "OMDb API key from omdbapi.com (1000 free requests/day)."
    },
    tmdb: {
      enabled: "Fetch movie and TV show metadata, posters, and overviews.",
      api_key: "TMDb API key from themoviedb.org (free with account)."
    },
    tvdb: {
      enabled: "Fetch detailed TV series and episode information.",
      api_key: "TVDb API key from thetvdb.com (requires subscription).",
      subscriber_pin: "TVDb subscriber PIN for premium features."
    },
    cache_duration_hours: "How long to cache metadata before refreshing.",
    tvdb_cache_ttl_hours: "Specific cache duration for TVDb data.",
    request_timeout_seconds: "Maximum wait time for external API responses.",
    retry_attempts: "Number of retries for failed metadata requests.",
    rate_limit_wait_seconds: "The longest rate limit a lookup waits out, in seconds (0 to 3600). When a service asks for a longer wait, the notification goes out without that service's data."
  },
  
  server: {
    port: "Port for webhook service. Jellyfin sends webhooks here.",
    log_level: "Logging verbosity: DEBUG (everything), INFO (normal), WARNING (issues), ERROR (problems only).",
    run_mode: "Which services to run: all (both), webhook (notifications only), web (interface only).",
    force_color_output: "Force colored console output even in non-TTY environments like Docker logs.",
    disable_color_output: "Disable all colored output for compatibility with log parsers."
  },
  
  web_interface: {
    port: "Port for web interface. Access UI at this port.",
    auth_enabled: "Require login to access web interface. Recommended for internet exposure.",
    require_webhook_auth: "Require a webhook API key on every webhook from Jellyfin, sent as the header Authorization: ApiKey <key>."
  },

  database: {
    path: "SQLite database location. Stores media history and change detection.",
    vacuum_interval_hours: "How often to optimize database storage.",
    wal_mode: "Write-Ahead Logging for better concurrent access. Keep enabled."
  },

  ssl: {
    enabled: "Enable HTTPS for web interface. Required for internet exposure.",
    cert_path: "Path to SSL certificate file (PEM format).",
    key_path: "Path to SSL private key file (PEM format).",
    pfx_password: "Password for PFX certificate file.",
    hsts_enabled: "Tell browsers to reach the web interface only over HTTPS, for the max-age below. Leave off with a self-signed certificate: a browser that has seen HSTS refuses to let you past that certificate's warning.",
    hsts_max_age: "How long, in seconds, a browser keeps to HTTPS after seeing HSTS. 31536000 is a year; 0 tells browsers to forget it.",
    port: "HTTPS port for secure web interface."
  },
  
  templates: {
    directory: "Folder where Jinja2 template files are stored.",
    new_item_template: "Template for single new item notifications. Used when adding individual media.",
    upgraded_item_template: "Template for quality upgrade notifications. Used when media is replaced with better quality.",
    deleted_item_template: "Template for deletion notifications. Used when media is removed from library.",
    new_items_by_event_template: "Template for batch new items by event. Groups multiple additions from same scan.",
    upgraded_items_by_event_template: "Template for batch upgrades by event. Groups multiple upgrades from same scan.",
    new_items_by_type_template: "Template for new items grouped by type. Organizes additions by Movies/TV/Music.",
    upgraded_items_by_type_template: "Template for upgrades grouped by type. Organizes upgrades by Movies/TV/Music.",
    new_items_grouped_template: "Template for smart grouped new items. Intelligently batches similar content.",
    upgraded_items_grouped_template: "Template for smart grouped upgrades. Intelligently batches similar upgrades."
  }
};