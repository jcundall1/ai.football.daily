"""Which UK broadcaster is showing a match live, worked out from the league's TV contracts.

The Premier League's deals for 2025/26 to 2028/29 (premierleague.com/en/news/3807882) fix who has each slot:
- Every match is live except those in the Saturday 3pm closed period.
- TNT Sports: Saturday 12:30, and every match in the 4th and 5th midweek rounds.
- Sky Sports: the rest, including the first three midweek rounds and the final day.
In a weekend with no Saturday 12:30 match, TNT Sports picks a match from another slot. The contracts can't tell us
which, so nothing is claimed for that weekend until the match is added to TNT_PICKS.
"""
from datetime import date, time, timedelta

from . import clubs
from .ready import local

SKY, TNT, NONE = "Sky Sports", "TNT Sports", "Not live on TV"

# Update these every summer. Any day in the week of each full midweek round:
SKY_MIDWEEK = [date(2026, 12, 2), date(2026, 12, 30), date(2027, 1, 6)]
TNT_MIDWEEK = [date(2027, 2, 10), date(2027, 3, 3)]
# TNT's choice in weekends without a Saturday 12:30 match, from the published listings: (home, away)
TNT_PICKS = {("Crystal Palace", "Man United"), ("Brighton", "Man City")}


def teams(match):
    return tuple(clubs.find(match[side].get("shortName") or match[side]["name"]).name for side in ("homeTeam", "awayTeam"))


def weekend(day):
    """The Friday that starts a Friday-to-Monday weekend, or None from Tuesday to Thursday."""
    since_friday = (day.weekday() - 4) % 7
    return day - timedelta(days=since_friday) if since_friday <= 3 else None


def is_tnt(match):
    when = local(match)
    return (when.weekday() == 5 and when.time() == time(12, 30)) or teams(match) in TNT_PICKS


def channel(match, matches):
    """The broadcaster, NONE, or "" if it isn't certain. `matches` must include the rest of that weekend."""
    if match["status"] != "TIMED":
        return ""  # kick-off not confirmed
    when = local(match)
    if when.weekday() == 5 and time(14, 45) <= when.time() <= time(17, 15):
        return NONE
    start = weekend(when.date())
    if start is None:
        week = when.date().isocalendar()[:2]
        for name, rounds in ((SKY, SKY_MIDWEEK), (TNT, TNT_MIDWEEK)):
            if week in [day.isocalendar()[:2] for day in rounds]:
                return name
        return ""  # a rearranged match
    if is_tnt(match):
        return TNT
    return SKY if any(is_tnt(m) for m in matches if weekend(local(m).date()) == start) else ""
