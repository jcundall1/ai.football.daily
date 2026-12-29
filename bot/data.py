"""Results, table and fixtures from football-data.org. No AI involved."""
import os
import sys
import time
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Dict, List, Tuple

import requests

from . import config, tv
from .ready import PLAYED, local, unfinished


@dataclass
class Board:
    """A slide of figures. Matches are (home, middle, away); table rows are (pos, team, played, gd, points)."""
    category: str
    headline: str
    note: str
    rows: List[Tuple[str, ...]]
    ids: List[str]
    channels: List[str] = field(default_factory=list)  # fixtures only: who is showing each match in the UK
    positions: Dict[str, int] = field(default_factory=dict)  # fixtures only: league places, to choose the cover
    days: List[str] = field(default_factory=list)  # results only: the dates the matches were played, such as 2026-12-27

    def played(self):
        """When the matches were played, such as "27 December 2026" or "26 and 27 December 2026"."""
        labels = []
        for this, after in zip(self.days, self.days[1:] + [""]):
            when = date.fromisoformat(this)
            labels.append(f"{when.day}" + ("" if this[:7] == after[:7] else f" {when:%B}") + ("" if this[:4] == after[:4] else f" {when.year}"))
        return " and ".join(labels)


class NotYet(Exception):
    """Raised when a scheduled run should leave the post to a later run."""


class Client:
    """Paces requests using the limits football-data.org sends back with every reply."""
    MAX_WAIT = 90  # the free plan's counter resets every minute; a longer wait means something is wrong

    def __init__(self, sleep=time.sleep):
        self.sleep, self.wait = sleep, 0

    def note_limits(self, reply):
        # The docs say X-RequestsAvailable, but the live API sends X-Requests-Available
        left = reply.headers.get("X-Requests-Available") or reply.headers.get("X-RequestsAvailable")
        reset = reply.headers.get("X-RequestCounter-Reset") or reply.headers.get("Retry-After")
        used_up = reply.status_code == 429 or (left is not None and int(left) <= 0)
        # One extra second, so the counter has definitely reset
        self.wait = (int(reset) if reset else 60) + 1 if used_up else 0

    def get(self, path, **params):
        for _ in range(3):
            if self.wait > self.MAX_WAIT:
                raise ValueError(f"rate limit resets in {self.wait} seconds")
            if self.wait:
                print(f"football-data.org limit reached, waiting {self.wait} seconds", file=sys.stderr)
                self.sleep(self.wait)
            reply = requests.get(f"{config.DATA_URL}/competitions/PL/{path}", params=params, timeout=30,
                                 headers={"X-Auth-Token": os.environ["FOOTBALL_DATA_TOKEN"]})
            self.note_limits(reply)
            if reply.status_code != 429:
                break
        reply.raise_for_status()
        return reply.json()


def day(when):
    return f"{when:%a} {when.day} {when:%b}"


def name(team):
    return team.get("shortName") or team["name"]


def make_boards(matches, standings, used, now):
    boards = []
    table = next((s["table"] for s in standings if s["type"] == "TOTAL"), [])
    matches = sorted(matches, key=lambda m: (m["utcDate"], name(m["homeTeam"])))

    # Yesterday's results are included unless already posted, in case a match ended after the last run
    results = [m for m in matches if m["status"] == "FINISHED" and f"match:{m['id']}" not in used
               and None not in (m["score"]["fullTime"]["home"], m["score"]["fullTime"]["away"])
               and now.date() - timedelta(days=1) <= local(m).date() <= now.date()]  # later ones exist when testing an earlier date
    if results:
        days = list(dict.fromkeys(day(local(m)) for m in results))
        boards.append(Board("Results", "Latest results", " and ".join(days), [
            (name(m["homeTeam"]), f"{m['score']['fullTime']['home']}-{m['score']['fullTime']['away']}",
             name(m["awayTeam"])) for m in results], [f"match:{m['id']}" for m in results],
            days=list(dict.fromkeys(str(local(m).date()) for m in results))))

        # The table only changes when there are results
        if len(table) == 20:
            boards.append(Board("Table", "League table", f"As of {day(now)}", [
                (str(t["position"]), name(t["team"]), str(t["playedGames"]), f"{t['goalDifference']:+d}" if t["goalDifference"] else "0",
                 str(t["points"])) for t in table], []))

    tomorrow = now.date() + timedelta(days=1)
    fixtures = [m for m in matches if m["status"] in ("SCHEDULED", "TIMED") and local(m).date() == tomorrow]
    if fixtures:
        playing = {name(m[side]) for m in fixtures for side in ("homeTeam", "awayTeam")}
        boards.append(Board("Fixtures", f"{local(fixtures[0]):%A}'s fixtures", f"{day(local(fixtures[0]))}, UK times", [
            (name(m["homeTeam"]), f"{local(m):%H:%M}" if m["status"] == "TIMED" else "TBC", name(m["awayTeam"]))
            for m in fixtures], [], [tv.channel(m, matches) for m in fixtures],
            {name(t["team"]): t["position"] for t in table if name(t["team"]) in playing}))
    return boards


def table_problem(client, table):
    """Why the table can't be shown beside the results, or None. It can lag behind them after full time."""
    from . import standings  # here because standings.py uses this file
    try:
        played = [m for m in client.get("matches")["matches"] if m["status"] in PLAYED]
        standings.check(standings.official(table), [standings.as_game(m) for m in played])
    except (standings.NotReady, requests.RequestException, KeyError, TypeError, ValueError) as err:
        return f"{type(err).__name__}: {err}"
    return None


def collect(used, now, scheduled=False):
    """Today's boards, or an empty list if there is no football.

    A scheduled run raises NotYet if a later run could do better. By hand, a failure gives an empty list.
    """
    wait = scheduled and now.hour < config.LAST_CALL
    if not os.environ.get("FOOTBALL_DATA_TOKEN"):
        print("FOOTBALL_DATA_TOKEN is not set", file=sys.stderr)
        return []
    try:
        client = Client()
        matches = client.get("matches", dateFrom=str(now.date() - timedelta(days=3)),
                             dateTo=str(now.date() + timedelta(days=5)))["matches"]  # the whole weekend, for tv.py
        left = unfinished(matches, now)
        if wait and left:
            raise NotYet(f"{len(left)} of today's matches not finished")
        # For an earlier date, today's table is only right if nobody has played since
        played_since = any(m["status"] == "FINISHED" and local(m).date() > now.date() for m in matches)
        standings = [] if played_since else client.get("standings")["standings"]
        boards = make_boards(matches, standings, used, now)
        # football-data.org can briefly send matches without their results. Recording that as a day without football would
        # stop later runs from trying again.
        if scheduled and not boards and (left or not matches):
            raise NotYet("nothing to show yet, but the matches look incomplete")
        problem = table_problem(client, standings) if any(b.category == "Table" for b in boards) else None
        if problem and wait:
            raise NotYet(f"the table isn't ready ({problem})")
        if problem:
            print(f"warning: left out the table ({problem})", file=sys.stderr)
            boards = [b for b in boards if b.category != "Table"]
        return boards
    except (requests.RequestException, KeyError, TypeError, ValueError) as err:
        if scheduled:  # however late it is, as recording an empty day would stop later runs from trying
            raise NotYet(f"football-data.org failed ({type(err).__name__}: {err})")
        print(f"warning: football-data.org failed ({type(err).__name__}: {err})", file=sys.stderr)
        return []
