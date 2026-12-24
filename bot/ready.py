"""Decides whether a scheduled run has anything to do yet.

Uses only Python's standard library, so GitHub can run it before installing anything.
"""
import json
import os
import sys
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from . import config

OVER = ("FINISHED", "AWARDED", "POSTPONED", "CANCELLED", "SUSPENDED")


def today(now=None):
    """UK time. A run that GitHub starts after midnight still belongs to the evening before."""
    now = now or datetime.now(ZoneInfo(config.TIMEZONE))
    if now.hour < 5:
        now = (now - timedelta(days=1)).replace(hour=23, minute=59)
    return now


def local(match):
    return datetime.fromisoformat(match["utcDate"].replace("Z", "+00:00")).astimezone(ZoneInfo(config.TIMEZONE))


def unfinished(matches, now):
    """Today's matches that are still to be played or in progress."""
    return [m for m in matches if local(m).date() == now.date() and m["status"] not in OVER]


def fetch(now, token):
    url = f"{config.DATA_URL}/competitions/PL/matches?dateFrom={now.date()}&dateTo={now.date() + timedelta(days=1)}"
    with urllib.request.urlopen(urllib.request.Request(url, headers={"X-Auth-Token": token}), timeout=30) as reply:
        return json.load(reply)["matches"]


def decide(now, posts, publishing, token, fetch=fetch):
    """(go, reason)"""
    file = Path(posts) / now.strftime("%Y-%m-%d") / "post.json"
    post = json.loads(file.read_text()) if file.exists() else {}
    if post.get("media_id"):
        return False, "today's post is already published"
    if post.get("scheduled"):
        if post["images"] and publishing:
            return True, "today's slides are built but not published"
        return False, "today is already done"
    if now.hour >= config.LAST_CALL or not token:
        return True, "not waiting any longer" if token else "no football-data.org key, so using news"
    try:
        left = unfinished(fetch(now, token), now)
    except (OSError, ValueError, KeyError) as err:
        return False, f"football-data.org failed ({type(err).__name__}), so trying again later"
    return (False, f"{len(left)} of today's matches not finished") if left else (True, "no matches left today")


if __name__ == "__main__":
    go, reason = decide(today(), "posts", os.environ.get("AUTOPOST") == "on", os.environ.get("FOOTBALL_DATA_TOKEN"))
    print(f"{'Going ahead' if go else 'Nothing to do yet'}: {reason}", file=sys.stderr)
    print(f"go={str(go).lower()}")
