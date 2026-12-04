---
title: Ratings And Their Sources
weight: 4
---

A post's ratings line shows each score with a link to the item's page at the site that gives it, in this order: IMDb, Rotten Tomatoes, Metacritic, TMDb and TheTVDB. A rating with no score for the item is left out, and one without a known page is shown without a link.

## Where each score comes from

| Rating | Score | Page it links to |
|---|---|---|
| IMDb | OMDb's IMDb rating, or MDBList's IMDb score when OMDb has none | the item's IMDb page, by its IMDb id |
| RT (Rotten Tomatoes) | MDBList's current score, else OMDb's when it sends one, else the critic rating Jellyfin holds | the title's page as Wikidata names it, else the page MDBList names, else Rotten Tomatoes' search for the title |
| MC (Metacritic) | MDBList's current score, else OMDb's Metascore | the title's page as Wikidata names it, else the page MDBList names, else Metacritic's search for the title |
| TMDb | TMDb's rating, or MDBList's TMDb score when TMDb has none | the entry TMDb rated |
| TheTVDB | TheTVDB's rating | the series' page at TheTVDB |

Wikidata is asked for a film's or series' Rotten Tomatoes and Metacritic pages by its IMDb id, free and without a key, while Link Rotten Tomatoes and Metacritic ratings to each title's own page is on, `metadata_services.wikidata_links`, the default.

Each service is used only when it is turned on and has a key ([How To Add Ratings](How-To-Add-Ratings.md)), and a fetched rating is reused for a week, `metadata_services.cache_duration_hours`.

## The footer

A post's footer names the Jellyfin server, then each service whose details the post shows, in this order: IMDb via OMDb, TheTVDB, TMDb and MDBList. A service the post shows nothing from is not named, and a Rotten Tomatoes score from Jellyfin's own critic rating names no service.

![A new movie post with its IMDb, Metacritic and TMDb ratings, and a footer naming the server, IMDb via OMDb and TMDb](/screenshots/discord-movie.png)

In templates, the ratings are `item.rating_links`, each with its name, value, page and the service it came from, and the footer's names are `credits()` ([Template Reference](Template-Reference.md)).
