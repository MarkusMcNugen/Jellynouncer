---
title: Jellynouncer Wiki
toc: false
---

<p align="center">
  <img src="images/jellynouncer.png" alt="Jellynouncer logo" width="128" />
</p>

Jellynouncer announces new and upgraded media from your Jellyfin library in Discord: a new movie, episode or album, a better copy of one you already have (1080p to 4K, SDR to HDR, stereo to surround), or a deletion, with its ratings and artwork, posted to the channel for its kind or its library. It runs as one Docker container beside Jellyfin, with a web interface for its settings, templates, notification history, logs and backups.

![The web interface's Overview page: the items in Jellyfin and how many are synced, the server, the webhooks received and what was announced, and the last 24 hours](/screenshots/overview.png)

{{< cards >}}
  {{< card link="docs/tutorials/" title="Tutorials" subtitle="Run the container, connect Jellyfin and Discord, and see the first post." icon="academic-cap" >}}
  {{< card link="docs/how-to/" title="How-to" subtitle="One task per page: channels, grouping, ratings, templates, sign-in, backups, troubleshooting." icon="cog" >}}
  {{< card link="docs/explanation/" title="Explanation" subtitle="How a notification is decided, the library sync, replacements, ratings and the template sandbox." icon="book-open" >}}
  {{< card link="docs/reference/" title="Reference" subtitle="Every setting, environment variable, template variable and API endpoint, and every post and page." icon="document-text" >}}
{{< /cards >}}

## Quick links

- **New here?** [Getting Started](Getting-Started.md) takes you from `docker compose up` to the first post in Discord.
- **Want to see the posts?** [Discord Posts](Discord-Posts.md) shows each kind of post, in light and dark.
- **Looking for a setting?** [Configuration Reference](Configuration-Reference.md) lists every one, with its default and its environment variable.
- **Changing what a post says?** [How To Change What A Post Shows](How-To-Change-What-A-Post-Shows.md), then [Template Reference](Template-Reference.md) for every variable.
- **Something not posting?** [How To Troubleshoot](How-To-Troubleshoot.md).
