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
NEWS, TALK = "news", "talk"  # folders in posts/<date>/ for that day's news post and talking point, in posting order
INJURED = "injured.json"  # in posts/: important players who were out when the bot began following injuries
COUNTS = "player-totals.json"  # in posts/: everyone's totals, the matches counted in them and the Reels still to post
PLAYER_REELS = "players-*.json"  # in posts/<date>/: one for each player Reel published that day
OFF = ("POSTPONED", "CANCELLED", "SUSPENDED")
OVER = PLAYED + OFF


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


def already(folder, publishing):
    """(go, reason) if today's post has been dealt with, or None if it's still to do."""
    file = Path(folder) / "post.json"
    post = json.loads(file.read_text()) if file.exists() else {}
    if post.get("media_id"):
        return False, "today's post is already published"
    if post.get("scheduled"):
        if post["images"] and publishing:
            return True, "today's slides are built but not published"
        return False, "today is already done"
    return None


def decide_news(now, posts, publishing):
    """(go, reason)"""
    if not publishing:  # writing the news costs money
        return False, "AUTOPOST is not on"
    files = [Path(posts) / now.strftime("%Y-%m-%d") / kind / "post.json" for kind in (NEWS, TALK)]
    found = [json.loads(file.read_text()) for file in files if file.exists()]
    if any(post["scheduled"] and post["images"] and not post["media_id"] for post in found):
        return True, "a post is built but not published"
    if any(post["scheduled"] or post["media_id"] for post in found):
        return False, "today is already done"
    return True, "no news post yet today"


def decide(now, posts, publishing, token, fetch=fetch):
    """(go, reason)"""
    done = already(Path(posts) / now.strftime("%Y-%m-%d"), publishing)
    if done:
        return done
    if not token:
        return False, "no football-data.org key"
    if now.hour >= config.LAST_CALL:
        return True, "not waiting any longer"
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


def gameweek(match):
    return match.get("matchday") or 0


def gameweek_over(matches, day):
    """The last gameweek with nothing left to play by the end of `day`, or 0. Games put back to a later date don't hold it up."""
    over = 0
    for number in {gameweek(m) for m in matches} - {0}:
        games = [m for m in matches if gameweek(m) == number]
        played = [m for m in games if m["status"] in PLAYED and local(m).date() <= day]
        if 2 * len(played) <= len(games):  # not started, or only a game that was brought forward
            continue
        soon = max(local(m).date() for m in played) + timedelta(days=7)
        if not any(m not in played and m["status"] not in OFF and local(m).date() <= soon for m in games):
            over = max(over, number)
    return over


def uncounted(matches, games, day, last):
    """Matches played up to `day`, in gameweeks up to `last`, that aren't in the saved totals. Oldest first."""
    found = [m for m in matches if m["status"] in PLAYED and local(m).date() <= day and gameweek(m) <= last and m["id"] not in games]
    return sorted(found, key=lambda m: (m["utcDate"], m["id"]))


def reels_left(matches, saved, day):
    """The player Reels still to post for the last gameweek. None once the next one starts, as they'd be out of date."""
    left = (saved.get("latest") or {}).get("todo", [])
    begun = any(gameweek(m) > saved["gameweek"] and m["status"] not in OFF
                and date.fromisoformat(saved["date"]) < local(m).date() <= day for m in matches)
    return [] if begun else left


def reels_due(matches, saved, day, posts):
    """The player Reels that may go out now, first one next. One a day, unless the next gameweek starts before tomorrow's
    could: then the rest follow on the same day, one per run."""
    left = reels_left(matches, saved, day)
    last_chance = not reels_left(matches, saved, day + timedelta(days=1))
    return [] if any((Path(posts) / str(day)).glob(PLAYER_REELS)) and not last_chance else left


def decide_players(now, posts, publishing, token, fetch=fetch):
    """(go, reason)"""
    if not publishing or not token:
        return False, "AUTOPLAYERS is not on" if token else "no football-data.org key"
    day, file = reel_day(now), Path(posts) / COUNTS
    saved = json.loads(file.read_text()) if file.exists() else {}
    if not saved.get("complete"):
        return True, "still counting earlier matches"
    try:
        matches = fetch(now, token, back=None)
    except (OSError, ValueError, KeyError) as err:
        return False, f"football-data.org failed ({type(err).__name__}), so trying again later"
    over, due = gameweek_over(matches, day), reels_due(matches, saved, day, posts)
    if over > saved["gameweek"]:
        return True, f"gameweek {over} is over"
    return bool(due), f"{len(due)} Reels due for gameweek {saved['gameweek']}"


if __name__ == "__main__":
    key = os.environ.get("FOOTBALL_DATA_TOKEN")
    clock = datetime.now(ZoneInfo(config.TIMEZONE))
    if sys.argv[1:] == ["reel"]:
        go, reason = decide_reel(clock, "posts", os.environ.get("AUTOREEL") == "on", key)
    elif sys.argv[1:] == ["players"]:
        go, reason = decide_players(clock, "posts", os.environ.get("AUTOPLAYERS") == "on", key)
    elif sys.argv[1:] == ["news"]:
        go, reason = decide_news(today(), "posts", os.environ.get("AUTOPOST") == "on")
    else:
        go, reason = decide(today(), "posts", os.environ.get("AUTOPOST") == "on", key)
    print(f"{'Going ahead' if go else 'Nothing to do yet'}: {reason}", file=sys.stderr)
    print(f"go={str(go).lower()}")
