---
title: How To Back Up And Restore
weight: 11
---

Jellynouncer backs itself up every night by default: its settings, its databases and the message templates. The Backups page makes backups when you want them and restores from any of them.

![The Backups page](/screenshots/backups.png)

## Set the schedule

On the Backups page's **Settings** tab:

| Setting | Default |
|---|---|
| **Make backups on a schedule** | on |
| **How often**: Never, Every hour, Every day or Every week | Every day |
| **Time of day**, for a daily backup, in the container's time zone | 02:00 |
| **Delete backups older than (days)** | 30 |
| **Keep at most (backups)** | 10 |
| **Compress backups**, as `.tar.gz` archives | on |
| **What a backup includes**: Settings (config.json), Databases, Message templates, HTTPS certificates, Log files | the first three |

The three newest backups are always kept, whatever their age. Choose **Save backup settings**; they apply at once.

On the first start of a new version, Jellynouncer also backs up what these settings include before it opens a database, listed as **Before an upgrade**.

## Make a backup now

On the **Status** tab, enter a description if you like, such as "before changing the templates", and choose **Make a backup now**. **Check that backups work** writes a settings-only backup and deletes it again.

The **Backups** tab lists every backup with its description, its kind (Scheduled, Made from this page, Before an upgrade, Before a restore), when it was made and its size.

Backups are kept in `/app/data/backups`, in the container's data folder. They are on the same disk as what they back up, so copy the ones you want to keep somewhere else.

## Restore

1. On the **Backups** tab, choose **Restore** beside a backup, or pick it under **Backup to restore** on the **Restore** tab.
2. Under **What to restore**, tick the parts to put back.
3. Choose **Restore this backup**.

Before anything is replaced, a backup of the current state is made, listed as **Before a restore**, so a restore can be undone by restoring that one. The databases are written into the live database files while the services run; the settings, templates, certificates and logs get the backup's files written over theirs, and files the backup does not have are kept.
