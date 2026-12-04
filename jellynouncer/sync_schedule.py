"""When the background library sync runs a pass, and of which kind.

A changes pass reads only the items Jellyfin saved since the last complete pass began. A full pass reads every item
and also marks the stored items Jellyfin no longer has; it runs once a day, and whenever no pass has completed yet.
"""
from datetime import datetime
from typing import Optional

FULL = "full"
CHANGES = "changes"


def next_sync_pass(now: datetime, changes_since: Optional[datetime], last_full_check: Optional[datetime],
                   last_pass_ended: Optional[datetime], interval_minutes: int, full_check_hour: int) -> Optional[str]:
    """The kind of pass due at now, a local time with its zone: FULL when no pass has completed yet
    (changes_since is None), or when the hour is full_check_hour or later and no full check has completed on now's
    day; CHANGES when no pass has ended since the service started (last_pass_ended is None) or interval_minutes
    have passed since one did; otherwise None."""
    if changes_since is None:
        return FULL
    full_check_done_today = (last_full_check is not None
                             and last_full_check.astimezone(now.tzinfo).date() >= now.date())
    if now.hour >= full_check_hour and not full_check_done_today:
        return FULL
    if last_pass_ended is None or (now - last_pass_ended).total_seconds() >= interval_minutes * 60:
        return CHANGES
    return None
