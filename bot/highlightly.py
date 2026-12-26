"""Player figures from Highlightly, put into the form that stats.py works with. Nothing else knows how its replies look.

The terms don't allow passing the data on, so replies are never saved: only the running totals made from them are (see
players.py).
"""
import os
import time

import requests

from . import clubs, stats

NAME, KEY = "Highlightly", "HIGHLIGHTLY_KEY"
URL = "https://soccer.highlightly.net"
SEARCH_PAGES = 8  # the search also returns competitions with similar names


class Client(stats.Source):
    KEEP = 2  # requests to leave unused, as going over the limit could affect the account

    def __init__(self, sleep=time.sleep):
        self.sleep, self.left = sleep, None

    def get(self, path, **params):
        if self.left is not None and self.left <= self.KEEP:
            raise stats.OutOfRequests("today's Highlightly requests are used up")
        reply = requests.get(f"{URL}/{path}", params=params, timeout=30,
                             headers={"x-rapidapi-key": os.environ[KEY]})
        if reply.status_code == 429:
            raise stats.OutOfRequests("Highlightly says there have been too many requests")
        reply.raise_for_status()
        left = reply.headers.get("x-ratelimit-requests-remaining")
        self.left = int(left) if left else None
        self.sleep(1)
        return reply.json()

    def games(self, season):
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

    def lines(self, id):
        return [stats.Line(str(player["id"]), stats.familiar(player["name"], player.get("fullName")), club(team["team"]),
                           (player.get("statistics") or {}).get("goalsScored") or 0,
                           (player.get("statistics") or {}).get("assists") or 0,
                           player.get("minutesPlayed") or 0, player.get("position") == "Goalkeeper")
                for team in self.get(f"box-score/{id}") for player in team["players"]]

    def goals(self, id):
        def key(value):
            return str(value) if value else None
        return [stats.Goal(club(e["team"]), e["type"] == "Own Goal", key(e.get("playerId")), e.get("player"),
                           key(e.get("assistingPlayerId")), e.get("assist"))
                for e in self.get(f"events/{id}") if e["type"] in ("Goal", "Penalty", "Own Goal")]


def club(team):
    return clubs.find(team["name"]).name
