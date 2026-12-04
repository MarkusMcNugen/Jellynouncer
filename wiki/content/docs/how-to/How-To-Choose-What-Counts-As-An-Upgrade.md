---
title: How To Choose What Counts As An Upgrade
weight: 7
---

When a better copy of an item you already have arrives, Jellynouncer announces it as an upgrade and lists what changed. The Configuration page's Announcements tab decides which changes count, how resolutions are named, how deletions are handled, and the color of each kind of post.

![The Configuration page's Announcements tab](/screenshots/configuration-announcements.png)

## Watched changes

Under **Upgrades**, each ticked change makes an upgrade post:

| Change | On by default | Compares |
|---|---|---|
| Resolution | yes | the resolution Jellyfin names from the width and height, so a copy that only crops the picture differently is not a change |
| Video codec | yes | the video codec |
| Audio codec | yes | the audio codec |
| Audio channels | yes | the number of audio channels |
| HDR | yes | the video range: SDR, HDR10, Dolby Vision and so on |
| File size | no | the file size, when it changes by more than 10 % |
| Subtitles | no | the subtitle tracks; off by default, since a subtitle download would announce the item again |

A copy whose resolution, audio channels or HDR got worse is stored without a post, and other changes for the worse are left out of an upgrade's list. Save, and the next webhook uses the choice.

![An upgrade post: Mufasa: The Lion King, resolution upgraded from 1080p to 4K, with its new size and ratings](/screenshots/discord-upgrade.png)

## Resolution names

**Names above 1080p** chooses how posts, upgrade lists and the template variable `item.resolution` name the larger resolutions: **As Jellyfin names them: 4K, 8K**, the default, or **By height: 2160p, 4320p**. Either way the name comes from the width and height, as Jellyfin's does, so a widescreen 1920x800 film is 1080p.

## Renames, moves and deletions

- **Do not announce renamed or moved files**: a file replaced by one with the same content is not announced.
- **Recognize replaced files**: a deletion is held for 30 seconds, and an addition of the same title in that time is the file being replaced, compared with the old copy as an upgrade.
- **Announce a deletion after (minutes)**, 60 by default: a deleted item is announced only once it has stayed gone this long, so one that comes back is never announced; 0 announces it right after the 30-second check.
- **File shown in a deletion post**: **Its file name**, the default, **Its full path on the server**, or **Nothing**.

[Replacements And Deletions](Replacements-And-Deletions.md) explains how a replacement is told from a deletion.

## Message colors

Under **Message colors**, each kind of post has the color of the stripe beside it: New item, Resolution upgrade, Video codec upgrade, Audio upgrade, HDR upgrade, External ID change and Deletion. An upgrade takes the color of the first change in its list, and one whose changes are only file size or subtitles takes the resolution upgrade's.
