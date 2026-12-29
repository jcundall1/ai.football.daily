"""Who scored, assisted and kept a clean sheet in each match, whichever service the figures come from.

Every match is checked against its final score from football-data.org before it is used. A service has a module of its
own, named in config.STATS_SOURCE, with:
- NAME, and KEY: the environment variable that holds its key
- Client: a Source that fills in games, lines and goals
"""
import importlib
import os
from collections import Counter
from dataclasses import dataclass
from typing import Optional

from . import config
from .standings import NotReady

FULL_GAME = 60  # minutes a goalkeeper must play to be given the clean sheet

# Full names that can't be shortened to the usual one by rule. Add to this if a slide shows a name nobody uses.
KNOWN = {
    "Addji Keaninkin Marc-Israel Guéhi": "Marc Guéhi", "Alexander Chuka Iwobi": "Alex Iwobi", "Alisson Becker": "Alisson",
    "Alysson Edward": "Alysson",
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


@dataclass
class Line:
    """One player in one match. Clubs are named as in clubs.py."""
    id: str
    name: str
    club: str
    goals: int = 0
    assists: int = 0
    minutes: int = 0
    keeper: bool = False


@dataclass
class Goal:
    club: str
    own: bool = False
    scorer_id: Optional[str] = None
    scorer: Optional[str] = None
    assist_id: Optional[str] = None
    assist: Optional[str] = None


class Source:
    """What every service must be able to answer, and the rules that apply to all of them."""

    def games(self, season):
        """{(home, away): id} for the Premier League matches that have finished. Each pairing is played once a season."""
        raise NotImplementedError

    def lines(self, id):
        """A Line for each player in the match."""
        raise NotImplementedError

    def goals(self, id):
        """A Goal for each one in the match. Only asked for when the lines don't add up to the score."""
        raise NotImplementedError

    def players(self, id, game):
        """{player id: [name, club, goals, assists, clean sheets]} for everyone with any of them."""
        lines, found = self.lines(id), {}
        if {line.club for line in lines} != {game.home, game.away}:
            raise Mismatch("no player figures")
        for side, _, against in game.sides():
            team = [line for line in lines if line.club == side]
            if not any(line.keeper and line.minutes for line in team):
                raise Mismatch(f"no goalkeeper for {side}")
            for line in team:
                kept = line.keeper and against == 0 and line.minutes >= FULL_GAME
                if line.goals or line.assists or kept:
                    found[line.id] = [line.name, side, line.goals, line.assists, int(kept)]
        if not fits(found, game) or sum(r[2] for r in found.values()) != sum(game.goals):
            self.settle(id, game, found)
        return {key: row for key, row in found.items() if any(row[2:])}

    def settle(self, id, game, found):
        """The goals don't add up to the score. Own goals can explain it; if not, the list of goals is used instead."""
        goals = self.goals(id)
        own = sum(goal.own for goal in goals)
        if len(goals) != sum(game.goals):
            raise Mismatch(f"{len(goals)} goals listed, but the score has {sum(game.goals)}")
        if fits(found, game) and sum(r[2] for r in found.values()) + own == sum(game.goals):
            return
        for row in found.values():
            row[2] = row[3] = 0
        for goal in goals:
            if goal.own:
                continue
            for column, key, who in ((2, goal.scorer_id, goal.scorer), (3, goal.assist_id, goal.assist)):
                if who and not key or column == 2 and not who:
                    raise Mismatch("a goal has no scorer, or a player has no id")
                if who:
                    found.setdefault(key, [who, goal.club, 0, 0, 0])[column] += 1
        if not fits(found, game):
            raise Mismatch("the scorers don't fit the score")


def service():
    """The module for the service in use."""
    return importlib.import_module(f".{config.STATS_SOURCE}", __package__)


def source():
    """The service in use, ready to be asked."""
    if not os.environ.get(service().KEY):
        raise NotReady(f"{service().KEY} is not set")
    return service().Client()


def familiar(short, full=None):
    """What supporters call a player. Services often give only "R. Cherki" and the full "Mathis Rayan Cherki"."""
    short, full = " ".join(short.split()), " ".join((full or "").split())  # some come with double spaces
    if full in KNOWN or short in KNOWN:
        return KNOWN.get(full) or KNOWN[short]
    initial, _, surname = short.partition(" ")
    if "." not in initial or not surname or not full:
        return short
    first = next((word for word in full.split() if word[0] == initial[0]), full.split()[0])
    name = full if first == surname else f"{first} {surname}"
    return KNOWN.get(name, name)


def fits(found, game):
    """Nobody's club has more goals or assists than it scored."""
    goals, assists = Counter(), Counter()
    for _, side, scored, made, _ in found.values():
        goals[side] += scored
        assists[side] += made
    return all(max(goals[side], assists[side]) <= goals_for for side, goals_for, _ in game.sides())
