"""Decides whether a scheduled run has anything to do yet.

Uses only Python's standard library, so GitHub can run it before installing anything.
"""
import json
import os
import sys
import urllib.request
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from . import config

PLAYED = ("FINISHED", "AWARDED")
COUNTS = "player-totals.json"  # in posts/: everyone's totals, and the matches counted in them
OVER = PLAYED + ("POSTPONED", "CANCELLED", "SUSPENDED")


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


def fetch(now, token, back=0):
    """Matches from `back` days ago to tomorrow, or the whole season if `back` is None."""
    url = f"{config.DATA_URL}/competitions/PL/matches"
    if back is not None:
        url += f"?dateFrom={now.date() - timedelta(days=back)}&dateTo={now.date() + timedelta(days=1)}"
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


def reel_day(now=None):
    """The table Reel goes out the morning after, so it covers yesterday."""
    return (now or datetime.now(ZoneInfo(config.TIMEZONE))).date() - timedelta(days=1)


def shown(posts):
    """Matches that a published table Reel has already covered."""
    return {game for file in Path(posts).glob("*/reel.json") for game in json.loads(file.read_text())["games"]}


def new_games(matches, day, already):
    """Ids of games from the three days up to `day` that no Reel has shown. None if nobody played on `day` itself."""
    played = [(local(m).date(), m["id"]) for m in matches if m["status"] in PLAYED]
    if day not in (when for when, _ in played):
        return []
    return [id for when, id in played if day - timedelta(days=2) <= when <= day and id not in already]


def decide_reel(now, posts, publishing, token, fetch=fetch):
    """(go, reason)"""
    if not publishing or not token:
        return False, "AUTOREEL is not on" if token else "no football-data.org key"
    day = reel_day(now)
    if (Path(posts) / str(day) / "reel.json").exists():
        return False, "this Reel is already published"
    try:
        matches = fetch(now - timedelta(days=1), token, back=2)
    except (OSError, ValueError, KeyError) as err:
        return False, f"football-data.org failed ({type(err).__name__}), so trying again later"
    count = len(new_games(matches, day, shown(posts)))
    return count >= config.REEL_MIN_GAMES, f"{count} new games"


def uncounted(matches, games, day):
    """Matches played up to `day` that aren't in the saved totals, oldest first."""
    found = [m for m in matches if m["status"] in PLAYED and local(m).date() <= day and m["id"] not in games]
    return sorted(found, key=lambda m: (m["utcDate"], m["id"]))


def decide_players(now, posts, publishing, token, fetch=fetch):
    """(go, reason)"""
    if not publishing or not token:
        return False, "AUTOPLAYERS is not on" if token else "no football-data.org key"
    file = Path(posts) / COUNTS
    saved = json.loads(file.read_text()) if file.exists() else {}
    if not saved.get("complete"):
        return True, "still counting earlier matches"
    try:
        matches = fetch(now, token, back=None)
    except (OSError, ValueError, KeyError) as err:
        return False, f"football-data.org failed ({type(err).__name__}), so trying again later"
    count = len(uncounted(matches, saved["games"], reel_day(now)))
    return count >= config.PLAYERS_MIN_GAMES, f"{count} games since the last player Reel"


if __name__ == "__main__":
    key = os.environ.get("FOOTBALL_DATA_TOKEN")
    clock = datetime.now(ZoneInfo(config.TIMEZONE))
    if sys.argv[1:] == ["reel"]:
        go, reason = decide_reel(clock, "posts", os.environ.get("AUTOREEL") == "on", key)
    elif sys.argv[1:] == ["players"]:
        go, reason = decide_players(clock, "posts", os.environ.get("AUTOPLAYERS") == "on", key)
    else:
        go, reason = decide(today(), "posts", os.environ.get("AUTOPOST") == "on", key)
    print(f"{'Going ahead' if go else 'Nothing to do yet'}: {reason}", file=sys.stderr)
    print(f"go={str(go).lower()}")
