---
title: How A Notification Is Decided
weight: 1
---

Every post starts as an event from Jellyfin: a webhook from the Webhook plugin, a library event, or an item a library sync finds. This page follows an event from its arrival to a post, or to no post.

## A webhook arrives

1. While Require a webhook key from Jellyfin is on, a webhook without a valid webhook key is refused with 401.
2. A webhook whose notification type is neither Item Added nor Item Deleted, such as a playback, is ignored. A webhook without a type is handled as Item Added.

The webhook service answers each webhook with what it did; [Web API Reference](Web-API-Reference.md#post-webhook) lists the answers.

## Item Added

1. Jellynouncer reads the item from Jellyfin, which holds more about it than the webhook carries.
2. **An item it has not stored** is new, unless it replaces an item whose deletion is still waiting, in the same slot and folder, or is a deleted item it still keeps, back under a new id with the same content. Those two are handled as [Replacements And Deletions](Replacements-And-Deletions.md) describes. Any other new item is announced as new.
3. **An item it has stored** is compared with the stored copy on the watched changes: resolution, video codec, audio codec, audio channels and HDR by default ([How To Choose What Counts As An Upgrade](How-To-Choose-What-Counts-As-An-Upgrade.md)). When a watched change improved, it is announced as an upgrade that lists the changes. When the resolution, the audio channels or the HDR got worse, or nothing watched changed, the stored copy is updated without a post.

## Item Deleted

With Recognize replaced files on, the default, a deletion is held for 30 seconds, so a file being replaced is not announced as deleted. A deletion nothing replaces is announced once the item has stayed gone for an hour by default. [Replacements And Deletions](Replacements-And-Deletions.md) has the details.

## Books, audiobooks and music videos

The Webhook plugin never sends these kinds. Jellyfin's library events report them as they arrive, and every library sync after the first finds new ones. Each is handled as an Item Added, and an item that one source is already announcing is left to it, so each is announced once.

## The post

1. The post goes to the webhook for the item's kind: Movies, TV Shows or Music, or General for any other kind and for a kind whose webhook is off. A library routed to another webhook sends its items there, and a library set to Do not announce posts nothing; its items are counted under Not announced on the Overview.
2. With grouping on, the webhook collects new and upgraded items for its delay and sends them together ([How To Group Notifications](How-To-Group-Notifications.md)). Deletions are sent one by one.
3. The template for the post renders it. A template that fails falls back to the shipped one ([Templates And The Sandbox](Templates-And-The-Sandbox.md)).
4. The post joins the Discord queue, which waits as long as Discord asks when it rate-limits a webhook, and retries a failed send up to 3 times.
5. The post is recorded on the History page, as sent or failed.

## What a library sync does not announce

A library sync stores what it finds without announcing it, apart from new books, audiobooks and music videos. A restart or a missed webhook therefore never sends a burst of old items to a channel; [The Library Sync](The-Library-Sync.md) explains the passes.
