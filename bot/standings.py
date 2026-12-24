"""Works out the table before and after a set of games, for the table Reel."""
from collections import Counter
from dataclasses import dataclass, replace

from . import clubs
from .data import name
from .ready import PLAYED, local


class NotReady(Exception):
    """The figures don't add up yet, so a later run should try again."""


@dataclass(frozen=True)
class Game:
    id: int
    home: str
    away: str
    goals: tuple  # (home, away)

    def sides(self):
        """(club, goals for, goals against) for each side."""
        a, b = self.goals
        return (self.home, a, b), (self.away, b, a)


@dataclass(frozen=True)
class Row:
    club: str
    played: int
    difference: int
    scored: int
    points: int

    def change(self, goals_for, against, sign=1):
        return replace(self, played=self.played + sign, difference=self.difference + sign * (goals_for - against),
                       scored=self.scored + sign * goals_for, points=self.points + sign * points(goals_for, against))


def points(goals_for, against):
    return 3 if goals_for > against else 1 if goals_for == against else 0


def club(team):
    return clubs.find(name(team)).name


def as_game(match):
    score = match["score"]["fullTime"]
    return Game(match["id"], club(match["homeTeam"]), club(match["awayTeam"]), (score["home"], score["away"]))


def official(standings):
    table = next((s["table"] for s in standings if s["type"] == "TOTAL"), [])
    return [Row(club(t["team"]), t["playedGames"], t["goalDifference"], t["goalsFor"], t["points"]) for t in table]


def without(rows, games):
    """The table as it would be if these games hadn't been played."""
    found = {r.club: r for r in rows}
    for game in games:
        for team, goals_for, against in game.sides():
            found[team] = found[team].change(goals_for, against, -1)
    order = [r.club for r in rows]  # settles teams that are level on everything
    return sorted(found.values(), key=lambda r: (-r.points, -r.difference, -r.scored, order.index(r.club)))


def check(rows, games):
    """The table can lag behind the results after full time. Points aren't compared, as they can be deducted."""
    played, difference, scored = Counter(), Counter(), Counter()
    for game in games:
        for team, goals_for, against in game.sides():
            played[team] += 1
            difference[team] += goals_for - against
            scored[team] += goals_for
    wrong = [r.club for r in rows
             if (r.played, r.difference, r.scored) != (played[r.club], difference[r.club], scored[r.club])]
    if len(rows) != 20 or wrong:
        raise NotReady(f"the table doesn't match the results yet ({', '.join(wrong[:4]) or f'{len(rows)} teams'})")


def before_and_after(matches, standings, chosen, last_day):
    """(games, before, after) from every match of the season, for the chosen match ids up to last_day."""
    matches = sorted((m for m in matches if m["status"] in PLAYED), key=lambda m: (m["utcDate"], name(m["homeTeam"])))
    now = official(standings)
    check(now, [as_game(m) for m in matches])
    later = [as_game(m) for m in matches if local(m).date() > last_day]
    games = [as_game(m) for m in matches if m["id"] in chosen]
    after = without(now, later) if later else now
    return games, without(after, games), after
