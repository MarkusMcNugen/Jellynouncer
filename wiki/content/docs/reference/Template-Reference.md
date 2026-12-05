---
title: Template Reference
weight: 3
---

Every variable, filter and function a notification template gets, Discord's limits on what a post can hold, and worked examples. [How To Change What A Post Shows](How-To-Change-What-A-Post-Shows.md) shows how to edit a template, and [Templates And The Sandbox](Templates-And-The-Sandbox.md) explains how a template becomes a post.

## Discord's limits

Before creating templates, understand Discord's embed limitations to avoid errors:

| Component | Limit | Notes |
|-----------|-------|-------|
| **Total Embeds** | 10 per message | Each webhook can contain up to 10 embeds |
| **Total Characters** | 6000 per message | Combined character count of all embeds |
| **Embed Title** | 256 characters | Title field of an embed |
| **Embed Description** | 4096 characters | Main text body of the embed |
| **Field Count** | 25 per embed | Maximum number of field objects |
| **Field Name** | 256 characters | Field title text |
| **Field Value** | 1024 characters | Field content text |
| **Footer Text** | 2048 characters | Footer content |
| **Author Name** | 256 characters | Author field text |
| **URL Length** | 2048 characters | Any URL in the embed |
| **File Size** | 8 MB | For attached files/images |

A grouped template shows every item it is given. When a group does not fit these limits in one post, Jellynouncer
sends it in as many posts as it needs, each as full as fits, and numbers them with `post_number` and `post_count`.

## Item properties

Every template gets these item properties: new, upgraded, deleted and grouped. For a new or upgraded item they come from Jellyfin when the item is announced; for a deleted item, from the copy the library sync stored. Every field Jellyfin has for the item is also in [`item.jellyfin`](#every-jellyfin-field-itemjellyfin).

<details>
<summary>Click to expand complete Jellyfin item properties table</summary>

| Property | Type | Description | Example |
|----------|------|-------------|---------|
| `item.air_days` | list | The days a series airs | ["Sunday"] |
| `item.air_time` | string | Original air time for TV episodes | "2024-03-15" |
| `item.album` | string | Album name (music) | "Dark Side of the Moon" |
| `item.album_artist` | string | Primary album artist | "Pink Floyd" |
| `item.album_artists` | list | Every album artist (music) | ["Pink Floyd"] |
| `item.artists` | list | List of artist names | ["Artist1", "Artist2"] |
| `item.authors` | list | A book's or audiobook's writers, the people Jellyfin lists as Author | ["Frank Herbert"] |
| `item.aspect_ratio` | string | Display aspect ratio | "16:9", "2.35:1" |
| `item.audio_bitrate` | integer | Audio bitrate in bps | 320000 |
| `item.audio_channels` | integer | Number of audio channels | 2, 6, 8 |
| `item.audio_codec` | string | Audio codec | "aac", "dts", "flac" |
| `item.audio_default` | boolean | Default audio track | true/false |
| `item.audio_language` | string | Audio language code | "eng", "spa", "fra" |
| `item.audio_samplerate` | integer | Sample rate in Hz | 48000, 96000 |
| `item.audio_title` | string | Audio stream title | "English 5.1" |
| `item.audio_type` | string | Stream type identifier | "Audio" |
| `item.backdrop_image_tag` | string | Jellyfin's tag for the item's backdrop image, which that image's address names | "b4c5d6e7f8a9" |
| `item.banner_image_tag` | string | Jellyfin's tag for the item's banner image | "c5d6e7f8a9b0" |
| `item.child_count` | integer | A series' seasons, a season's episodes, an album's tracks | 5 |
| `item.community_rating` | float | Jellyfin's audience rating, 0 to 10 | 7.9 |
| `item.container` | string | File container | "mkv", "mp4" |
| `item.critic_rating` | float | Jellyfin's critic rating, 0 to 100 | 88 |
| `item.custom_rating` | string | The rating set in Jellyfin in place of the official one | "Family" |
| `item.date_created` | string | When added to Jellyfin | "2024-03-15T10:30:00Z" |
| `item.date_last_media_added` | string | When media was last added beneath a series or season | "2024-03-16T15:45:00Z" |
| `item.date_modified` | string | Last modification date | "2024-03-16T15:45:00Z" |
| `item.end_date` | string | When a series ended | "2013-09-29T00:00:00Z" |
| `item.episode_number` | integer | Episode number | 5 |
| `item.episode_number_padded` | string | Padded episode number | "05" |
| `item.episode_number_padded_3` | string | 3-digit padded episode | "005" |
| `item.external_urls` | list | Links to the item elsewhere, each with `Name` and `Url` | [{"Name": "IMDb", "Url": "https://www.imdb.com/title/tt0133093"}] |
| `item.file_path` | string | Full file path | "/media/movies/movie.mkv" |
| `item.file_size` | integer | File size in bytes | 5368709120 |
| `item.genres` | list | List of genres | ["Action", "Sci-Fi"] |
| `item.has_subtitles` | boolean | Whether the item has subtitles | true/false |
| `item.height` | integer | Image height (photos) | 1080 |
| `item.imdb_id` | string | IMDb identifier | "tt0133093" |
| `item.is_hd` | boolean | Whether the video is HD or more | true/false |
| `item.item_id` | string | Jellyfin item ID | "abc123def456" |
| `item.item_type` | string | Media type | "Movie", "Episode", "Audio" |
| `item.jellyfin` | dictionary | Every field Jellyfin has for the item, under Jellyfin's names; see [below](#every-jellyfin-field-itemjellyfin) | {"OriginalTitle": "The Matrix", ...} |
| `item.library_id` | string | The ID of the Jellyfin library the item's file is in | "lib456def789" |
| `item.library_name` | string | Jellyfin library name | "Movies", "TV Shows" |
| `item.local_trailer_count` | integer | Trailers kept beside the item | 1 |
| `item.logo_image_tag` | string | Jellyfin's tag for the item's logo image | "d6e7f8a9b0c1" |
| `item.name` | string | Media title | "The Matrix" |
| `item.notification_type` | string | Notification event type | "ItemAdded" |
| `item.official_rating` | string | Content rating | "PG-13", "TV-MA" |
| `item.original_language` | string | Original language | "en" |
| `item.original_title` | string | Title in the original language | "Le Fabuleux Destin d'Amélie Poulain" |
| `item.overview` | string | Description/synopsis | "A computer hacker..." |
| `item.parent_backdrop_image_tag` | string | An episode's or season's: the tag of its parent item's backdrop image | "e7f8a9b0c1d2" |
| `item.parent_logo_image_tag` | string | An episode's or season's: the tag of its parent item's logo image | "f8a9b0c1d2e3" |
| `item.people` | list | Cast and crew, each with `Name`, `Role` and `Type` (Actor, Director, Writer...) | [{"Name": "Keanu Reeves", "Role": "Neo", "Type": "Actor"}] |
| `item.premiere_date` | string | Original release date | "1999-03-31" |
| `item.primary_image_tag` | string | Jellyfin's tag for the item's main image, its poster or cover | "a9b0c1d2e3f4" |
| `item.production_locations` | list | Countries of production | ["United States of America"] |
| `item.provider_ids` | dictionary | Every provider id Jellyfin holds for the item | {"Imdb": "tt0133093", "Tmdb": "603"} |
| `item.recursive_item_count` | integer | Everything beneath the item, such as a series' episodes | 62 |
| `item.remote_trailers` | list | Online trailers, each with `Url` and `Name` | [{"Url": "https://...", "Name": "Trailer"}] |
| `item.resolution` | string | The resolution as Jellyfin names it, from the width and height, so a widescreen 1920x800 film is 1080p; above 1080p it is 4K and 8K, or 2160p and 4320p with `notifications.resolution_names` set to `height` | "720p", "1080p", "4K" |
| `item.runtime_formatted` | string | Human-readable runtime | "2h 16m" |
| `item.runtime_ticks` | integer | Duration in ticks; a book's is a placeholder of one second | 81600000000 |
| `item.season_id` | string | Season Jellyfin ID | "xyz789ghi123" |
| `item.season_name` | string | An episode's season | "Season 1" |
| `item.season_number` | integer | Season number | 1 |
| `item.season_number_padded` | string | Padded season number | "01" |
| `item.season_number_padded_3` | string | 3-digit padded season | "001" |
| `item.series_id` | string | Series Jellyfin ID | "def456abc789" |
| `item.series_name` | string | TV series name | "Breaking Bad" |
| `item.series_premiere_date` | string | Series premiere date | "2008-01-20" |
| `item.series_primary_image_tag` | string | An episode's: the tag of its series' poster | "b0c1d2e3f4a5" |
| `item.series_studio` | string | An episode's network | "AMC" |
| `item.server_id` | string | Jellyfin server ID | "server123" |
| `item.server_name` | string | Server name | "My Jellyfin" |
| `item.server_url` | string | Server URL | "https://jellyfin.example.com" |
| `item.server_version` | string | Jellyfin version | "10.8.13" |
| `item.sort_name` | string | The name Jellyfin sorts by | "matrix" |
| `item.special_feature_count` | integer | Special features beside the item | 3 |
| `item.status` | string | A series' status | "Continuing", "Ended" |
| `item.studios` | list | Production companies, or a book's or audiobook's publisher | ["Warner Bros", "Village Roadshow"] |
| `item.subtitle_codec` | string | Subtitle format | "srt", "ass", "pgs" |
| `item.subtitle_count` | integer | Number of subtitle tracks | 3 |
| `item.subtitle_default` | boolean | Default subtitle track | true/false |
| `item.subtitle_external` | boolean | External subtitle file | true/false |
| `item.subtitle_forced` | boolean | Forced subtitles | true/false |
| `item.subtitle_formats` | list | The formats of the subtitle tracks | ["srt", "pgs"] |
| `item.subtitle_language` | string | Subtitle language | "eng", "spa" |
| `item.subtitle_languages` | list | The languages of the subtitle tracks | ["eng", "spa"] |
| `item.subtitle_title` | string | Subtitle stream title | "English (SDH)" |
| `item.subtitle_type` | string | Subtitle type | "Subtitle" |
| `item.tagline` | string | The first of the item's taglines | "Welcome to the Real World" |
| `item.taglines` | list | Every tagline | ["Welcome to the Real World"] |
| `item.tags` | list | User tags | ["favorite", "classic"] |
| `item.thumb_image_tag` | string | Jellyfin's tag for the item's thumbnail image | "c1d2e3f4a5b6" |
| `item.timestamp` | string | Local timestamp | "2024-03-15T10:30:00-05:00" |
| `item.timestamp_created` | string | Object creation time | "2024-03-15T10:30:00Z" |
| `item.tmdb_id` | string | TMDb identifier | "603" |
| `item.tvdb_id` | string | TheTVDB identifier | "81189" |
| `item.tvdb_slug` | string | TheTVDB URL slug | "breaking-bad" |
| `item.utc_timestamp` | string | UTC timestamp | "2024-03-15T15:30:00Z" |
| `item.video_bitdepth` | integer | Color bit depth | 8, 10, 12 |
| `item.video_bitrate` | integer | Video bitrate in bps | 15000000 |
| `item.video_codec` | string | Video codec | "h264", "hevc", "av1" |
| `item.video_colorprimaries` | string | Color primaries | "bt709", "bt2020" |
| `item.video_colorspace` | string | Color space | "bt709", "bt2020nc" |
| `item.video_colortransfer` | string | Color transfer | "bt709", "smpte2084" |
| `item.video_framerate` | float | Frames per second | 23.976, 60 |
| `item.video_height` | integer | Picture height in pixels; `item.resolution` names the resolution | 1080, 800 |
| `item.video_interlaced` | boolean | Interlaced video | true/false |
| `item.video_language` | string | Video language | "eng" |
| `item.video_level` | string | Codec level | "4.1", "5.1" |
| `item.video_pixelformat` | string | Pixel format | "yuv420p", "yuv420p10le" |
| `item.video_profile` | string | Codec profile | "High", "Main10" |
| `item.video_range` | string | Dynamic range | "SDR", "HDR10", "Dolby Vision" |
| `item.video_refframes` | integer | Reference frames | 4 |
| `item.video_title` | string | Video stream title | "1080p HEVC" |
| `item.video_type` | string | Stream type | "Video" |
| `item.video_width` | integer | Resolution width | 1920, 3840 |
| `item.width` | integer | Image width (photos) | 1920 |
| `item.year` | integer | Release year | 1999 |
</details>

### Every Jellyfin field: `item.jellyfin`

`item.jellyfin` is the whole item as Jellyfin returns it: every field it has, under Jellyfin's own names. Which fields an item has depends on its kind and on what Jellyfin knows about it, so check a field before you show it:

```jinja2
{% if item.jellyfin.OriginalTitle and item.jellyfin.OriginalTitle != item.name %}
{
  "name": "Original title",
  "value": "{{ item.jellyfin.OriginalTitle }}",
  "inline": true
},
{% endif %}
{
  "name": "Directed by",
  "value": "{{ item.jellyfin.People | default([]) | selectattr('Type', 'equalto', 'Director') | map(attribute='Name') | join(', ') | default('Unknown', true) }}",
  "inline": true
}
```

The `BaseItemDto` schema in [Jellyfin's API reference](https://api.jellyfin.org/) lists every field. The lowercase properties in the table above (`item.original_title`, `item.people`, `item.community_rating` and the rest) hold the ones posts commonly use, so most templates never need `item.jellyfin`.

A deleted item's post is made from the copy the library sync stored. An item stored by an earlier version gets its whole copy during the full pass that runs right after the update; a deletion post for it before that pass reaches it has the other properties, and `item.jellyfin` is empty.

## Template variables
These variables are available in all templates

<details>
<summary>Click to expand complete global template variables reference tables</summary>

| Variable | Type | Description | Example |
|----------|------|-------------|---------|
| `color` | integer | Notification color | 65280 (green) |
| `timestamp` | string | ISO 8601 timestamp | "2024-03-15T15:30:00Z" |
| `timestamp_unix` | integer | The same moment in whole seconds of Unix time, the form Discord's `<t:...>` timestamps take | 1710516600 |
| `jellyfin_url` | string | Address people open Jellyfin at: `jellyfin.public_url`, else `jellyfin.server_url` | "https://jellyfin.example.com" |
| `server_url` | string | Same as jellyfin_url | "https://jellyfin.example.com" |
| `server_icon_url` | string | The server's own icon for footers: the touch icon its web client names, at jellyfin_url; Jellyfin's icon when Discord cannot reach that address or the server names none | "https://jellyfin.example.com/web/favicons/touchicon144.png" |
| `jellyfin_icon_url` | string | Jellyfin's own icon | "https://raw.githubusercontent.com/jellyfin/..." |
| `nbsp` | string | A no-break space, to keep a mark with its value in a narrow column: `"📐" ~ nbsp ~ item.resolution` | |
| `credits()` | function | The services whose details the post shows, as the footer names them after the server: a service counts once the template reads one of its values that holds something, such as an IMDb rating from OMDb; empty when the post shows none | " • IMDb via OMDb • TMDb" |
| `action` | string | Notification action | "new_item", "upgraded_item", "deleted_item" |
| `changes` | list | List of change objects (upgrades only) | See Changes Structure below |
| `deleted_file` | string | Deletion posts only: the removed file as `notifications.deletion_file` shows it, its file name by default, its full path, or none | "Heat (1995) [Bluray-1080p].mkv" |
| `thumbnail_url` | string | Thumbnail image URL | "https://..." |
| `tvdb_attribution_needed` | boolean | Show TheTVDB attribution | true/false |
| `image_quality` | integer | Image quality setting | 90 |
| `image_max_width` | integer | Max image width | 500 |
| `image_max_height` | integer | Max image height | 400 |

### Grouped notifications

A group holds new items or upgraded items, never both, and lists each one as an entry with its `item` and its `changes`, in the order they arrived.

| Variable | Type | Description |
|----------|------|-------------|
| `new_items` | list | The group's new items, each an entry with `item` and `changes`; empty in a group of upgrades |
| `upgraded_items` | list | The group's upgraded items, each an entry with `item` and the item's own `changes`; empty in a group of new items |
| `total_items` | integer | How many items the group holds |
| `categories` | dictionary | The group's entries by kind, under `movies`, `tv` (series, seasons and episodes), `music` (tracks, albums, artists and music videos) and `other` (everything else, such as books), each with a `new` and an `upgraded` list; a kind the group has no item of is left out |
| `category` | string | The one kind the group's items are, `movies`, `tv`, `music` or `other`, as a group by type always is; `other` when the group holds more than one kind |
| `post_number` | integer | Which post this is, when a group is too large for one post and goes out in several |
| `post_count` | integer | How many posts the group goes out in; 1 when it fits one |
</details>

## Changes (upgrade posts)

When `action` is `upgraded_item`, `changes` holds what changed, each change a dictionary:

| Property | Type | Description | Example |
|---|---|---|---|
| `type` | string | the kind of change, one of the types below | "resolution" |
| `field` | string | the item property that changed | "resolution", "video_range", "subtitle_count" |
| `old_value` | any | the value before | "1080p", "h264", 2, "SDR" |
| `new_value` | any | the value now | "4K", "hevc", 6, "HDR10" |
| `description` | string | the change in words | "Resolution changed from 1080p to 4K" |
| `direction` | string | `upgrade`, `downgrade` or `change` | "upgrade" |

| Type | Field | Values | Example |
|---|---|---|---|
| `resolution` | `resolution` | the resolution as `item.resolution` names it | "1080p" → "4K" |
| `video_codec` | `video_codec` | the video codec | "h264" → "hevc" |
| `audio_codec` | `audio_codec` | the audio codec | "aac" → "truehd" |
| `audio_channels` | `audio_channels` | the number of audio channels | 2 → 6 |
| `hdr_status` | `video_range` | SDR or the HDR format | "SDR" → "HDR10" |
| `file_size` | `file_size` | the size in bytes, when it changed by more than 10 % | 4294967296 → 8589934592 |
| `subtitles` | `subtitle_count` or `subtitle_languages` | the number of subtitle tracks, or the sorted list of their languages | 1 → 3, ["eng"] → ["eng", "spa"] |

A replacement whose resolution, audio channels or HDR format got worse is stored without a post, and an upgrade's list leaves out any other change for the worse; [Replacements And Deletions](Replacements-And-Deletions.md) explains when a replaced file is an upgrade. `file_size` and `subtitles` are watched only when turned on ([Configuration Reference](Configuration-Reference.md#watched-properties)). The `change_name` filter names a type in plain words: Resolution, Video codec, Audio codec, Audio channels, HDR, File size, Subtitles; `change_name(mid_sentence=True)` starts it with a small letter unless it is an acronym.

### Showing the changes

Each change as a field, its name from `change_name` and its new value in bold:

```jinja2
"fields": [
  {% for change in changes[:5] %}
  {
    "name": {{ ("🔄 " ~ (change.type | change_name)) | tojson }},
    "value": {{ ((change.old_value or 'Unknown') | string ~ " → **" ~ (change.new_value or 'Unknown') | string ~ "**") | tojson }},
    "inline": true
  }{% if not loop.last %},{% endif %}
  {% endfor %}
]
```

A file size change reads better in gigabytes:

```jinja2
{% if change.type == 'file_size' %}{{ "%.1f" % (change.new_value / 1073741824) }} GB{% endif %}
```

### Changes in grouped posts

Each entry of `upgraded_items` carries its own `changes`:

```jinja2
{% for entry in upgraded_items %}
  **{{ entry.item.name }}**
  {% for change in entry.changes %}
    {{ change.type | change_name }}: {{ change.old_value }} → {{ change.new_value }}{% if not loop.last %} • {% endif %}
  {% endfor %}
{% endfor %}
```

## Metadata from OMDb, TMDb and TheTVDB

When API keys are configured, additional metadata is fetched and attached to items as nested objects:

<details>
<summary>Click to expand complete external metadata properties reference tables</summary>

### OMDb metadata (`item.omdb`)

Available when OMDb API key is configured:

| Property | Type | Description | Example |
|----------|------|-------------|---------|
| `item.omdb.imdb_id` | string | IMDb identifier | "tt0133093" |
| `item.omdb.title` | string | Movie/show title | "The Matrix" |
| `item.omdb.year` | string | Release year | "1999" |
| `item.omdb.rated` | string | MPAA rating | "R", "PG-13" |
| `item.omdb.released` | string | Release date | "31 Mar 1999" |
| `item.omdb.runtime` | string | Duration | "136 min" |
| `item.omdb.runtime_minutes` | integer | Duration in minutes | 136 |
| `item.omdb.genre` | string | Comma-separated genres | "Action, Sci-Fi" |
| `item.omdb.genres_list` | list | Genres as list | ["Action", "Sci-Fi"] |
| `item.omdb.director` | string | Director name(s) | "Lana Wachowski, Lilly Wachowski" |
| `item.omdb.writer` | string | Writer name(s) | "Lilly Wachowski, Lana Wachowski" |
| `item.omdb.actors` | string | Comma-separated cast | "Keanu Reeves, Laurence Fishburne" |
| `item.omdb.actors_list` | list | Cast as list | ["Keanu Reeves", "Laurence Fishburne"] |
| `item.omdb.plot` | string | Synopsis | "A computer hacker learns..." |
| `item.omdb.language` | string | Languages | "English" |
| `item.omdb.languages_list` | list | Languages as list | ["English"] |
| `item.omdb.country` | string | Countries | "United States, Australia" |
| `item.omdb.countries_list` | list | Countries as list | ["United States", "Australia"] |
| `item.omdb.awards` | string | Awards won | "Won 4 Oscars. 42 wins & 51 nominations" |
| `item.omdb.poster` | string | Poster URL | "https://m.media-amazon.com/..." |
| `item.omdb.metascore` | string | Metacritic score | "73" |
| `item.omdb.imdb_rating` | string | IMDb rating | "8.7" |
| `item.omdb.imdb_votes` | string | IMDb vote count | "1,971,245" |
| `item.omdb.box_office` | string | Box office earnings | "$171,479,930" |
| `item.omdb.production` | string | Production company | "Warner Bros. Pictures" |
| `item.omdb.website` | string | Official website | "http://www.whatisthematrix.com" |
| `item.omdb.total_seasons` | string | Number of seasons (TV) | "5" |
| `item.omdb.ratings` | list | All ratings | See ratings section |
| `item.omdb.ratings_dict` | dict | Ratings by source | `{"imdb": ..., "rotten_tomatoes": ...}` |

### TheTVDB metadata (`item.tvdb`)

Available when TheTVDB API key is configured (TV shows only):

| Property | Type | Description | Example |
|----------|------|-------------|---------|
| `item.tvdb.tvdb_id` | integer | TheTVDB identifier | 81189 |
| `item.tvdb.name` | string | Series name | "Breaking Bad" |
| `item.tvdb.slug` | string | URL slug | "breaking-bad" |
| `item.tvdb.overview` | string | Series synopsis | "Walter White, a struggling..." |
| `item.tvdb.status` | string | Series status | "Ended", "Continuing" |
| `item.tvdb.first_aired` | string | Premiere date | "2008-01-20" |
| `item.tvdb.last_aired` | string | Last episode date | "2013-09-29" |
| `item.tvdb.next_aired` | string | Next episode date | null |
| `item.tvdb.rating` | float | TheTVDB rating | 9.3 |
| `item.tvdb.rating_count` | integer | Number of ratings | 15234 |
| `item.tvdb.score` | float | TheTVDB score | 98.5 |
| `item.tvdb.average_runtime` | integer | Average episode runtime | 47 |
| `item.tvdb.genres` | list | Genre names | ["Crime", "Drama", "Thriller"] |
| `item.tvdb.tags` | list | Tag names | ["drug cartel", "cancer", "meth"] |
| `item.tvdb.original_country` | string | Country of origin | "us" |
| `item.tvdb.original_language` | string | Original language | "eng" |
| `item.tvdb.poster_url` | string | Poster image URL | "https://artworks.thetvdb.com/..." |
| `item.tvdb.banner_url` | string | Banner image URL | "https://artworks.thetvdb.com/..." |
| `item.tvdb.fanart_url` | string | Fanart image URL | "https://artworks.thetvdb.com/..." |
| `item.tvdb.year` | string | Year premiered | "2008" |
| `item.tvdb.companies` | list | Production companies | List of company objects |
| `item.tvdb.characters` | list | Character information | List of character objects |
| `item.tvdb.artworks` | list | Available artwork | List of artwork objects |

### TMDb metadata (`item.tmdb`)

Available when TMDb API key is configured:

| Property | Type | Description | Example |
|----------|------|-------------|---------|
| `item.tmdb.tmdb_id` | integer | TMDb identifier | 603 |
| `item.tmdb.imdb_id` | string | IMDb identifier | "tt0133093" |
| `item.tmdb.title` | string | Title/name | "The Matrix" |
| `item.tmdb.original_title` | string | Original language title | "The Matrix" |
| `item.tmdb.tagline` | string | Marketing tagline | "Welcome to the Real World" |
| `item.tmdb.overview` | string | Synopsis | "Set in the 22nd century..." |
| `item.tmdb.status` | string | Release status | "Released" |
| `item.tmdb.release_date` | string | Release date (movies) | "1999-03-30" |
| `item.tmdb.first_air_date` | string | First air date (TV) | "2008-01-20" |
| `item.tmdb.last_air_date` | string | Last air date (TV) | "2013-09-29" |
| `item.tmdb.vote_average` | float | Average rating (0-10) | 8.7 |
| `item.tmdb.vote_count` | integer | Number of votes | 24536 |
| `item.tmdb.popularity` | float | Popularity score | 98.432 |
| `item.tmdb.runtime` | integer | Runtime in minutes | 136 |
| `item.tmdb.budget` | integer | Production budget | 63000000 |
| `item.tmdb.revenue` | integer | Box office revenue | 467222728 |
| `item.tmdb.genres` | list | Genre objects (raw) | [{"id": 28, "name": "Action"}] |
| `item.tmdb.genres_list` | list | Genre names (processed) | ["Action", "Adventure", "Sci-Fi"] |
| `item.tmdb.production_companies` | list | Production companies | [{"name": "Warner Bros."}] |
| `item.tmdb.poster_path` | string | Poster path | "/f89U3ADr1oiB1s9GkdPOEpXUk5H.jpg" |
| `item.tmdb.backdrop_path` | string | Backdrop path | "/fNG7i7RqMErkcqhohV2a6cV1Ehy.jpg" |
| `item.tmdb.poster_url` | string | Full poster URL | "https://image.tmdb.org/t/p/w500/..." |
| `item.tmdb.backdrop_url` | string | Full backdrop URL | "https://image.tmdb.org/t/p/original/..." |
| `item.tmdb.number_of_seasons` | integer | Season count (TV) | 5 |
| `item.tmdb.number_of_episodes` | integer | Episode count (TV) | 62 |
| `item.tmdb.in_production` | boolean | Still in production (TV) | false |
| `item.tmdb.networks` | list | TV networks | [{"name": "AMC"}] |
| `item.tmdb.created_by` | list | Show creators (TV) | [{"name": "Vince Gilligan"}] |

### Linked ratings (`item.rating_links`)

The ratings every shipped template shows, in the order IMDb, Rotten Tomatoes, Metacritic, TMDb and TheTVDB, each with
`name`, `value`, `url`, the item's page at that source, and `source`, the service the score came from (`omdb`,
`mdblist`, `tmdb`, `tvdb` or `jellyfin`). Rotten Tomatoes and Metacritic are MDBList's current scores
when it is set up; otherwise Metacritic is OMDb's and Rotten Tomatoes is Jellyfin's critic rating. Rotten Tomatoes and
Metacritic link to the title's own page when Wikidata names it (`metadata_services.wikidata_links`), else to the site's
search. The `rating_line` filter shows them as one linked line:

```jinja2
{{ item.rating_links | rating_line }}
{# [**IMDb:** 8.7](https://www.imdb.com/title/tt0133093/) • [**RT:** 83%](https://www.rottentomatoes.com/m/matrix) • ... #}
```

### Ratings by source (`item.ratings`)

A simplified ratings dictionary that aggregates all external API rating sources:

| Property | Type | Description | Example |
|----------|------|-------------|---------|
| `item.ratings.imdb` | dict | IMDb rating info | `{"value": "8.7/10", "normalized": 8.7}` |
| `item.ratings.rotten_tomatoes` | dict | RT rating info | `{"value": "88%", "normalized": 8.8}` |
| `item.ratings.metacritic` | dict | Metacritic info | `{"value": "73/100", "normalized": 7.3}` |
| `item.ratings.imdb_score` | string | Direct IMDb score | "8.7" |
| `item.ratings.imdb_votes` | string | IMDb vote count | "1,971,245" |
| `item.ratings.metascore` | string | Metacritic score | "73" |
| `item.ratings.tvdb` | dict | TheTVDB rating | `{"value": 9.3, "count": 15234}` |
| `item.ratings.tmdb` | dict | TMDb rating | `{"value": "8.7/10", "normalized": 8.7, "count": 24536}` |
</details>

## Jinja2 basics

### Jinja2

Jinja2 is a templating engine that allows you to create dynamic content by combining templates with data. In Jellynouncer, it generates Discord webhook JSON.

### Syntax

#### Variables
Display a variable's value:
```jinja2
{{ item.name }}                    <!-- Output: "The Matrix" -->
{{ item.year }}                    <!-- Output: 1999 -->
```

#### Conditionals
Show content based on conditions:
```jinja2
{% if item.year %}
  Released in {{ item.year }}
{% endif %}

{% if item.resolution in ["4K", "2160p"] %}
  4K Ultra HD
{% elif item.resolution == "1080p" %}
  Full HD
{% else %}
  Standard Definition
{% endif %}
```

#### Loops
Iterate over lists:
```jinja2
{% for genre in item.genres %}
  {{ genre }}{% if not loop.last %}, {% endif %}
{% endfor %}
<!-- Output: Action, Sci-Fi, Thriller -->
```

#### Filters
Transform data using filters:
```jinja2
{{ item.name | upper }}            <!-- THE MATRIX -->
{{ item.name | lower }}            <!-- the matrix -->
{{ item.name | title }}            <!-- The Matrix -->
{{ item.overview[:100] }}          <!-- First 100 characters -->
{{ item.genres | join(", ") }}     <!-- Action, Sci-Fi -->
{{ item.file_size / 1073741824 | round(2) }} GB
{{ item.item_type | kind_name }}   <!-- Music video, Audiobook, Song, Album; other kinds unchanged -->
```

#### String formatting
Format numbers and strings using Python-style formatting:
```jinja2
{# Correct syntax for formatting numbers #}
{{ "%.1f" % (item.file_size / 1073741824) }} GB     <!-- 1.5 GB -->
{{ "%.2f" % (item.file_size / 1073741824) }} GB     <!-- 1.50 GB -->
{{ "%02d" % item.season_number }}                   <!-- 01, 02, 03... -->
{{ "%03d" % item.episode_number }}                  <!-- 001, 002, 003... -->

{# The format filter does the same #}
{{ '%.1f' | format(item.file_size / 1073741824) }}  <!-- 1.5 -->
{{ '%02d' | format(item.season_number) }}           <!-- 01, 02, 03... -->
```

#### Comments
Add notes that won't appear in output:
```jinja2
{# This is a comment and won't be in the JSON output #}
```

### Missing values

**Always check if a property exists before using it:**

```jinja2
{# WRONG - Will cause error if property is null #}
{{ item.resolution }}

{# CORRECT - Safe null checking #}
{% if item.resolution %}{{ item.resolution }}{% endif %}

{# ALTERNATIVE - Using 'is defined' #}
{% if item.resolution is defined and item.resolution %}
  {{ item.resolution }}
{% endif %}

{# DEFAULT VALUES - Provide fallback #}
{{ item.year or "Unknown Year" }}
{{ item.video_height or 0 }}
```

## Basic examples

### A minimal new item template

```jinja2
{
  "embeds": [
    {
      "title": "New {{ item.item_type }} Added",
      "description": "**{{ item.name }}**",
      "color": {{ color }}
    }
  ]
}
```

### A movie template that checks each detail

```jinja2
{
  "embeds": [
    {
      "title": "🎬 New Movie Added",
      "description": "**{{ item.name }}**{% if item.year %} ({{ item.year }}){% endif %}",
      "color": {{ color }},
      "fields": [
        {% set fields = [] %}
        {% if item.resolution %}
          {% set _ = fields.append(1) %}
        {
          "name": "Quality",
          "value": "{{ item.resolution }}",
          "inline": true
        }{% if item.runtime_ticks or item.genres %},{% endif %}
        {% endif %}
        {% if item.runtime_ticks %}
          {% set _ = fields.append(1) %}
        {
          "name": "Runtime",
          "value": "{{ (item.runtime_ticks / 600000000) | int }} minutes",
          "inline": true
        }{% if item.genres %},{% endif %}
        {% endif %}
        {% if item.genres and item.genres | length > 0 %}
        {
          "name": "Genres",
          "value": "{{ item.genres[:3] | join(', ') }}",
          "inline": true
        }
        {% endif %}
      ]
    }
  ]
}
```

### An episode template

```jinja2
{
  "embeds": [
    {
      "title": "📺 New Episode",
      "description": "**{{ item.series_name }}**\nS{{ "%02d" % (item.season_number or 0) }}E{{ "%02d" % (item.episode_number or 0) }} - {{ item.name }}",
      "color": {{ color }},
      "fields": [
        {% if item.overview %}
        {
          "name": "Synopsis",
          "value": "{{ (item.overview[:200] + '...') if item.overview | length > 200 else item.overview }}",
          "inline": false
        },
        {% endif %}
        {% if item.resolution %}
        {
          "name": "Quality",
          "value": "{{ item.resolution }}{% if item.video_range and item.video_range != 'SDR' %} {{ item.video_range }}{% endif %}",
          "inline": true
        },
        {% endif %}
        {% if item.audio_codec %}
        {
          "name": "Audio",
          "value": "{{ item.audio_codec | upper }}{% if item.audio_channels %} {{ item.audio_channels }}.{% if item.audio_channels > 2 %}1{% else %}0{% endif %}{% endif %}",
          "inline": true
        }
        {% endif %}
      ],
      {% if item.series_id %}
      "thumbnail": {
        "url": "{{ jellyfin_url }}/Items/{{ item.series_id }}/Images/Primary?maxHeight=300"
      },
      {% endif %}
      "timestamp": "{{ timestamp }}"
    }
  ]
}
```

## More examples

### Counting fields as they are added

Prevent Discord's 25-field limit:

```jinja2
{
  "embeds": [
    {
      "title": "New {{ item.item_type }}",
      "description": "**{{ item.name }}**",
      "color": {{ color }},
      "fields": [
        {% set field_count = namespace(value=0) %}
        
        {% if item.resolution and field_count.value < 20 %}
          {% if field_count.value > 0 %},{% endif %}
          {% set field_count.value = field_count.value + 1 %}
        {
          "name": "Resolution",
          "value": "{{ item.resolution }}",
          "inline": true
        }
        {% endif %}
        
        {% if item.video_codec and field_count.value < 20 %}
          {% if field_count.value > 0 %},{% endif %}
          {% set field_count.value = field_count.value + 1 %}
        {
          "name": "Video Codec",
          "value": "{{ item.video_codec | upper }}",
          "inline": true
        }
        {% endif %}
        
        {# Continue for other fields... #}
      ]
    }
  ]
}
```

### Audio channel names

```jinja2
{% if item.audio_channels %}
  {% if item.audio_channels == 2 %}
    Stereo
  {% elif item.audio_channels == 6 %}
    5.1 Surround
  {% elif item.audio_channels == 8 %}
    7.1 Surround
  {% else %}
    {{ item.audio_channels }} channels
  {% endif %}
{% endif %}
```

### File sizes

```jinja2
{% if item.file_size %}
  {% if item.file_size < 1073741824 %}
    {{ "%.2f" | format(item.file_size / 1048576) }} MB
  {% elif item.file_size < 1099511627776 %}
    {{ "%.2f" | format(item.file_size / 1073741824) }} GB
  {% else %}
    {{ "%.2f" | format(item.file_size / 1099511627776) }} TB
  {% endif %}
{% endif %}
```

### Running times

Jellyfin gives every book a placeholder running time of one second (10000000 ticks), so a running time is worth showing only from one minute up, and never for a book. The shipped templates follow that, and show an audiobook's running time as its length.

```jinja2
{% if item.item_type != 'Book' and (item.runtime_ticks or 0) >= 600000000 %}
  {% set total_seconds = (item.runtime_ticks / 10000000) | int %}
  {% set hours = (total_seconds / 3600) | int %}
  {% set minutes = ((total_seconds % 3600) / 60) | int %}
  {% if hours > 0 %}
    {{ hours }}h {{ minutes }}m
  {% else %}
    {{ minutes }} minutes
  {% endif %}
{% endif %}
```

### Quality labels

```jinja2
{% if item.resolution %}
  {% if item.resolution in ["8K", "4320p"] %}
    📺 **8K**
  {% elif item.resolution in ["4K", "2160p"] %}
    📺 **4K UHD**
  {% elif item.resolution == "1080p" %}
    📺 **FHD**
  {% elif item.resolution == "720p" %}
    📺 **HD**
  {% else %}
    📺 **SD**
  {% endif %}
  {% if item.video_range and item.video_range != 'SDR' %}
    • 🌈 **{{ item.video_range }}**
  {% endif %}
{% endif %}
```

### An upgrade's changes

For upgrade templates with change tracking:

```jinja2
{% if changes and changes | length > 0 %}
  "fields": [
    {
      "name": "🔄 Upgrades",
      "value": "{% for change in changes[:5] -%}
        {%- if change.type == 'resolution' -%}
          📐 {{ change.old_value or 'Unknown' }} → **{{ change.new_value }}**
        {%- elif change.type == 'video_codec' -%}
          🎞️ {{ change.old_value or 'Unknown' }} → **{{ change.new_value | upper }}**
        {%- elif change.type == 'audio_codec' -%}
          🔊 {{ change.old_value or 'Unknown' }} → **{{ change.new_value | upper }}**
        {%- elif change.type == 'hdr_status' -%}
          🌈 {{ change.old_value or 'SDR' }} → **{{ change.new_value }}**
        {%- endif -%}
        {%- if not loop.last %}
{{ '' }}{%- endif -%}
      {%- endfor %}",
      "inline": false
    }
  ]
{% endif %}
```

## Metadata in templates

### Ratings from several sources

The shipped templates show every rating, each linked to its page, with one line:

```jinja2
{% if item.rating_links %}⭐ {{ item.rating_links | rating_line }}{% endif %}
```

To lay the ratings out yourself, use `item.ratings`:

```jinja2
{% if item.ratings %}
  {# Display IMDb rating if available #}
  {% if item.ratings.imdb_score %}
    ⭐ IMDb: {{ item.ratings.imdb_score }}/10
    {% if item.ratings.imdb_votes %}({{ item.ratings.imdb_votes }} votes){% endif %}
  {% endif %}
  
  {# Display Rotten Tomatoes if available #}
  {% if item.ratings.rotten_tomatoes %}
    🍅 RT: {{ item.ratings.rotten_tomatoes.value }}
  {% endif %}
  
  {# Display Metacritic if available #}
  {% if item.ratings.metascore %}
    📊 Metacritic: {{ item.ratings.metascore }}/100
  {% endif %}
  
  {# Display TheTVDB rating for TV shows #}
  {% if item.ratings.tvdb %}
    📺 TheTVDB: {{ item.ratings.tvdb.value }}/10 ({{ item.ratings.tvdb.count }} ratings)
  {% endif %}
{% endif %}
```

### TMDb genres and votes

```jinja2
{% if item.tmdb %}
  {# Use genres_list for processed genre names #}
  {% if item.tmdb.genres_list %}
    Genres: {{ item.tmdb.genres_list | join(", ") }}
    <!-- Output: "Action, Adventure, Science Fiction" -->
  {% endif %}
  
  {# item.tmdb.genres holds TMDb's raw genre objects; genres_list holds their names #}
  
  {# Display vote average and count #}
  {% if item.tmdb.vote_average %}
    Rating: {{ item.tmdb.vote_average }}/10 ({{ item.tmdb.vote_count }} votes)
  {% endif %}
{% endif %}
```

### OMDb details

```jinja2
{% if item.omdb %}
  "fields": [
    {% if item.omdb.imdb_rating %}
    {
      "name": "⭐ Ratings",
      "value": "**IMDb:** {{ item.omdb.imdb_rating }}/10{% if item.omdb.metascore %}\n**Metacritic:** {{ item.omdb.metascore }}/100{% endif %}{% if item.omdb.ratings_dict.rotten_tomatoes %}\n**Rotten Tomatoes:** {{ item.omdb.ratings_dict.rotten_tomatoes.value }}{% endif %}",
      "inline": true
    },
    {% endif %}
    {% if item.omdb.awards %}
    {
      "name": "🏆 Awards",
      "value": "{{ item.omdb.awards }}",
      "inline": false
    },
    {% endif %}
    {% if item.omdb.box_office %}
    {
      "name": "💰 Box Office",
      "value": "{{ item.omdb.box_office }}",
      "inline": true
    }
    {% endif %}
  ]
{% endif %}
```

### TheTVDB details

```jinja2
{% if item.tvdb %}
  {# Series information with TheTVDB data #}
  "description": "**{{ item.tvdb.name or item.name }}**\n{{ item.tvdb.overview or item.overview }}",
  "fields": [
    {% if item.tvdb.status %}
    {
      "name": "📺 Status",
      "value": "{{ item.tvdb.status }}",
      "inline": true
    },
    {% endif %}
    {% if item.tvdb.genres %}
    {
      "name": "🎭 Genres",
      "value": "{{ item.tvdb.genres[:5] | join(', ') }}",
      "inline": true
    },
    {% endif %}
    {% if item.tvdb.rating %}
    {
      "name": "⭐ TheTVDB Rating",
      "value": "{{ item.tvdb.rating }}/10 ({{ item.tvdb.rating_count }} votes)",
      "inline": true
    }
    {% endif %}
  ],
  {% if item.tvdb.poster_url %}
  "thumbnail": {
    "url": "{{ item.tvdb.poster_url }}"
  },
  {% endif %}
  {% if tvdb_attribution_needed %}
  "footer": {
    "text": "Metadata provided by TheTVDB",
    "icon_url": "{{ server_icon_url }}"
  }
  {% endif %}
{% endif %}
```

### TMDb ratings, budget and artwork

```jinja2
{% if item.tmdb %}
  "fields": [
    {% if item.tmdb.vote_average %}
    {
      "name": "⭐ TMDb Rating",
      "value": "{{ item.tmdb.vote_average }}/10 ({{ item.tmdb.vote_count }} votes)",
      "inline": true
    },
    {% endif %}
    {% if item.tmdb.budget and item.tmdb.revenue %}
    {
      "name": "💰 Financial",
      "value": "**Budget:** ${{ '{:,}'.format(item.tmdb.budget) }}\n**Revenue:** ${{ '{:,}'.format(item.tmdb.revenue) }}",
      "inline": false
    },
    {% endif %}
    {% if item.tmdb.tagline %}
    {
      "name": "📝 Tagline",
      "value": "*{{ item.tmdb.tagline }}*",
      "inline": false
    }
    {% endif %}
  ],
  {% if item.tmdb.backdrop_url %}
  "image": {
    "url": "{{ item.tmdb.backdrop_url }}"
  }
  {% endif %}
{% endif %}
```

### An example with every metadata source

```jinja2
{
  "embeds": [
    {
      "title": "🎬 {{ item.name }}{% if item.year %} ({{ item.year }}){% endif %}",
      
      {# Use best available synopsis #}
      "description": "{{ item.tmdb.overview or item.omdb.plot or item.overview or 'No description available' }}",
      
      "color": {{ color }},
      
      "fields": [
        {# Aggregated ratings field #}
        {% if item.ratings and (item.ratings.imdb_score or item.ratings.metascore or item.ratings.rotten_tomatoes) %}
        {
          "name": "⭐ Ratings",
          "value": "{% if item.ratings.imdb_score %}**IMDb:** {{ item.ratings.imdb_score }}/10{% endif %}{% if item.ratings.rotten_tomatoes %}{% if item.ratings.imdb_score %}\n{% endif %}**RT:** {{ item.ratings.rotten_tomatoes.value }}{% endif %}{% if item.ratings.metascore %}{% if item.ratings.imdb_score or item.ratings.rotten_tomatoes %}\n{% endif %}**Metacritic:** {{ item.ratings.metascore }}/100{% endif %}",
          "inline": true
        },
        {% endif %}
        
        {# Cast from OMDb #}
        {% if item.omdb and item.omdb.actors_list %}
        {
          "name": "🎭 Cast",
          "value": "{{ item.omdb.actors_list[:3] | join(', ') }}",
          "inline": true
        },
        {% endif %}
        
        {# Runtime with fallback #}
        {% if item.omdb.runtime_minutes or item.tmdb.runtime or item.runtime_ticks %}
        {
          "name": "⏱️ Runtime",
          "value": "{% if item.omdb.runtime_minutes %}{{ item.omdb.runtime_minutes }} min{% elif item.tmdb.runtime %}{{ item.tmdb.runtime }} min{% elif item.runtime_ticks %}{{ (item.runtime_ticks / 600000000) | int }} min{% endif %}",
          "inline": true
        },
        {% endif %}
        
        {# Technical specs #}
        {% if item.resolution %}
        {
          "name": "📐 Quality",
          "value": "{{ item.resolution }}{% if item.video_range and item.video_range != 'SDR' %} {{ item.video_range }}{% endif %}",
          "inline": true
        },
        {% endif %}
        
        {# Awards if available #}
        {% if item.omdb and item.omdb.awards and item.omdb.awards != 'N/A' %}
        {
          "name": "🏆 Awards",
          "value": "{{ item.omdb.awards }}",
          "inline": false
        }
        {% endif %}
      ],
      
      {# Use best available image #}
      {% if item.tmdb and item.tmdb.poster_url %}
      "thumbnail": {
        "url": "{{ item.tmdb.poster_url }}"
      },
      {% elif item.tvdb and item.tvdb.poster_url %}
      "thumbnail": {
        "url": "{{ item.tvdb.poster_url }}"
      },
      {% elif item.omdb and item.omdb.poster %}
      "thumbnail": {
        "url": "{{ item.omdb.poster }}"
      },
      {% else %}
      "thumbnail": {
        "url": "{{ jellyfin_url }}/Items/{{ item.item_id }}/Images/Primary?maxHeight=300"
      },
      {% endif %}
      
      {# Footer with attributions #}
      "footer": {
        "text": "{{ item.server_name or 'Jellyfin' }}{% if tvdb_attribution_needed %} • Metadata from TheTVDB{% endif %}",
        "icon_url": "{{ server_icon_url }}"
      },
      
      "timestamp": "{{ timestamp }}"
    }
  ]
}
```

## A complete example

Here's a production-ready template with all best practices:

```jinja2
{# 
  Production-Ready New Item Template
  Handles all media types with proper null checking
#}
{
  "embeds": [
    {
      {# Dynamic title based on media type #}
      "title": "{% if item.item_type == 'Movie' %}🎬 New Movie{% elif item.item_type == 'Episode' %}📺 New Episode{% elif item.item_type == 'Audio' %}🎵 New Music{% else %}📁 New {{ item.item_type }}{% endif %}",
      
      {# Rich description with safe property access #}
      "description": "{% if item.item_type == 'Episode' and item.series_name -%}
        **{{ item.series_name }}**
        S{{ "%02d" % (item.season_number or 0) }}E{{ "%02d" % (item.episode_number or 0) }} - {{ item.name }}
      {%- else -%}
        **{{ item.name }}**{% if item.year %} ({{ item.year }}){% endif %}
      {%- endif -%}
      {%- if item.tagline %}
*{{ item.tagline }}*{% endif -%}
      {%- if item.overview %}

{{ (item.overview[:300] + '...') if item.overview | length > 300 else item.overview }}{% endif %}",
      
      "color": {{ color }},
      
      {# Smart field generation with limit checking #}
      "fields": [
        {% set fields_added = namespace(count=0) %}
        
        {# Technical specifications row #}
        {% if item.resolution and item.item_type not in ['Audio', 'MusicAlbum'] and fields_added.count < 20 %}
          {% if fields_added.count > 0 %},{% endif %}
          {% set fields_added.count = fields_added.count + 1 %}
        {
          "name": "📐 Quality",
          "value": "{{ item.resolution }}{% if item.video_range and item.video_range != 'SDR' %} {{ item.video_range }}{% endif %}",
          "inline": true
        }
        {% endif %}
        
        {% if item.video_codec and item.item_type not in ['Audio', 'MusicAlbum'] and fields_added.count < 20 %}
          {% if fields_added.count > 0 %},{% endif %}
          {% set fields_added.count = fields_added.count + 1 %}
        {
          "name": "🎞️ Video",
          "value": "{{ item.video_codec | upper }}{% if item.video_profile %} {{ item.video_profile }}{% endif %}",
          "inline": true
        }
        {% endif %}
        
        {% if item.audio_codec and fields_added.count < 20 %}
          {% if fields_added.count > 0 %},{% endif %}
          {% set fields_added.count = fields_added.count + 1 %}
        {
          "name": "🔊 Audio",
          "value": "{{ item.audio_codec | upper }}{% if item.audio_channels %} {% if item.audio_channels == 2 %}Stereo{% elif item.audio_channels == 6 %}5.1{% elif item.audio_channels == 8 %}7.1{% else %}{{ item.audio_channels }}ch{% endif %}{% endif %}",
          "inline": true
        }
        {% endif %}
        
        {# Metadata row #}
        {% if item.runtime_ticks and fields_added.count < 20 %}
          {% if fields_added.count > 0 %},{% endif %}
          {% set fields_added.count = fields_added.count + 1 %}
        {
          "name": "⏱️ Runtime",
          "value": "{% set minutes = (item.runtime_ticks / 600000000) | int %}{% set hours = (minutes / 60) | int %}{% set mins = minutes % 60 %}{% if hours > 0 %}{{ hours }}h {{ mins }}m{% else %}{{ mins }} min{% endif %}",
          "inline": true
        }
        {% endif %}
        
        {% if item.genres and item.genres | length > 0 and fields_added.count < 20 %}
          {% if fields_added.count > 0 %},{% endif %}
          {% set fields_added.count = fields_added.count + 1 %}
        {
          "name": "🎭 Genres",
          "value": "{{ item.genres[:3] | join(', ') }}{% if item.genres | length > 3 %} +{{ item.genres | length - 3 }}{% endif %}",
          "inline": true
        }
        {% endif %}
        
        {% if item.file_size and fields_added.count < 20 %}
          {% if fields_added.count > 0 %},{% endif %}
          {% set fields_added.count = fields_added.count + 1 %}
        {
          "name": "💾 Size",
          "value": "{{ \"%.1f\" % (item.file_size / 1073741824) }} GB",
          "inline": true
        }
        {% endif %}
      ],
      
      {# Thumbnail with fallback #}
      {% if item.item_type == 'Episode' and item.series_id %}
      "thumbnail": {
        "url": "{{ jellyfin_url }}/Items/{{ item.series_id }}/Images/Primary?maxHeight=300&quality=90"
      },
      {% elif item.item_id %}
      "thumbnail": {
        "url": "{{ jellyfin_url }}/Items/{{ item.item_id }}/Images/Primary?maxHeight=300&quality=90"
      },
      {% endif %}
      
      {# Footer with attribution #}
      "footer": {
        "text": "{{ item.server_name or 'Jellyfin' }}{% if tvdb_attribution_needed %} • Metadata from TheTVDB{% endif %}",
        "icon_url": "{{ server_icon_url }}"
      },
      
      {# Clickable link to item #}
      {% if item.item_id %}
      "url": "{{ jellyfin_url }}/web/index.html#!/details?id={{ item.item_id }}",
      {% endif %}
      
      "timestamp": "{{ timestamp }}"
    }
  ]
}
```

## Troubleshooting

| What you see | What to check |
|---|---|
| The post looks like the shipped one, not yours | A template that fails to render falls back to the shipped one, and the log names your template and the error. Check that the file exists in `templates.directory` under the name the setting gives, with the `.j2` extension |
| The log reports a JSON error | Every `{% %}` and `{{ }}` is closed, there is a comma between fields and none after the last, and a value outside quotes uses `tojson`, since a missing value, `True` or a list written bare is not JSON. Quotes and line breaks inside a value cannot cause one: every `{{ }}` is escaped for a JSON string |
| A detail is missing from the post | The property may be empty for that item: test it with `{% if item.property %}` before you show it, and check its spelling against the tables above |
| Discord refuses the post | The post is over one of [Discord's limits](#discords-limits): cut long text with `truncate`, and count fields to stay under 25 |

Debug logging (`server.log_level`, or `LOG_LEVEL`, set to `DEBUG`) logs each render in detail. It writes much more than the default, so set it back once you have what you need.

The template settings, one per kind of post and grouping mode, are listed in [Configuration Reference](Configuration-Reference.md#templates).

## Good habits

1. Test every optional property with `{% if %}` before you show it, and give it a default where a blank would read badly.
2. Cut long text to fit Discord's limits, and count fields to stay under 25.
3. Write a value outside quotes with `tojson`, and give a value between hand-written quotes a `default`, or a missing one reads as None.
4. Show sizes and running times in words people read: the examples above show the filters for them.
5. Account for every kind of item your libraries hold: movies, series, seasons, episodes, music, books, audiobooks and music videos.
6. Check every template with `/validate-templates` after you change one ([How To Change What A Post Shows](How-To-Change-What-A-Post-Shows.md#test-a-template)).

## See also

- [Jinja2 documentation](https://jinja.palletsprojects.com/)
- [Discord's webhook documentation](https://discord.com/developers/docs/resources/webhook)
- [Discord's embed limits](https://discord.com/developers/docs/resources/message#embed-object-embed-limits)
- The shipped templates in `/app/templates` in the container, the source of every post on [Discord Posts](Discord-Posts.md)
