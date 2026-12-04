---
title: Discord Posts
weight: 5
---

Each kind of post as Discord shows it, made by the shipped templates from a real library, in your theme. The server offline and online posts use the templates' sample details, with an example address. [Template Reference](Template-Reference.md) lists what each template can show, and [How To Change What A Post Shows](How-To-Change-What-A-Post-Shows.md) changes it.

## A new movie

The title links to the movie in Jellyfin, the poster sits beside it, and every rating links to the movie's page at its source. The footer names the server, then the services whose details the post shows.

![A new movie post: The Wrecking Crew (2026), with its quality, video, audio, running time, genres and size, its IMDb, Metacritic and TMDb ratings, and a footer naming the server, IMDb via OMDb and TMDb](/screenshots/discord-movie.png)

## A new episode

An episode is titled by its series and number, with its own name below.

![A new episode post: Bad Monkey S02E01, You Can't Save All the Turtles, with its quality, video, audio, running time and size](/screenshots/discord-episode.png)

## An upgrade

A better copy of an item you already have. The change that decides the post, here the resolution, shows old and new; the stripe takes that change's color.

![An upgrade post: Mufasa: The Lion King, resolution upgraded from 1080p to 4K, with its new size and ratings](/screenshots/discord-upgrade.png)

## A deletion

Posted once the item has stayed gone for the deletion wait, in red, with the removed file's name.

![A deletion post: NOVA S53E14, Evolution: Need to Feed, removed from the library, with its kind, genre, file name and when it was removed](/screenshots/discord-deletion.png)

## A group

With grouping on, items that arrive together are announced in one post. Each episode is headed by its series and number, with its title and details below.

![A grouped post: 3 new items, Stick S02E01 to S02E03, each with its title, resolution, video codec and audio](/screenshots/discord-group.png)

## Server offline

Sent when Jellyfin stops answering, with the reason in plain words and the time of the next check in each reader's own time zone.

![The server offline post: the error, the next check and notifications paused](/screenshots/discord-offline.png)

## Server online

Sent when Jellyfin answers again, with how long it was gone and the state of each part.

![The server online post: how long the server was down, its status, its address, name and version, the parts and the service](/screenshots/discord-online.png)
