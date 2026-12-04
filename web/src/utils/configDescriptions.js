// The help text each setting on the Configuration page shows beside its name
export const configDescriptions = {
  jellyfin: {
    server_url: "The address of your Jellyfin server, with its port, for example http://jellyfin:8096. Jellynouncer reads item details and pictures from it.",
    public_url: "The address people open Jellyfin at, for example https://jellyfin.example.com. Discord posts link to Jellyfin at this address, and the item windows here load pictures from it. Leave it empty to use the server address. Set it when the server address works only for Jellynouncer, such as http://jellyfin:8096: Discord refuses a link at a name without a dot, so posts go out without it. Pictures Discord cannot fetch from either address are uploaded with the post.",
    api_key: "An API key from Jellyfin: Dashboard, then API Keys. Jellynouncer uses it to read your library.",
    user_id: "The ID of a Jellyfin user whose libraries Jellynouncer reads. In Jellyfin, open Dashboard, then Users, then the user: the ID is the last part of the page address.",
    live_events: "Jellyfin's Webhook plugin never sends books, audiobooks or music videos. With this on, Jellynouncer signs in as the user above through Quick Connect, using the API key, and announces them within seconds of their arrival. Quick Connect must be on in Jellyfin (Dashboard, General), and Jellyfin lists the sign-in under Dashboard, Devices as Jellynouncer. Off, or while Quick Connect is off, the library sync still finds them every few minutes.",
  },

  discord: {
    forum_tag_ids: "When the webhook belongs to a Discord forum channel, each announcement becomes a post named after its title, and gets these tags. Jellynouncer finds out on its own that a webhook belongs to a forum. Leave empty for no tags.",
    library_routes: "Where this library's items are announced. By each item's kind sends each one to the webhook for its kind: movies, TV or music, and anything else to the general webhook. If the chosen webhook is turned off, the items go by their kind. Do not announce posts nothing for this library; its items are counted under Not announced on the Overview.",
    webhooks: {
      default: {
        url: "The Discord webhook address for this channel. In Discord, open the channel's settings, then Integrations, then Webhooks, and copy the webhook address.",
        enabled: "Send announcements to the general webhook: every kind that has no webhook of its own turned on. When it is off, only those kinds are announced.",
        grouping: {
          mode: "Send each item as its own message, or collect the items that arrive within the wait and send them together: grouped by event (new or upgraded), by kind (movies, TV, music), or all in one message.",
          delay_minutes: "How long to collect items before sending them together. A library scan that adds many items then sends a few messages instead of many.",
          max_items: "The most items one grouped message lists. A group that reaches it is sent at once, and later items start a new group.",
        },
      },
      movies: {
        url: "The Discord webhook address for movie announcements. When empty or off, movies go to the general webhook.",
        enabled: "Send movie announcements to this webhook. When it is off, they go to the general webhook.",
      },
      tv: {
        url: "The Discord webhook address for TV announcements: series, seasons and episodes.",
        enabled: "Send TV announcements to this webhook. When it is off, they go to the general webhook.",
      },
      music: {
        url: "The Discord webhook address for music announcements: songs, albums and artists.",
        enabled: "Send music announcements to this webhook. When it is off, they go to the general webhook.",
      },
    },
  },

  notifications: {
    watch_changes: {
      resolution: "Announce an upgrade when the picture gets sharper, such as 1080p to 4K.",
      video_codec: "Announce an upgrade when the video codec changes, such as H.264 to HEVC.",
      audio_codec: "Announce an upgrade when the audio codec changes, such as AAC to TrueHD.",
      audio_channels: "Announce an upgrade when there are more audio channels, such as stereo to 5.1.",
      hdr_status: "Announce an upgrade when HDR is added, such as SDR to HDR10 or Dolby Vision.",
      file_size: "Announce an upgrade when the file size changes by more than 10 percent.",
      subtitles: "Announce an upgrade when subtitle tracks are added. Off by default, because every downloaded subtitle would otherwise announce its item again.",
    },
    colors: {
      new_item: "The color of the stripe beside a message about a new item.",
      resolution_upgrade: "The color for an upgrade in resolution.",
      codec_upgrade: "The color for an upgrade in video codec.",
      audio_upgrade: "The color for an upgrade in audio.",
      hdr_upgrade: "The color for an upgrade to HDR.",
      provider_update: "The color for a change of a title's external IDs, such as its IMDb or TMDb ID.",
      deleted_item: "The color of the stripe beside a message about a deleted item.",
    },
    filter_renames: "Do not announce a file that was only renamed or moved: the same file showing up again under a new name.",
    filter_deletes: "Wait 30 seconds after a deletion, and after an addition that may replace a stored item, so a replaced file is announced once: as an upgrade when the new copy is better, and not at all when it is not.",
    deletion_wait_minutes: "How long a deleted item must stay gone before its deletion is announced. An item that comes back in that time, such as a folder moved out of the library and back, is never announced. 0 announces right after the 30-second wait.",
    resolution_names: "How posts, upgrade messages and templates (item.resolution) name the resolutions above 1080p: as Jellyfin's own interface does (4K, 8K), or by height (2160p, 4320p). Up to 1080p both name a resolution the same way.",
    deletion_file: "What a deletion post shows of the removed file: its file name, which tells which copy went without showing your folders; its full path on the server; or nothing. Templates get it as deleted_file.",
  },

  metadata_services: {
    enabled: "Look up ratings and details from the services below and add them to announcements.",
    omdb: {
      enabled: "Add IMDb, Rotten Tomatoes and Metacritic ratings from OMDb.",
      api_key: "Your OMDb API key, from omdbapi.com. A free key allows 1,000 lookups a day.",
    },
    tmdb: {
      enabled: "Add details and pictures from TMDb (The Movie Database).",
      api_key: "Your TMDb API key, from your account settings on themoviedb.org. Free with an account.",
    },
    tvdb: {
      enabled: "Add TV series and episode details from TheTVDB.",
      api_key: "Your TheTVDB API key, from thetvdb.com.",
      subscriber_pin: "The PIN from your TheTVDB account, when your key needs one.",
    },
    mdblist: {
      enabled: "Add current Rotten Tomatoes and Metacritic scores from MDBList, which OMDb no longer sends. Without it, Rotten Tomatoes is the critic rating Jellyfin holds.",
      api_key: "Your MDBList API key, from Preferences, API on mdblist.com. Free with an account, 1,000 lookups a day.",
    },
    rate_limit_wait_seconds: "The longest a lookup waits when a service says it is busy, in seconds (0 to 3600). When the service asks for a longer wait, the announcement goes out without that service's details.",
    wikidata_links: "Look up each film's and series' Rotten Tomatoes and Metacritic pages on Wikidata by its IMDb id, so those ratings link straight to the title. Free, with no key. Off, they link to each site's search for the title.",
  },

  server: {
    port: "The port the webhook service listens on. Jellyfin sends its webhooks here.",
    log_level: "How much the log records: Debug records everything, for finding problems; Info is normal; Warning, Error and Critical record only problems.",
    run_mode: "Which parts run in this container: both, only the webhook service, or only this web interface.",
    data_dir: "The folder for the database and other data Jellynouncer keeps.",
    log_dir: "The folder for log files.",
    force_color_output: "Color the console log even when nothing shows colors, such as Docker's log view.",
    disable_color_output: "Never color the console log, for tools that read it.",
  },

  web_interface: {
    port: "The port of this web interface.",
    auth_enabled: "Ask for a user name and password before showing this web interface. Turn this on when anyone you do not trust can reach it.",
    require_webhook_auth: "Accept a webhook only when it carries one of the webhook keys below, which Jellyfin sends in the header Authorization: ApiKey followed by the key.",
  },

  database: {
    path: "The database file that keeps the details of every item, so a later copy can be compared with it.",
    vacuum_interval_hours: "How often the database file is compacted to give back space left by removed items.",
    deleted_item_retention_days: "How long an item Jellyfin no longer has is kept, so one renamed or moved back into the library is recognized instead of announced as new. Kept items are not counted as synced.",
    wal_mode: "Lets this web interface read the database while the webhook service writes to it. Leave it on.",
    sync_interval_minutes: "How often Jellynouncer reads the items Jellyfin saved since it last looked. It also looks right after it starts, so a restart catches up in seconds.",
    full_sync_hour: "The hour of the day, in the container's time zone, from which Jellynouncer reads every item once a day. That check also finds the items Jellyfin no longer has.",
  },

  ssl: {
    enabled: "Serve this web interface over HTTPS, so the connection to it is encrypted. Needs a certificate and its private key.",
    cert_path: "The certificate file, in PEM format (.crt, .pem or .cer).",
    key_path: "The certificate's private key, in PEM format (.key or .pem).",
    hsts_enabled: "Tell browsers to reach this web interface only over HTTPS, for the time below. Leave it off with a self-signed certificate: a browser that has seen HSTS will not let you past that certificate's warning.",
    hsts_max_age: "How long, in seconds, a browser keeps to HTTPS after seeing HSTS. 31536000 is a year; 0 tells browsers to forget it.",
    port: "The port for HTTPS.",
  },

  templates: {
    directory: "The folder that holds the template files.",
    new_item_template: "The template for a message about one new item.",
    upgraded_item_template: "The template for a message about one upgraded item.",
    deleted_item_template: "The template for a message about a deleted item.",
    new_items_by_event_template: "The template for new items grouped by event.",
    upgraded_items_by_event_template: "The template for upgraded items grouped by event.",
    new_items_by_type_template: "The template for new items grouped by kind.",
    upgraded_items_by_type_template: "The template for upgraded items grouped by kind.",
    new_items_grouped_template: "The template for new items sent all in one message.",
    upgraded_items_grouped_template: "The template for upgraded items sent all in one message.",
  },
};
