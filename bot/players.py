"""The player Reel, and slides to go with it: this week's goals, assists and clean sheets, and who they moved up.

Runs once a week. The data service only gives totals for today, so each run saves them to compare with next time:
`python -m bot.players build`, then `publish`. `check` shows what the data plan includes.
"""
import argparse
import json
import os
import shutil
import sys
from collections import Counter
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

import requests

from . import cards, clubs, config, data, gameweek, instagram, ready, standings, video
from .cards import font, text_fit
from .standings import NotReady
from .video import H, INK, LEFT, RIGHT, TOP, W, WHITE, ease, shirt, smooth

SLIDES = "gameweek.json"  # the record of the slides
LIMIT = 500  # players to ask for; more than ever score in a season


@dataclass(frozen=True)
class Entry:
    name: str
    club: str
    before: int
    added: int
    detail: str  # under the name
    game: str  # shown instead while something is being added
    guessed: bool = False  # the earlier total isn't known

    @property
    def total(self):
        return self.before + self.added


@dataclass(frozen=True)
class Board:
    title: str
    old: list
    new: list


def leaders(entries, count, want=10, most=12):
    """The top ten. Players level on a total stay together: up to 12 rows, or that whole group is left out."""
    ranked = sorted((e for e in entries if count(e) > 0), key=lambda e: -count(e))
    if len(ranked) <= want:
        return ranked
    last = count(ranked[want - 1])
    tied = [e for e in ranked if count(e) >= last]
    return tied if len(tied) <= most else [e for e in ranked if count(e) > last]


def make_board(title, entries):
    """None if there are too few leaders to be worth showing."""
    # Sorted by the old totals first, so players who end up level keep their order
    entries = sorted(entries, key=lambda e: (-e.before, e.name))
    old, new = leaders(entries, lambda e: e.before), leaders(entries, lambda e: e.total)
    unknown = [e.name for e in new if e.guessed]
    if unknown:
        raise NotReady(f"no earlier total for {', '.join(unknown)}, as the data plan returns too few players")
    return Board(title, old, new) if min(len(old), len(new)) >= 3 else None


def read_scorers(reply, matches):
    """Today's totals, in the form they are saved."""
    players = {}
    for item in reply["scorers"]:
        key = str(item["player"]["id"])
        _, _, goals, assists = players.get(key, ("", "", 0, 0))  # in case a transfer lists someone under both clubs
        players[key] = (item["player"]["name"], standings.club(item["team"]),
                        goals + (item.get("goals") or 0), assists + (item.get("assists") or 0))
    goals = sum(sum(standings.as_game(m).goals) for m in matches if m["status"] in ready.PLAYED)
    return {
        # Own goals aren't listed, but a bigger gap means the data plan cut the list short
        "all": sum(p[2] for p in players.values()) >= 0.9 * goals,
        # A list of scorers only would miss anyone with assists but no goals, so assists couldn't be ranked
        "assists": any(p[3] and not p[2] for p in players.values()),
        "players": players,
    }


def season_of(matches):
    return next((m["season"]["id"] for m in matches if m.get("season")), None)


def goals_by_club(games):
    count = Counter()
    for game in games:
        for club, goals_for, _ in game.sides():
            count[club] += goals_for
    return count


def compare(matches, now, saved, day):
    """({title: entries}, matches) for everything played after the saved totals, up to `day`."""
    since = date.fromisoformat(saved["date"])
    if saved["season"] != season_of(matches):  # a new season, so everyone started from nothing
        saved = {"all": True, "assists": True, "players": {}}
    played = sorted((m for m in matches if m["status"] in ready.PLAYED), key=lambda m: m["utcDate"])
    earlier = [standings.as_game(m) for m in played if ready.local(m).date() <= since]
    recent = [m for m in played if since < ready.local(m).date() <= day]
    games = [standings.as_game(m) for m in recent]

    scored, results = goals_by_club(games), {}
    for game in games:
        for club in (game.home, game.away):
            results.setdefault(club, []).append("{} {}-{} {}".format(game.home, *game.goals, game.away))

    def latest(club):
        found = results.get(club, [])
        return found[0] if len(found) == 1 else f"{club}, {len(found)} games"

    def total(players):
        return sum(p[2] for p in players.values())
    gained = total(now["players"]) - total(saved["players"])
    # Own goals aren't in the list, so it never quite matches the scores
    if gained < (0.75 * sum(scored.values()) if now["all"] and saved["all"] else 1):
        raise NotReady("the scorers list doesn't include the latest games yet")

    def entries(column):
        for key, player in now["players"].items():
            name, club, value = player[0], player[1], player[column]
            before = saved["players"].get(key)
            # Totals are sometimes corrected, so nobody is shown gaining more than their club scored
            most = sum(scored[c] for c in {club, before[1] if before else club})
            added = max(0, min(value - (before[column] if before else 0), most))
            yield Entry(name, club, value - added, added, club, latest(club), before is None and not saved["all"])

    def clean_sheets():
        kept = [Counter(club for g in part for club, _, against in g.sides() if against == 0) for part in (earlier, games)]
        count = Counter(club for g in earlier + games for club in (g.home, g.away))
        for club in count:
            yield Entry(club, club, kept[0][club], kept[1][club], f"{count[club]} games", latest(club))

    lists = {"Most goals": list(entries(2))}
    if now["assists"] and saved["assists"]:
        lists["Most assists"] = list(entries(3))
    # By club, because the data doesn't say which goalkeeper played
    lists["Clean sheets"] = list(clean_sheets())
    return lists, recent


def make_boards(lists):
    return [b for b in (make_board(title, entries) for title, entries in lists.items()) if b]


class PlayerReel(video.Video):
    BEFORE, READ, MOVING, HOLD, NEW_NAMES = 1.6, 3.2, 1.1, 2.0, 1.2

    def __init__(self, boards, date_label, period="this week's games"):
        self.boards, self.date_label, self.period = boards, date_label, period
        self.starts = [0]
        for board in boards:
            joined = any(e not in board.old for e in board.new)
            self.starts.append(self.starts[-1] + self.BEFORE + self.READ + self.MOVING + self.HOLD
                               + (self.NEW_NAMES if joined else 0))
        self.end_at = self.starts[-1]
        self.length = self.end_at + self.ENDING
        self.cover = self.BEFORE + self.READ + self.MOVING + 1
        self.LAST_WORDS = (("Goals, assists", "and clean", "sheets.") if any(b.title == "Most assists" for b in boards)
                           else ("Goals and", "clean sheets,", "every week."))

    def table(self, image, draw, t):
        number = max(n for n, start in enumerate(self.starts[:-1]) if t >= start)
        board, t = self.boards[number], t - self.starts[number]
        move_at = self.BEFORE + self.READ
        moved, settled = smooth((t - move_at) / self.MOVING), t >= move_at + self.MOVING
        old, new = {e: n for n, e in enumerate(board.old)}, {e: n for n, e in enumerate(board.new)}

        text_fit(draw, (LEFT, TOP + 45), board.title, "Black", 104, RIGHT - LEFT, WHITE, "lm")
        note = f"Before {self.period}" if t < self.BEFORE else (
            f"{self.period[0].upper()}{self.period[1:]} added" if t < move_at else f"After {self.period}")
        draw.text((LEFT, TOP + 128), note, font=font("Medium", 44), fill=WHITE, anchor="lm")

        top = TOP + 175
        step = min(118, (1510 - top) / max(len(old), len(new)))
        best = board.new[0].total

        def climbed(entry):
            return old[entry] - new[entry] if entry in old and entry in new else 0
        leaving, joining = [e for e in old if e not in new], [e for e in new if e not in old]
        # Climbers pass in front of the others, and new names in front of everyone
        for entry in leaving + sorted((e for e in old if e in new), key=climbed) + joining:
            across, arrow = 0, None
            if entry in joining:
                if t < move_at:
                    continue
                start = H + step * joining.index(entry)
                y = start + (top + step * new[entry] - start) * moved
            elif entry in leaving:
                y, across = top + step * old[entry], round((W - LEFT) * smooth((t - move_at) / (self.MOVING * 0.6)))
                if across >= W - LEFT:
                    continue
            else:
                y = top + step * (old[entry] + (new[entry] - old[entry]) * moved)
            adding = entry.added > 0 and self.BEFORE <= t < move_at - 0.1
            climbing = climbed(entry) > 0 and t >= move_at - 0.1
            self.row(image, draw, entry, y, step - 11, across, best, since=t - self.BEFORE - 0.2,
                     lit=adding or climbing or entry in joining, game=adding or entry in joining,
                     new=entry in joining, arrow=climbing and settled, room=climbed(entry) > 0)
            if settled:
                place = 1 + sum(e.total > entry.total for e in new)
                level = "=" if sum(e.total == entry.total for e in new) > 1 else ""
                draw.text((LEFT + 80, y + (step - 11) / 2), f"{level}{place}", font=font("Medium", 42), fill=WHITE, anchor="rm")

    def row(self, image, draw, entry, y, tall, across, best, since, lit, game, new, arrow, room):
        left, right, mid, colour = LEFT + 96 + across, RIGHT + across, y + tall / 2, INK if lit else WHITE
        count = entry.total if since >= 0 else entry.before
        draw.rounded_rectangle((left, y, right, y + tall), 16, fill=WHITE if lit else config.PITCH[0])
        if not lit:
            draw.rounded_rectangle((left, y, max(left + 32, left + (right - left) * count / best), y + tall), 16, fill=INK)
        size = round(tall - 12)
        small = shirt(clubs.find(entry.club).home, size)
        image.paste(small, (left + 10, round(mid - size / 2)), small)

        x, lower = left + 116, mid + 2 + tall / 4
        text_fit(draw, (x, mid - 18), entry.name, "Black", 42, right - x - (190 if game or room else 100), colour, "lm")
        if new:
            wide = draw.textlength("NEW", font=font("Black", 26))
            draw.rounded_rectangle((x, mid + 9, x + wide + 20, mid + tall / 2 - 5), 8, fill=INK)
            draw.text((x + 10 + wide / 2, lower), "NEW", font=font("Black", 26), fill=WHITE, anchor="mm")
            x += wide + 32
        text_fit(draw, (x, lower), entry.game if game else entry.detail, "Medium", 30, right - x - 190, colour, "lm")

        if game and since >= 0:  # the new total jumps in size inside a green box
            wide = draw.textlength(str(count), font=font("Black", 62))
            draw.rounded_rectangle((right - 38 - wide, y + 8, right - 14, y + tall - 8), 12, fill=config.PITCH[0])
            grown = round(62 * (1 + 0.3 * (1 - ease(since / 0.35))))
            draw.text((right - 26 - wide / 2, mid), str(count), font=font("Black", grown), fill=WHITE, anchor="mm")
            draw.text((right - 56 - wide, mid), f"+{entry.added}", font=font("Black", 44), fill=INK, anchor="rm")
        else:
            draw.text((right - 26, mid), str(count), font=font("Black", 62), fill=colour, anchor="rm")
        if arrow:
            x = right - 140
            draw.polygon([(x - 17, mid + 12), (x + 17, mid + 12), (x, mid - 16)], fill=colour)


def make_caption(reel):
    """The first line must differ every week: it's how a re-run recognises a Reel that already went out."""
    names = {"Most goals": "goals", "Most assists": "assists", "Clean sheets": "clean sheets"}
    kinds = [names[b.title] for b in reel.boards]
    lines = [f"Premier League {', '.join(kinds[:-1])}{' and ' if kinds[1:] else ''}{kinds[-1]}, {reel.date_label}", ""]
    for board, kind in zip(reel.boards, kinds):
        first = [e for e in board.new if e.total == board.new[0].total]
        who = " and ".join(e.name for e in first) if len(first) < 3 else f"{len(first)} level"
        lines.append(f"Most {kind}: {who} ({first[0].total})")
        joined = [e.name for e in board.new if e not in board.old]
        if joined:
            lines.append(f"New to the list: {', '.join(joined)}")
    found = dict.fromkeys(e.club for places in zip(*(b.new for b in reel.boards)) for e in places)
    tags = config.HASHTAGS + [clubs.TAGS[c] for c in found if c in clubs.TAGS]
    return "\n".join(lines + ["", "Who will finish top?", "", " ".join(tags[:config.MAX_HASHTAGS])])


def check(args):
    """Says what the data plan includes, without building anything."""
    client = data.Client()
    now = read_scorers(client.get("scorers", limit=LIMIT), client.get("matches")["matches"])
    top = sorted(now["players"].values(), key=lambda p: -p[2])[:3]
    print(f"Players returned: {len(now['players'])}{'' if now['all'] else ' (cut short)'}")
    print("Top scorers:", ", ".join(f"{name} {goals}" for name, _, goals, _ in top))
    creators = sorted(now["players"].values(), key=lambda p: -p[3])[:3]
    print("Assists:", ", ".join(f"{name} {assists}" for name, _, _, assists in creators) if now["assists"]
          else "missing, or only given for players who have also scored, so that list will be left out")
    # If this gives lower totals, earlier weeks can be looked up and wouldn't need saving
    past = client.get("scorers", limit=3, matchday=5)["scorers"]
    print("Asked for matchday 5 only:", ", ".join(f"{p['player']['name']} {p['goals']}" for p in past))


def build(args):
    folder, day = Path(args.out), ready.reel_day()
    # Never publish what an earlier build left behind
    for old in ("players.json", "players.mp4", SLIDES, ready.COUNTS):
        (folder / old).unlink(missing_ok=True)
    client = data.Client()
    matches = client.get("matches")["matches"]  # the whole season
    if any(ready.local(m).date() > day and m["status"] not in ("SCHEDULED", "TIMED", "POSTPONED", "CANCELLED") for m in matches):
        raise NotReady("a match has started today, so the totals are changing. Run it on a morning")
    now = read_scorers(client.get("scorers", limit=LIMIT), matches)
    totals = json.dumps({"date": str(day), "season": season_of(matches), **now}, ensure_ascii=False)
    file = Path(args.posts) / ready.COUNTS
    if not file.exists():
        folder.mkdir(parents=True, exist_ok=True)
        (folder / ready.COUNTS).write_text(totals)
        print(f"No earlier totals to compare with. Publishing will save today's {len(now['players'])} players, for the next Reel")
        return
    saved = json.loads(file.read_text())
    waiting = ready.games_since(matches, saved["date"], day)
    if waiting < config.PLAYERS_MIN_GAMES:
        print(f"{waiting} games since the last totals, so there is no player Reel")
        return
    lists, recent = compare(matches, now, saved, day)
    build_reel(lists, recent, saved, day, folder)
    build_slides(lists, recent, day, folder)
    (folder / ready.COUNTS).write_text(totals)


def build_reel(lists, recent, saved, day, folder):
    boards = make_boards(lists)
    if not any(b.title != "Clean sheets" for b in boards):
        raise NotReady("there are too few leaders to show")
    this_week = date.fromisoformat(saved["date"]) >= day - timedelta(days=7)
    reel = PlayerReel(boards, f"{day.day} {day:%B %Y}", "this week's games" if this_week else "the latest games")
    folder.mkdir(parents=True, exist_ok=True)
    reel.save(folder / "players.mp4")
    (folder / "players.json").write_text(json.dumps({
        "date": str(day), "caption": make_caption(reel), "games": [m["id"] for m in recent],
        "cover": round(reel.cover * 1000), "media_id": None}, indent=2, ensure_ascii=False))
    print(f"Built a {reel.length:.0f}-second Reel: {', '.join(b.title for b in boards)}")


def build_slides(lists, recent, day, folder):
    """Saved as posts/<date>/gameweek/ inside `folder`, ready to be copied into the repository."""
    try:
        found = gameweek.added(lists, goals_by_club(map(standings.as_game, recent)))
    except NotReady as reason:  # the Reel only needs the leaders, so it can still go out
        print(f"No slides this week: {reason}")
        return
    note = gameweek.period(recent)
    place = Path("posts") / str(day) / "gameweek"
    names = gameweek.render(found, note, folder / place)
    (folder / SLIDES).write_text(json.dumps({
        "date": str(day), "caption": gameweek.make_caption(found, note),
        "images": [str(place / n) for n in names] + [cards.FOLLOW], "media_id": None}, indent=2, ensure_ascii=False))
    print(f"Built {len(names)} slides: {', '.join(gameweek.TITLES[title] for title in found)}")


def publish_slides(args):
    file = Path(args.out) / SLIDES
    if not file.exists():
        return
    post = json.loads(file.read_text())
    kept = Path(args.posts) / post["date"] / SLIDES
    if kept.exists():
        print("Slides already published")
        return
    if not args.image_base:
        raise instagram.InstagramError("--image-base is needed, as Instagram fetches the slides from the web")
    urls = [f"{args.image_base.rstrip('/')}/{name}" for name in post["images"]]
    post["media_id"] = instagram.Instagram(os.environ["INSTAGRAM_TOKEN"]).publish(urls, post["caption"], ai=False)
    kept.parent.mkdir(parents=True, exist_ok=True)
    kept.write_text(json.dumps(post, indent=2, ensure_ascii=False))
    print(f"Published slides {post['media_id']}")


def publish(args):
    video.publish(args.out, args.posts, "players.json", "players.mp4")
    publish_slides(args)
    totals = Path(args.out) / ready.COUNTS
    if totals.exists():  # only once everything is out, so nothing is skipped if that failed
        Path(args.posts).mkdir(parents=True, exist_ok=True)
        shutil.copy(totals, Path(args.posts) / ready.COUNTS)
        print("Saved today's totals for next time")


def main():
    parser = argparse.ArgumentParser(prog="bot.players")
    parser.add_argument("command", choices=("check", "build", "publish"))
    parser.add_argument("--out", default="build", help="where the video goes; never committed")
    parser.add_argument("--posts", default="posts", help="where published Reels and the last totals are kept")
    parser.add_argument("--image-base", help="public URL of the repository's files, to publish the slides from")
    args = parser.parse_args()
    if args.command == "publish":
        return publish(args)
    try:
        {"check": check, "build": build}[args.command](args)
    except (NotReady, requests.RequestException, KeyError, TypeError, ValueError) as err:
        # Nothing is left to publish. A scheduled run tries again later; a manual one should show the failure.
        sys.exit(f"No player Reel yet: {type(err).__name__}: {err}")


if __name__ == "__main__":
    try:
        main()
    except instagram.InstagramError as err:
        sys.exit(f"Instagram error: {err}")
