"""Who scored, assisted and kept a clean sheet in each match, from Highlightly.

Every match is checked against its final score from football-data.org before it is used. The terms don't allow passing
the data on, so replies are never saved: only the running totals made from them are (see players.py).
"""
import os
import time
from collections import Counter

import requests

from . import clubs, config

SEARCH_PAGES = 8  # the search also returns competitions with similar names
FULL_GAME = 60  # minutes a goalkeeper must play to be given the clean sheet

# Full names that can't be shortened to the usual one by rule. Add to this if a slide shows a name nobody uses.
KNOWN = {
    "Addji Keaninkin Marc-Israel Guéhi": "Marc Guéhi", "Alexander Chuka Iwobi": "Alex Iwobi", "Alisson Becker": "Alisson",
    "Andrew Henry Robertson": "Andy Robertson", "Benjamin James Chilwell": "Ben Chilwell",
    "Benjamin Sorba William Thomas": "Sorba Thomas", "Benjamin Thomas Davies": "Ben Davies",
    "Benjamin William White": "Ben White", "Chukwunonso Tristan Madueke": "Noni Madueke",
    "Damián Emiliano Martínez Romero": "Emiliano Martínez", "Daniel Muñoz Mejía": "Daniel Muñoz",
    "Diego Alexander Gómez Amarilla": "Diego Gómez", "Dominic Ayodele Solanke-Mitchell": "Dominic Solanke",
    "Edward Keddar Nketiah": "Eddie Nketiah", "Emiliano Buendía Stati": "Emiliano Buendía", "Enzo Jérémy Le Fée": "Enzo Le Fée",
    "Ezri Konsa Ngoyo": "Ezri Konsa", "Issahaku Abdul Fatawu": "Abdul Fatawu", "Jan Paul van Hecke": "Jan Paul van Hecke",
    "Jefferson Andrés Lerma Solís": "Jefferson Lerma", "Joseph George Willock": "Joe Willock",
    "Joseph Paul Gelhardt": "Joe Gelhardt", "José María Andrés Baixauli": "Chema Andrés",
    "Julio César Enciso Espínola": "Julio Enciso", "Jørgen Strand Larsen": "Jørgen Strand Larsen",
    "Kouassi Ryan Sessegnon": "Ryan Sessegnon", "Mathis Rayan Cherki": "Rayan Cherki", "Maxim De Cuyper": "Maxim De Cuyper",
    "Mouhamadou Habib Diarra": "Habib Diarra", "Nilson David Angulo Ramírez": "Nilson Angulo",
    "Oliver Robert McBurnie": "Oli McBurnie", "Oluwasemilogo Adesewo Ibidapo Ajayi": "Semi Ajayi",
    "Philip Walter Foden": "Phil Foden", "Solomon Brandon Michael Clarke Thomas-Asante": "Brandon Thomas-Asante",
}


class OutOfRequests(Exception):
    """The daily allowance is used up."""


class Mismatch(Exception):
    """The figures for a match are missing or don't fit its score."""


class Client:
    KEEP = 2  # requests to leave unused, as going over the limit could affect the account

    def __init__(self, sleep=time.sleep):
        self.sleep, self.left = sleep, None

    def get(self, path, **params):
        if self.left is not None and self.left <= self.KEEP:
            raise OutOfRequests("today's Highlightly requests are used up")
        reply = requests.get(f"{config.STATS_URL}/{path}", params=params, timeout=30,
                             headers={"x-rapidapi-key": os.environ["HIGHLIGHTLY_KEY"]})
        if reply.status_code == 429:
            raise OutOfRequests("Highlightly says there have been too many requests")
        reply.raise_for_status()
        left = reply.headers.get("x-ratelimit-requests-remaining")
        self.left = int(left) if left else None
        self.sleep(1)
        return reply.json()

    def games(self, season):
        """{(home, away): id} for the Premier League matches that have finished. Each pairing is played once a season."""
        found, read = {}, 0
        for _ in range(SEARCH_PAGES):
            reply = self.get("matches", leagueName="Premier League", countryName="England", season=season, limit=100, offset=read)
            read += len(reply["data"])
            for match in reply["data"]:
                if match["league"]["name"] == "Premier League" and match["state"]["description"] == "Finished":
                    found[club(match["homeTeam"]), club(match["awayTeam"])] = match["id"]
            if not reply["data"] or read >= reply["pagination"]["totalCount"]:
                return found
        raise ValueError("Highlightly's list of matches is longer than expected")

    def players(self, id, game):
        """{player id: [name, club, goals, assists, clean sheets]} for everyone with any of them."""
        teams = {club(t["team"]): t["players"] for t in self.get(f"box-score/{id}")}
        if set(teams) != {game.home, game.away}:
            raise Mismatch("no player figures")
        found = {}
        for side, goals_for, against in game.sides():
            keepers = [p for p in teams[side] if p.get("position") == "Goalkeeper" and p.get("minutesPlayed")]
            if not keepers:
                raise Mismatch(f"no goalkeeper for {side}")
            for player in teams[side]:
                stats = player.get("statistics") or {}
                kept = player in keepers and against == 0 and player["minutesPlayed"] >= FULL_GAME
                row = [name(player), side, stats.get("goalsScored") or 0, stats.get("assists") or 0, int(kept)]
                if any(row[2:]):
                    found[str(player["id"])] = row
        if not fits(found, game) or sum(r[2] for r in found.values()) != sum(game.goals):
            self.settle(id, game, found)
        return {key: row for key, row in found.items() if any(row[2:])}

    def settle(self, id, game, found):
        """The goals don't add up to the score. Own goals can explain it; if not, the list of goals is used instead."""
        events = [e for e in self.get(f"events/{id}") if e["type"] in ("Goal", "Penalty", "Own Goal")]
        own = sum(e["type"] == "Own Goal" for e in events)
        if len(events) != sum(game.goals):
            raise Mismatch(f"{len(events)} goals listed, but the score has {sum(game.goals)}")
        if fits(found, game) and sum(r[2] for r in found.values()) + own == sum(game.goals):
            return
        for row in found.values():
            row[2] = row[3] = 0
        for event in events:
            if event["type"] == "Own Goal":
                continue
            for column, key, who in ((2, event.get("playerId"), event.get("player")),
                                     (3, event.get("assistingPlayerId"), event.get("assist"))):
                if who and not key or column == 2 and not who:
                    raise Mismatch("a goal has no scorer, or a player has no id")
                if who:
                    found.setdefault(str(key), [who, club(event["team"]), 0, 0, 0])[column] += 1
        if not fits(found, game):
            raise Mismatch("the scorers don't fit the score")


def club(team):
    return clubs.find(team["name"]).name


def name(player):
    """What supporters call a player. Highlightly often gives only "R. Cherki" and the full "Mathis Rayan Cherki"."""
    short, full = player["name"], player.get("fullName") or ""
    if full in KNOWN or short in KNOWN:
        return KNOWN.get(full) or KNOWN[short]
    initial, _, surname = short.partition(" ")
    if "." not in initial or not surname or not full:
        return short
    first = next((word for word in full.split() if word[0] == initial[0]), full.split()[0])
    return full if first == surname else f"{first} {surname}"


def fits(found, game):
    """Nobody's club has more goals or assists than it scored."""
    goals, assists = Counter(), Counter()
    for _, side, scored, made, _ in found.values():
        goals[side] += scored
        assists[side] += made
    return all(max(goals[side], assists[side]) <= goals_for for side, goals_for, _ in game.sides())
