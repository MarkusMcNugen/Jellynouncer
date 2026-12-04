---
title: How To Add Ratings
weight: 4
---

Without rating services, a post shows what Jellyfin knows about an item. Four services add scores from IMDb, Rotten Tomatoes, Metacritic, TMDb and TheTVDB, each linked to the item's page there, and details Jellyfin does not have. Each needs a key of its own.

![A new movie post with its IMDb, Metacritic and TMDb ratings, and a footer naming IMDb via OMDb and TMDb](/screenshots/discord-movie.png)

## Get API keys

| Service | Adds | Key |
|---|---|---|
| OMDb | IMDb ratings and more; a free key allows 1,000 requests a day | [omdbapi.com](https://www.omdbapi.com/apikey.aspx) |
| TMDb | ratings, posters and artwork | [themoviedb.org](https://developer.themoviedb.org/docs/getting-started) |
| TheTVDB | TV series and episode details; a user-supported key also needs its subscriber PIN | [thetvdb.com](https://thetvdb.com/api-information) |
| MDBList | current Rotten Tomatoes and Metacritic scores; a free key allows 1,000 lookups a day | [mdblist.com](https://mdblist.com/preferences/), under Preferences, API |

Each service works on its own, so any of them can be left out.

## Turn on the services

On the Configuration page's External services tab:

1. Turn on **Add ratings and details from the services below**.
2. For each service, enter its **API key** (and for TheTVDB its **Subscriber PIN** when the key needs one), and turn on **Use** it.
3. Choose **Test key** to check a key with one request to its service: it answers that the service accepted the key, or the reason the service gave for refusing it.
4. Save. The next post uses them; no restart is needed.

![The Configuration page's External services tab](/screenshots/configuration-external-services.png)

The keys can come from the environment instead, `OMDB_API_KEY`, `TMDB_API_KEY`, `TVDB_API_KEY`, `TVDB_SUBSCRIBER_PIN` and `MDBLIST_API_KEY`; each service is still turned on here.

## Other settings

- **Link Rotten Tomatoes and Metacritic ratings to each title's own page**, on by default, looks up those pages on Wikidata by the title's IMDb id, free and without a key. Off, those ratings link to each site's search.
- **Longest wait for a busy service (seconds)**, 60 by default, is the longest rate limit a TheTVDB lookup waits out; when TheTVDB asks for a longer wait, the post goes out without its data.
- A rating that has been fetched is reused for a week, `metadata_services.cache_duration_hours` in `config.json`.

The footer of each post names the services whose details it shows. [Ratings And Their Sources](Ratings-And-Their-Sources.md) says which service each score and link comes from.
