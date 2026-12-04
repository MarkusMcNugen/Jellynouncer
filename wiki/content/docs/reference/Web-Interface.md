---
title: Web Interface
weight: 6
---

Every page of the web interface, on a real library of about 101,000 items, in your theme. The web interface listens on port 1985, or on its HTTPS port when HTTPS is set up ([How To Turn On Sign-In And HTTPS](How-To-Turn-On-Sign-In-And-HTTPS.md)).

## Overview

The items in Jellyfin and how many are synced, the server, the webhooks received and what was announced, the last 24 hours, what was held back, the recent notifications, and the health of each service.

![The Overview page](/screenshots/overview.png)

<details>
<summary><b>The whole Overview</b></summary>

![The whole Overview page, from the Jellyfin server cards to Health and performance](/screenshots/overview-full.png)

</details>

## History

Every notification, newest first, with its kind, its status and how long it took. A row opens the item's detail window.

![The notification History page](/screenshots/history.png)

A movie's detail window, with its artwork, ratings, cast and the notification's details:

![A movie's detail window](/screenshots/movie-window.png)

An episode's detail window:

![An episode's detail window](/screenshots/episode-window.png)

## Templates

The templates, edited in the browser with completion for every variable and filter, and a guide to what a template can use.

![The Templates page](/screenshots/templates.png)

## Logs

The services' logs, filtered by level, service and text, with counts of warnings and errors.

![The Logs page](/screenshots/logs.png)

## Backups

Scheduled and manual backups, with each one's kind and description, and a restore.

![The Backups page](/screenshots/backups.png)

## Configuration

Each tab edits a part of `config.json`; [Configuration Reference](Configuration-Reference.md) describes every setting. A setting an environment variable sets is shown as set by its variable.

### Jellyfin

![The Configuration page's Jellyfin tab](/screenshots/configuration-jellyfin.png)

### Discord

The webhooks, their grouping, and a setting for each Jellyfin library.

![The Configuration page's Discord tab](/screenshots/configuration-discord.png)

### Announcements

The changes that count as an upgrade, resolution names, renames and deletions, and the color of each kind of post.

![The Configuration page's Announcements tab](/screenshots/configuration-announcements.png)

### External services

![The Configuration page's External services tab](/screenshots/configuration-external-services.png)

### Server

![The Configuration page's Server tab](/screenshots/configuration-server.png)

### Web interface

Sign-in, the webhook keys Jellyfin sends, and the accounts. An admin account can change everything; a view-only account can open every page but change nothing, and its fields and buttons are off.

![The Configuration page's Web interface tab](/screenshots/configuration-web-interface.png)

### Database

![The Configuration page's Database tab](/screenshots/configuration-database.png)

### Templates

![The Configuration page's Templates tab](/screenshots/configuration-templates.png)

### HTTPS

![The Configuration page's HTTPS tab](/screenshots/configuration-https.png)
