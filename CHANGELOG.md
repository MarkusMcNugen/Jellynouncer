# Changelog

What changed in each Jellynouncer release.

## 2.1.0

### Upgrading

- The library sync reads only the items Jellyfin saved since the last pass, every `database.sync_interval_minutes` (10 by default), with a full check for removed items once a day from `database.full_sync_hour` (3 in the morning by default). It used to read the whole library after a start and every six hours. The first pass after the upgrade is a full one.
- Books, audiobooks and music videos are announced. Jellyfin's Webhook plugin never sends them, so Jellynouncer hears of them from Jellyfin's library events and from the library sync. For the events, with `jellyfin.live_events` on (the default), it signs in to Jellyfin as `jellyfin.user_id` through Quick Connect, approving the request with its API key; no password is needed, but Quick Connect must be on (Dashboard → General), and Jellyfin lists the sign-in under Dashboard → Devices as Jellynouncer. The first sync after the upgrade stores the books, audiobooks and music videos already in the library without announcing them.
- An item deleted in Jellyfin is kept, marked deleted, for `database.deleted_item_retention_days` (7), and its deletion is announced only once it has stayed gone for `notifications.deletion_wait_minutes` (60; 0 announces at once). Kept items are not counted on the Overview.
- Music videos go to the music webhook.
- Posts name a video's resolution as Jellyfin does, from the picture's width and height, so a 4K file reads 4K where posts said 2160p; `notifications.resolution_names` set to `height` keeps 2160p and 4320p. Templates get the name as `item.resolution`.
- Settings set by environment variables are no longer written into `config.json` when the Configuration page saves, and the page shows them as set by their variable.
- Templates you never edited are replaced with the new wording at startup, also when an editor changed only their line endings; an edited template keeps yours.
- The database keeps each item whole, every field Jellyfin has for it, compressed: about 3.5 KB for an episode and 5 KB for a film, so roughly 250 MB more for 70,000 episodes. The full pass that runs right after the upgrade reads every item whole once, about 5 seconds for each 100 items, so about an hour and a half for 100,000; later full checks read an item whole again only when Jellyfin has saved it since.
- A `JWT_SECRET_KEY` shorter than 32 bytes is not used: sign-in tokens are signed with the secret kept in the data directory, the log says why, and everyone signed in to such an install signs in once more. Set it to 32 bytes or more, such as the output of `openssl rand -base64 48`, to sign with your own.
- The web interface needs Safari 16.4, Chrome 111, Edge 111 or Firefox 128, or a later version.
- `X-Forwarded-For` is trusted by default only from loopback and Docker's bridge networks (`172.16.0.0/12`), where every private network was trusted, so a device on the LAN can no longer claim another address past the sign-in lockout and the rate limits. A reverse proxy that reaches Jellynouncer from a LAN address, such as one on another machine or a container with its own address on the LAN, needs that address in `FORWARDED_ALLOW_IPS`; without it, every client the proxy passes on shares its address for the limits and bans.
- Until sign-in is on, the web interface answers only addresses that are not public on the internet, such as the local network, Docker's networks and VPN addresses, and refuses the rest with 403, so a new install published before its owner turns sign-in on cannot be taken over from outside. An install reached from the internet with sign-in off stops answering there until sign-in is turned on from the local network, or through an SSH tunnel for one with no local network.

### Security

- Every image is scanned before it is published: Trivy, ZAP's baseline scan, testssl.sh, nmap and checks of sign-in, roles, limits and headers run against a server of it, and the push waits until they pass. Before each release a full assessment adds Grype, Dockle, semgrep, nuclei, nikto and a signed-in ZAP active scan. The wiki's Security Checks page lists both.
- The image no longer carries a compiler or pip. The Python packages are built in a stage of their own, the image takes Debian's security updates when it is built, and pip, which nothing runs once the packages are in place, is left out with the copies of other packages it carries. The image is 250 MB, from 523 MB, and Trivy finds 366 known vulnerabilities in it, none CRITICAL and none with a fix yet, where it found 2,432, two of them CRITICAL.
- Either service read the whole body of any request into memory, however large, signed in or not. A body larger than 1 MiB is now refused with 413 before anything reads it.
- The log lines the web interface's pages send, which it takes from anyone so that an error on the sign-in page still arrives, go to a log file of their own, `jellynouncer-client.log`, with at most 100 entries of 8 KB in a request. They went to the web log, in any number and size, so anyone who could reach the web interface could push its record of sign-ins and bans out of it.
- The web interface's fonts and icons are bundled with it, so its pages load nothing from Google Fonts or cdnjs, no visitor's address reaches either, and the Content-Security-Policy admits styles and fonts from the page's own origin alone. The image grows by about 1.5 MB, of which a browser fetches only the weights and characters a page uses.
- The webhook service no longer serves FastAPI's interactive `/docs` and `/redoc` pages and its `/openapi.json` schema, which showed its routes to anyone who could reach its port, and its answers carry security headers whose policy lets a browser load, run or frame nothing from them. Both services' answers also carry `Cross-Origin-Opener-Policy`, `Cross-Origin-Resource-Policy` and `X-Permitted-Cross-Domain-Policies`.
- The web interface no longer serves `/README.md`, a note about its image files that sat among them, or `/bundle-stats.html`, the build's map of its modules and their sizes.
- Responses no longer name the server software in a `Server` header, nor say in `X-Process-Time` how long the server worked on each.
- With `JELLYNOUNCER_ENABLE_CORS` on and `JELLYNOUNCER_ALLOWED_ORIGINS` set to `*`, cross-origin requests no longer carry credentials, which would have let every site act with a visitor's browser.
- Web API answers carry `Cache-Control: no-store`, so no browser or proxy keeps settings or account details, and pages carry `no-cache`, so a page cached before an upgrade is not shown after it.
- The ban database keeps refused sign-ins for 30 days and each ban until it ends, with at most 256 characters of the client's `User-Agent`. It kept every refused sign-in, with the whole header, for good.

### Added

- A setting for each Jellyfin library (`discord.library_routes`): its items can go to any webhook, or not be announced at all. The Configuration page's Discord tab lists Jellyfin's libraries by name, says where each one's items will post, and warns when a chosen webhook is off. A library set not to announce leaves no history entry and is counted under Not announced on the Overview.
- Posts in Discord forum channels: a forum channel's webhook gets each announcement as its own post, named after its title, with the tags in the webhook's `forum_tag_ids`. The Configuration page's test message works the same way.
- A way back in after a forgotten web interface password: `JELLYNOUNCER_RESET_SIGN_IN=1` turns sign-in off at start so a new password can be set in the web interface, and `python -m jellynouncer.reset_password` sets one from inside the container.
- View-only accounts: an account without admin rights can open every page of the web interface but change nothing. Each route that changes something answers it 403, and the web interface turns those fields and buttons off for it. `POST /api/auth/register` makes either kind, and `GET /api/auth/status` says whether the signed-in account may change things. The Configuration page's Web interface tab lists the accounts, adds one of either kind and removes one, always keeping the last admin, and a removed account's sign-in ends at once.
- The Configuration page tests the OMDb, TMDb and TheTVDB keys, and the Backups page shows each backup's kind and description.
- Notification history names each episode and season with its series, in notifications sent after the upgrade, and the History page is in the sidebar.
- Templates get `item.authors` and the `kind_name` and `change_name` filters, which name item kinds and upgrade changes in plain words.
- Book and audiobook posts of their own: the author, the publisher and a description of up to 1,000 characters (2,000 in the full template), with an audiobook's running time as its length and no running time for a book. Grouped posts name each book's author.
- Posters and covers show when Jellyfin is reachable only on your own network: a picture at an address Discord cannot fetch, such as `http://jellyfin:8096` or `http://192.168.1.20:8096`, is fetched by Jellynouncer and uploaded with the post. A picture at an address Discord can fetch stays a link.
- `jellyfin.public_url`, or `JELLYFIN_PUBLIC_URL`: the address people open Jellyfin at. Posts link to Jellyfin and show its pictures there, and the web interface's item windows load their pictures from it, while Jellynouncer keeps reaching Jellyfin at `server_url`. Without it, `server_url` serves for both, as before.
- Every post shows every rating it has, IMDb, Rotten Tomatoes, Metacritic, TMDb and TheTVDB, on one line, each linked to the title's page at that source. Rotten Tomatoes and Metacritic pages are found on Wikidata by the title's IMDb id (`metadata_services.wikidata_links`, on by default); without one the link opens the site's search. Templates get them as `item.rating_links`, shown linked by the `rating_line` filter.
- MDBList, an optional ratings service with a free key from mdblist.com, for current Rotten Tomatoes and Metacritic scores (`metadata_services.mdblist`, or `MDBLIST_API_KEY`). The Configuration page tests its key.
- Every template can use every field Jellyfin has for an item. `item.jellyfin` holds the whole item under Jellyfin's names, such as `item.jellyfin.OriginalTitle`, and the fields posts commonly use have lowercase names of their own: `item.original_title`, `item.community_rating`, `item.critic_rating`, `item.taglines`, `item.people`, `item.remote_trailers`, `item.external_urls`, `item.provider_ids`, `item.status` and more. New, upgraded, deleted and grouped posts all get them; a deleted item's come from the copy the library sync kept.
- Images for arm64 as well as amd64, each built and scanned on its own architecture, published to GitHub Container Registry (`ghcr.io/markusmcnugen/jellynouncer`) as well as Docker Hub, tagged with the version (`2.1.0`, `2.1` and `2`) as well as `latest`, and carrying a provenance attestation and an SBOM.

### Fixed

- Signing in was refused with 429 after ten requests of any kind within a minute, such as opening a page and clicking around, and adding an account after five: the limits for signing in, adding accounts and refreshing tokens counted every request the client had made. Each now counts only its own requests, and every other request counts against the 300 a minute.
- A replaced file is announced once, as an upgrade or not at all, whichever of Jellyfin's two events comes first, also when the library sync stores the new file before either event arrives, when the addition comes long after the deletion (the Webhook plugin holds an added item until its metadata is ready), and when the sync stores the new file between the two. It used to be announced as new and then as deleted when the addition came first, and a deletion post showed "None" and "S00E00" instead of the item's series and episode.
- Light mode was unreadable: titles and field text were near-white on white.
- Reloading or bookmarking the Backups or History page returned "Not Found".
- The theme follows the system until you pick one.
- A notification's detail window opened blank, the History page could fail to load, and the Overview showed statuses it had not checked.
- A refused sign-in showed no message.
- Twelve icons the web interface asked for do not exist in Font Awesome 7 Free and showed nothing.
- An overview Jellyfin keeps as HTML, such as a book's description, was posted with its tags; it is now plain text.
- An item without a file of its own, such as a season without a folder, is placed in its library by its parents in Jellyfin.
- A first library sync that did not run through, over an empty library or while Jellyfin was out of reach, was never tried again until a restart; it is now tried again every sync interval.
- Upgrade messages named changes by their field, such as "Hdr_Status Upgraded"; they now read "HDR upgraded".
- The Configuration page's test message failed on a forum channel's webhook.
- Every start wrote a sample warning and error to the log, so the Logs page always counted one of each.
- A detail window's title and tagline were hard to read over a bright backdrop.
- Discord refused a whole post, so nothing was announced, when a link or picture in it was at a host name without a dot, such as `http://jellyfin:8096`. The post now goes out with its pictures uploaded and without those links, and the log names the host once and says to set the public address.
- A running time under a minute showed as "0 min"; a post now shows a running time only from one minute up.
- Jellyfin going offline was noticed up to an hour late, because the five-minute connection check read a cached answer; each check now asks Jellyfin.
- The server-offline post gave the time three times, the status twice, and the error twice, once under a Python class name such as ClientConnectorError. It now says each once, with the reason in plain words and the address tried, such as "Connection refused at jellyfin:8096", and Discord shows the time in each reader's own zone.
- Every upgrade post logged an error with a traceback, "'MediaItem' object has no attribute 'original_title'", while it gathered more of the item's details, and the details were left out.
- `item.tagline` was always empty; it is now the item's first tagline.
- Stopping or restarting the container logged two errors with tracebacks, "Webhook service failed" and "Web service failed", after both services had already shut down cleanly.
- The Overview's Jellyfin item count added up every view, playlists included, and left out audiobooks and music videos, so it did not match the items the library sync stores. It now counts what a full sync reads.
- The Overview's chart of the kinds of items drew a line chart's axes around its ring.
- A detail window listed a person twice in the cast when Jellyfin holds them twice in the same part.
- A post lost the server's name when Jellyfin's webhook did not send it; it now keeps the name Jellyfin gives.
- A title TMDb or TheTVDB does not have was logged as a warning, and by TMDb also as an error after asking twice, so the Logs page counted them for every such post; it is now one request and a debug line.
- Rotten Tomatoes scores were missing from most posts, because OMDb no longer sends them, and upgrade posts showed a TMDb score without its scale. Posts now show MDBList's current score when it is set up, else Jellyfin's critic rating, the tomato score Jellyfin shows, and every TMDb score out of 10.
- A widescreen film was posted as 800p or 960p, its picture height, and a new copy that only cropped the picture differently was announced as a resolution change, or kept a real HDR or codec upgrade from being announced. A 1920x800 film is now 1080p, as in Jellyfin, and only a change between Jellyfin's resolutions counts.
- An episode post logged an error, "'NoneType' object is not subscriptable", and went out without its OMDb details when OMDb held no plot for the episode; TheTVDB and TMDb answers without an overview failed the same way.
- The server-online post's parts list always said Discord had no webhooks; it now counts the webhooks that are on and have an address.
- The server-online post that follows an outage showed Jellyfin's icon in place of the server's own for up to an hour, because a reading that failed while the server was down counted as the hour's reading; the icon is now read again with the next post.
- Announcement footers showed no icon on current Jellyfin, whose web client no longer serves /web/favicon.png. They now show the server's own icon, the touch icon its web client names, so a server with its own branding shows it; a server Discord cannot reach gets Jellyfin's icon. Templates can use it as `server_icon_url`.
- Filtering the Logs page by level, service or text dropped the lines that continue an entry, so an error showed without its traceback, and a search for text in a traceback showed that line alone. A filter keeps each entry whole, and both log endpoints match level and service ignoring case, as the page does.
- The container warned at every start that its user "may not have proper access to /app directory", a folder the application never writes. It now checks the config, templates, data and logs folders as that user and names any it cannot write. An image built from a checkout with Windows line endings named its version "unknown" in that log; it names it.
- The container's start printed some 47 debug messages from its entrypoint whatever the log level. They appear only with `DEBUG=true`, as documented.
- `JELLYNOUNCER_PRODUCTION` set without `JELLYNOUNCER_ALLOWED_HOSTS` made the web interface refuse every request, since its list of allowed hosts held only an empty name. With no host named it answers every host and logs a warning.
- A deletion that settled while another write held the database for more than 30 seconds, as the first full sync after an upgrade can, was lost and never announced, and a new or upgraded item was posted but not stored, so a repeat of its webhook could post it again. These writes wait for the database for up to 10 minutes, with a warning each time they try again, and a deletion that still cannot be recorded stays pending and is tried again.
- When Jellyfin could not be reached, a library sync pass and the server and user stats failed with "'auth.server-id'", the name of a setting the Jellyfin client library reads, in place of the cause, and a request Jellyfin refused with 401 failed the same way. They log the cause in plain words, such as "The server's name could not be looked up", and a refused request logs that Jellyfin refused the API key, which stays in use for the next request.
- A Logs page search for `lt`, `gt`, `amp` or `quot` turned `<`, `>`, `&` and `"` in matching lines into their HTML codes, such as `&lt;`.
- The summary a library sync ends with carried terminal color codes into `jellynouncer.log`, and the Logs page showed them as text, such as `[0m`. Log files keep the text without them, and the Logs page leaves them out of lines written before.
- `jellynouncer-web.log` held only the line saying it had been set up. Nothing the web interface logged reached it, nor anything its backups, certificates and settings logged: information lines were lost, and warnings and errors reached `docker logs` without a time or level. Every line the web interface logs is now in that file and in `docker logs`, once.
- The launcher's lines, such as "Starting Jellynouncer Services" and a service stopping unexpectedly, were never written to `jellynouncer.log`, and only the warnings and errors among them reached `docker logs`, without a time or level.
- Refreshing the Overview while Jellyfin's statistics were already being read started a second reading of them; it no longer does.
- Each service read and validated `config.json` three times as it started, so every start wrote the same configuration lines three times in each log. A service reads it once, and again when the file or an environment variable that overrides it changes.
- A detail window listed every subtitle track, naming one without a language by its format, so an episode with 30 such tracks read "subrip" 30 times. It lists each language once, with a count when several tracks share it, and the tracks without a language as one entry, such as "eng (2), 30 without a language".

### Changed

- The web interface, the Discord announcements and the template comments are written in plain words and sentence case; the announcements keep their emoji.
- The Overview's sections sit closer together, and its header wraps on a phone.
- The Overview's charts appear already drawn, without their animation, when the system asks for reduced motion.
- The Overview's 24-hour chart draws Notifications sent as a dashed line above Webhooks received, so both show when every webhook was announced; the received line used to hide it.
- Every post's footer names the Jellyfin server, followed by the services whose details the post shows, MDBList among them, and no service the post shows nothing from; compact posts get one too. Templates get the credits as `credits()`.
- A grouped notification too large for one post goes out in as many posts as Discord's limits need, each as full as fits and numbered, such as "12 new items (2 of 2)", where it listed some items and said how many more there were.
- An upgrade post that shows its resolution change does not repeat the new resolution as Quality now.
- Grouped posts head each episode with its series and number, such as Stick S02E01, with its title below, and their lines wrap between details, never between a mark and its value.
- The server status post gives every label a value, such as the next check's time and Notifications: Paused while Jellyfin is offline; its lists start each line with the status mark, so the marks line up; and it says 1 webhook and writes item counts with thousands separators.
- Deletion posts are red, `notifications.colors.deleted_item`, where they were green like new items. The Configuration page sets that color, and the one for a change of external IDs, which it did not list.
- A deletion post shows the removed file by its name, where it showed its full path on the server to everyone in the channel; `notifications.deletion_file` set to `path` shows the full path, and `none` shows nothing. Templates get it as `deleted_file`.
- A deletion post titles an episode by its series and number, such as Severance S01E01, with its title below, like every other post.
- The Discord tab's grouping option for the `all` mode is named Grouped by event, arranged by kind, which is what it does: one post for new items and one for upgraded ones, each with its items arranged by kind. It was named All in one message.
- The image runs Python 3.15 and builds the web interface with Node.js 26, and every library Jellynouncer and its web interface use is at its newest release.

### Removed

- The web interface's `/api/overview` no longer returns `items_week`, `discord_webhooks`, `queue_stats`, `system_health.webhook_service`, `system_health.last_sync` or `jellyfin_stats.system_info`. Each held the same empty value in every install, such as a webhook service always "stopped" while it ran, and nothing read them. `/api/health` reports the webhook service, `synced_items.last_sync_time` the last library sync, and the webhook service's `/stats` the Discord queue.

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
- Settings nothing read are retired: `discord.routing`, `discord.rate_limit`, `server.host`, `server.environment`, `server.development_mode`, `server.show_docker_interfaces`, `server.allowed_hosts`, `web_interface.enabled`, `web_interface.host`, `web_interface.jwt_secret`, `web_interface.auth_enabled`, `web_interface.username`, `web_interface.password`, `ssl.force_https`, the OMDb, TMDb and TVDB `base_url`, `tvdb.access_mode`, `backup.notification_on_success` and `backup.notification_on_failure`, and the `HOST` environment variable. A `config.json` that holds them still loads; the log names them once, and saving the Configuration page removes them. The [Configuration Reference](https://wiki.variablyconstant.com/jellynouncer/reference/Configuration-Reference/#settings-that-are-not-read) says what does each job instead.
- HTTPS responses carry HSTS only with `ssl.hsts_enabled` on, which is off by default, for `ssl.hsts_max_age` seconds; they always carried it for a year. Turn it on under Configuration → SSL/Security for an install with a certificate browsers trust.
- `server.data_dir` and `server.log_dir` now place every file and log, with `DATA_DIR` and `LOG_DIR` overriding them. The web database, the sign-in secret and the template cache followed `DATA_DIR` alone, and the launcher's and web interface's logs `LOG_DIR` alone, so an install that changed either setting without its variable finds those in the configured folder from now on.
- The first start of a new version backs up the configuration, the databases and the templates before anything migrates them, this upgrade included, as `backup.auto_backup_before_upgrade` always promised. A backup that fails is logged and the start goes on.

### Security

- Notification templates render in a sandbox. A template edited in the web interface could run code in the container.
- The log viewer reads only log files from the log directory. A file name such as `../config/config.json` could read any file in the container, every API key included.
- The web API refuses requests when it cannot read its security settings, where it used to serve them without checking sign-in.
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

- Every webhook got an error back and nothing was announced.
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
- A webhook body that cannot be read gets 400 instead of 500.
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
- The Configuration page shows the default notification colors when `config.json` sets none, or leaves some kinds out, such as a kind added in a later version, which showed as black.
- The container no longer makes an empty `certificates` folder, owned by root, in the data directory; HTTPS files are kept in its `ssl` folder.
- `LICENSE` holds the MIT license text.

### Removed

- `/docs` and `/redoc` on the web interface, which the Content-Security-Policy would block.
- `/webhook/debug` on the webhook service.
- `/api/notifications/history`, a copy of `/api/notifications`.
- The availability percentage on the overview, which no measurement supported.
- The Configuration page's Host, Environment, Allowed Hosts, Development Mode and Show Docker Interfaces fields, and the Web Interface tab's Enable, Host, Username, Password and JWT Secret fields, none of which did anything.
