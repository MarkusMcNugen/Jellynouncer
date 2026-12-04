---
title: Replacements And Deletions
weight: 3
---

When a file in the library is replaced with a copy under another name, Jellyfin reports two events: the old item deleted, and a new item added under a new id. Jellynouncer turns that pair into one upgrade post, or into none, and announces a deletion only when nothing replaced the item.

Two items are in the same slot when they have the same kind, name, series, season, episode and year. These rules apply while Recognize replaced files is on, `notifications.filter_deletes`, the default.

## The 30-second hold

An Item Deleted is held for 30 seconds. An Item Added in that time for an item in the same slot and the same folder is the replacement:

- With the same content it is a rename or a move, and nothing is announced, while Do not announce renamed or moved files is on, `notifications.filter_renames`, the default.
- Otherwise it is compared with the deleted copy, and announced as an upgrade when a watched change improved ([How A Notification Is Decided](How-A-Notification-Is-Decided.md#item-added)).

When a library sync stored the new item before the deletion arrived, the stored item in the same slot and folder counts as the replacement too.

## After the hold

A deletion that nothing replaced marks the item deleted, and its post waits for Announce a deletion after (minutes), 60 by default, `notifications.deletion_wait_minutes`. In that time:

- The item coming back under its own id drops the post.
- The item coming back under a new id, with the same kind, name, series, season, episode and content, as a rename or a move out of the library and back gives, drops the post, and the item is not announced as new either.
- A new item in the same slot and folder is still the replacement: the post is dropped, and the new item is compared with the old one as above.

When the time is up, the deletion is announced in red, with the removed file's name ([Discord Posts](Discord-Posts.md#a-deletion)). With the wait at 0 it is announced right after the hold.

With Recognize replaced files off, a deletion is announced at once, and no replacement is recognized.

## Kept items

A deleted item stays in the library database for 7 days, `database.deleted_item_retention_days`, so it is recognized when it comes back, and is then removed. Kept items are not counted on the Overview. The Overview counts the deletions and renames that were not announced under Not announced.
