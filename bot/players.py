"""The player Reels: goals, assists and clean sheets after each gameweek, and who they moved up. One goes out a day,
the first with slides of everyone who gained something.

Totals are added up match by match and saved, so each match is only looked up once: `python -m bot.players catchup`
counts the matches so far, then `build` and `publish` run after each gameweek.
"""
import argparse
import json
import os
import shutil
import sys
from collections import Counter
from dataclasses import dataclass, replace
from datetime import date, timedelta
from pathlib import Path

import requests

from . import cards, clubs, config, data, gameweek, instagram, ready, standings, stats, video
from .cards import font, text_fit
from .standings import NotReady
from .video import H, INK, LEFT, RIGHT, TOP, W, WHITE, ease, shirt, smooth

SLIDES = "gameweek.json"  # the record of the slides
COLUMNS = {"Most goals": 2, "Most assists": 3, "Clean sheets": 4}  # in a saved player: name, club, then these
GAINED = {"Most goals": "Goals scored", "Most assists": "Assists made", "Clean sheets": "Goalkeepers' clean sheets"}
QUESTION = {"Most goals": "Who'll be top scorer?", "Most assists": "Who'll make the most?", "Clean sheets": "Which keeper will finish top?"}
LAST_WORDS = {"Most goals": "Top scorers", "Most assists": "Most assists", "Clean sheets": "Top keepers"}
BOTH_NAMES = {"João Pedro", "Igor Jesus"}  # known by both names, so never shortened to the second
MAX_PROBLEMS = 5  # stop counting after this many matches with wrong figures, as something bigger is probably wrong


@dataclass(frozen=True)
class Entry:
    name: str
    club: str
    before: int
    added: int
    detail: str  # under the name
    game: str  # shown instead while something is being added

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
    return Board(title, old, new) if min(len(old), len(new)) >= 3 else None


def season_of(matches):
    return next((m["season"]["id"] for m in matches if m.get("season")), None)


def goals_by_club(games):
    count = Counter()
    for game in games:
        for club, goals_for, _ in game.sides():
            count[club] += goals_for
    return count


def load(posts, matches):
    """The saved totals, or empty ones if there are none for this season. Player ids differ between services, so totals
    from another service can't be added to: every match is counted again."""
    service = stats.service().NAME
    file = Path(posts) / ready.COUNTS
    saved = json.loads(file.read_text()) if file.exists() else {}
    used = saved.get("source", "Highlightly")  # not recorded at first, when there was only one
    if not saved or saved["season"] != season_of(matches) or used != service:
        saved = {"source": service, "date": None, "season": season_of(matches), "complete": False, "gameweek": 0,
                 "games": [], "players": {}}
    # Names are tidied again, so that a correction also reaches players who were counted before it
    players = {key: [stats.familiar(name), *rest] for key, (name, *rest) in saved["players"].items()}
    return {**saved, "source": service, "players": players}


def add(players, more):
    """Adds one set of player figures to another. A player who has moved is shown at the latest club."""
    for key, (name, club, *figures) in more.items():
        _, _, *earlier = players.get(key, (name, club, 0, 0, 0))
        players[key] = [name, club, *(a + b for a, b in zip(earlier, figures))]


def count(wanted, matches, done):
    """Looks up each wanted match, calling done(match, players) for each. Returns what went wrong, if anything."""
    if not wanted:
        return []
    source, problems = stats.source(), []
    try:
        ids = source.games(min(m["utcDate"] for m in matches)[:4])
        for match in wanted:
            game, name = standings.as_game(match), f"match {match['id']}"
            try:
                if (game.home, game.away) not in ids:
                    raise stats.Mismatch("not listed as finished")
                done(match, source.players(ids[game.home, game.away], game))
            except stats.Mismatch as err:
                if match["id"] in config.SKIP_PLAYER_FIGURES:
                    print(f"Counting {game.home} v {game.away} ({name}) without player figures: {err}")
                    done(match, {})
                    continue
                problems.append(f"{game.home} v {game.away} ({name}): {err}")
                if len(problems) >= MAX_PROBLEMS:
                    break
    except stats.OutOfRequests as err:
        problems.append(str(err))
    except requests.RequestException as err:  # what has been counted so far is still worth saving
        problems.append(f"{stats.service().NAME} failed ({type(err).__name__}: {err})")
    return problems


def compare(saved, gained, recent):
    """{title: entries} from the saved totals and what players gained in the recent matches."""
    results = {}
    for game in map(standings.as_game, recent):
        for club in (game.home, game.away):
            results.setdefault(club, []).append("{} {}-{} {}".format(game.home, *game.goals, game.away))

    def latest(club):
        found = results.get(club, [])
        return found[0] if len(found) == 1 else f"{club}, {len(found)} games"

    def entry(key, title, column):
        name, club = (gained.get(key) or saved["players"][key])[:2]
        before, added = (group[key][column] if key in group else 0 for group in (saved["players"], gained))
        detail = f"Goalkeeper, {club}" if title == "Clean sheets" else club
        return Entry(name, club, before, added, detail, latest(club))
    everyone = sorted({*saved["players"], *gained})
    return {title: [entry(key, title, column) for key in everyone] for title, column in COLUMNS.items()}


def question(title, leaders, count):
    """About the leader, if there is only one."""
    level = sum(count(e) == count(leaders[0]) for e in leaders)
    return f"Who can catch {leaders[0].name}?" if level == 1 else QUESTION[title]


def surname(name):
    return name if name in BOTH_NAMES else name.split(" ", 1)[-1]


class PlayerReel(video.Video):
    # Seconds: old totals; what each player gained; new totals; changing places; the new order; more if there are new names
    BEFORE, GAINED, READ, MOVING, HOLD, NEW_NAMES = 2.4, 1.8, 2.6, 1.1, 2.0, 1.2

    def __init__(self, board, date_label, before, after):
        """`before` and `after` are gameweek numbers."""
        self.board, self.date_label, self.weeks = board, date_label, (before, after)
        joined = any(e not in board.old for e in board.new)
        self.end_at = self.BEFORE + self.GAINED + self.READ + self.MOVING + self.HOLD + (self.NEW_NAMES if joined else 0)
        self.length = self.end_at + self.ENDING
        self.cover = self.BEFORE + self.GAINED + self.READ + self.MOVING + 1
        self.LAST_WORDS = (LAST_WORDS[board.title], "after every", "gameweek.")

    def words(self, t, move_at):
        """(title, line under it)"""
        title, (before, after) = self.board.title, self.weeks
        if t < self.BEFORE:
            leaders = [replace(e, name=surname(e.name)) for e in self.board.old]
            return question(title, leaders, lambda e: e.before), f"{title} at the end of gameweek {before}"
        if t < move_at:
            return title, f"{GAINED[title]} {'this gameweek' if after == before + 1 else f'since gameweek {before}'}"
        return title, f"{'Goalkeepers at' if title == 'Clean sheets' else 'At'} the end of gameweek {after}"

    def table(self, image, draw, t):
        board, move_at = self.board, self.BEFORE + self.GAINED + self.READ
        moved, settled = smooth((t - move_at) / self.MOVING), t >= move_at + self.MOVING
        old, new = {e: n for n, e in enumerate(board.old)}, {e: n for n, e in enumerate(board.new)}

        title, note = self.words(t, move_at)
        text_fit(draw, (LEFT, TOP + 45), title, "Black", 104 if title == board.title else 64, RIGHT - LEFT, WHITE, "lm")
        text_fit(draw, (LEFT, TOP + 128), note, "Medium", 44, RIGHT - LEFT, WHITE, "lm")

        top = TOP + 175
        step = min(118, (1510 - top) / max(len(old), len(new)))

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
            self.row(image, draw, entry, y, step - 11, across, since=t - self.BEFORE - self.GAINED,
                     lit=adding or climbing or entry in joining, game=adding or entry in joining,
                     new=entry in joining, arrow=climbing and settled, room=climbed(entry) > 0)
            if settled:
                place = 1 + sum(e.total > entry.total for e in new)
                level = "=" if sum(e.total == entry.total for e in new) > 1 else ""
                draw.text((LEFT + 80, y + (step - 11) / 2), f"{level}{place}", font=font("Medium", 42), fill=WHITE, anchor="rm")

    def row(self, image, draw, entry, y, tall, across, since, lit, game, new, arrow, room):
        left, right, mid, colour = LEFT + 96 + across, RIGHT + across, y + tall / 2, INK if lit else WHITE
        count = entry.total if since >= 0 else entry.before
        if lit:
            draw.rounded_rectangle((left, y, right, y + tall), 16, fill=WHITE)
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

        if game:  # what was gained shows beside the old total first, so both can be read before it changes
            wide = draw.textlength(str(entry.total), font=font("Black", 62))
            draw.text((right - 56 - wide, mid), f"+{entry.added}", font=font("Black", 44), fill=INK, anchor="rm")
        if game and since >= 0:  # the new total jumps in size inside a green box
            draw.rounded_rectangle((right - 38 - wide, y + 8, right - 14, y + tall - 8), 12, fill=config.PITCH[0])
            grown = round(62 * (1 + 0.3 * (1 - ease(since / 0.35))))
            draw.text((right - 26 - wide / 2, mid), str(count), font=font("Black", grown), fill=WHITE, anchor="mm")
        else:
            draw.text((right - 26, mid), str(count), font=font("Black", 62), fill=colour, anchor="rm")
        if arrow:
            x = right - 140
            draw.polygon([(x - 17, mid + 12), (x + 17, mid + 12), (x, mid - 16)], fill=colour)


def make_caption(reel):
    """The first line must be the same whenever it's built, but differ from every other Reel: a re-run uses it to
    recognise one that already went out."""
    title, new = reel.board.title, reel.board.new
    kind = {"Most goals": "top scorers", "Most assists": "most assists", "Clean sheets": "goalkeepers with the most clean sheets"}[title]
    first = [e for e in new if e.total == new[0].total]
    who = " and ".join(e.name for e in first) if len(first) < 3 else f"{len(first)} players level"
    lines = [f"Premier League {kind} at the end of gameweek {reel.weeks[1]}", "", f"{title}: {who} ({first[0].total})"]
    joined = [e.name for e in new if e not in reel.board.old]
    if joined:
        lines.append(f"New to the list: {', '.join(joined)}")
    tags = config.HASHTAGS + [clubs.TAGS[c] for c in dict.fromkeys(e.club for e in new) if c in clubs.TAGS]
    return "\n".join(lines + ["", question(title, new, lambda e: e.total), "", " ".join(tags[:config.MAX_HASHTAGS])])


def season_matches():
    return data.Client().get("matches")["matches"]


def catch_up(args, matches, day, file):
    """Counts every gameweek before the latest one, so the first Reel can show that one. Can take a few days."""
    saved, over = load(args.posts, matches), ready.gameweek_over(matches, day)
    started = any(m["status"] in ready.PLAYED and ready.local(m).date() <= day and ready.gameweek(m) == over + 1 for m in matches)
    last = over if started else max(over - 1, 0)

    def waiting():
        return ready.uncounted(matches, saved["games"], day, last)
    wanted = waiting()
    file.parent.mkdir(parents=True, exist_ok=True)

    def save():
        file.write_text(json.dumps(saved, ensure_ascii=False))

    def done(match, players):
        add(saved["players"], players)
        saved["games"].append(match["id"])
        save()  # every time, so a run that is stopped loses nothing
    problems = count(wanted, matches, done)
    left = len(waiting())
    saved.update(date=str(day), gameweek=last, complete=not left)
    save()
    print(f"Counted {len(saved['games'])} matches, {left} still to do up to gameweek {last}")
    for problem in problems:
        print(f"- {problem}")
    for title, column in COLUMNS.items():
        top = sorted(saved["players"].values(), key=lambda p: -p[column])[:5]
        print(f"{title} so far: {', '.join(f'{p[0]} {p[column]}' for p in top)}")


def catchup(args):
    matches, day = season_matches(), ready.reel_day()
    if load(args.posts, matches)["complete"]:
        print("Already up to date. New matches are counted after each gameweek")
        return
    catch_up(args, matches, day, Path(args.posts) / ready.COUNTS)


def build(args):
    folder, day = Path(args.out), ready.reel_day()
    # Never publish what an earlier build left behind
    for old in [*folder.glob(ready.PLAYER_REELS), *(folder / name for name in ("players.mp4", SLIDES, ready.COUNTS))]:
        old.unlink(missing_ok=True)
    matches = season_matches()
    saved = load(args.posts, matches)
    if not saved["complete"]:
        return catch_up(args, matches, day, folder / ready.COUNTS)
    over = ready.gameweek_over(matches, day)
    finished = over > saved["gameweek"]
    if finished:
        recent, gained = ready.uncounted(matches, saved["games"], day, over), {}
        problems = count(recent, matches, lambda match, players: add(gained, players))
        if problems:  # everyone must be right, so one bad match holds up the whole gameweek
            raise NotReady("; ".join(problems))
        games = [m["id"] for m in recent]
        add(saved["players"], gained)
        # Kept so that the other Reels can be made on the days after without looking anything up again
        saved["latest"] = {"after": saved["gameweek"], "gained": gained, "games": games, "todo": list(COLUMNS)}
        saved.update(date=str(day), gameweek=over, games=saved["games"] + games)
    elif not ready.reels_due(matches, saved, day, args.posts):
        print(f"No gameweek has finished since gameweek {saved['gameweek']}, and none of its Reels are due now")
        return

    latest = saved["latest"]
    recent = [m for m in matches if m["id"] in latest["games"]]
    lists = compare({"players": take_away(saved["players"], latest["gained"])}, latest["gained"], recent)
    folder.mkdir(parents=True, exist_ok=True)
    build_reel(lists, saved, day, folder)
    if finished:
        build_slides(lists, recent, day, folder)
    (folder / ready.COUNTS).write_text(json.dumps(saved, ensure_ascii=False))


def take_away(players, gained):
    """The totals as they were before these gains."""
    return {key: [*row[:2], *(a - b for a, b in zip(row[2:], gained[key][2:]))] if key in gained else row
            for key, row in players.items()}


def build_reel(lists, saved, day, folder):
    """Makes the next Reel of the gameweek and crosses it off, along with any before it that can't be shown."""
    latest = saved["latest"]
    while latest["todo"]:
        board = make_board(latest["todo"][0], lists[latest["todo"].pop(0)])
        if board:
            break
    else:
        print("No Reel today: too few players were on the lists before these matches to show who moved")
        return
    reel = PlayerReel(board, f"{day.day} {day:%B %Y}", latest["after"], saved["gameweek"])
    reel.save(folder / "players.mp4")
    record = ready.PLAYER_REELS.replace("*", board.title.lower().replace(" ", "-"))  # its own, as two can share a day
    (folder / record).write_text(json.dumps({
        "date": str(day), "caption": make_caption(reel), "games": latest["games"],
        "cover": round(reel.cover * 1000), "media_id": None}, indent=2, ensure_ascii=False))
    print(f"Built a {reel.length:.0f}-second Reel: {board.title}. Still to come: {', '.join(latest['todo']) or 'none'}")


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
    for record in Path(args.out).glob(ready.PLAYER_REELS):  # one at most
        video.publish(args.out, args.posts, record.name, "players.mp4")
    publish_slides(args)
    totals = Path(args.out) / ready.COUNTS
    if totals.exists():  # only once everything is out, so nothing is skipped if that failed
        Path(args.posts).mkdir(parents=True, exist_ok=True)
        shutil.copy(totals, Path(args.posts) / ready.COUNTS)
        print("Saved today's totals for next time")


def main():
    parser = argparse.ArgumentParser(prog="bot.players")
    parser.add_argument("command", choices=("catchup", "build", "publish"))
    parser.add_argument("--out", default="build", help="where the video goes; never committed")
    parser.add_argument("--posts", default="posts", help="where published Reels and the last totals are kept")
    parser.add_argument("--image-base", help="public URL of the repository's files, to publish the slides from")
    args = parser.parse_args()
    if args.command == "publish":
        return publish(args)
    try:
        {"catchup": catchup, "build": build}[args.command](args)
    except (NotReady, requests.RequestException, KeyError, TypeError, ValueError) as err:
        # Nothing is left to publish. A scheduled run tries again later; a manual one should show the failure.
        sys.exit(f"No player Reel yet: {type(err).__name__}: {err}")


if __name__ == "__main__":
    try:
        main()
    except instagram.InstagramError as err:
        sys.exit(f"Instagram error: {err}")
