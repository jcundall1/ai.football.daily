"""The table Reel: adds the latest games to the league table one at a time, then moves the teams.

Runs the morning after a matchday, separately from the daily carousel: `python -m bot.reel build`, then `publish`.
"""
import argparse
import json
import multiprocessing
import os
import subprocess
import sys
from datetime import datetime
from functools import lru_cache
from pathlib import Path

import requests
from PIL import Image, ImageDraw

from . import cards, clubs, config, data, instagram, ready, standings
from .cards import font, text_fit

SIZE = W, H = 1080, 1920
FPS = 30
LEFT, RIGHT = 60, 950  # clear of Instagram's buttons on the right
CENTRE = (LEFT + RIGHT) // 2
TOP, FOOT = 250, 1555  # clear of its header and caption
FIRST_ROW, STEP = TOP + 160, 54
PLAYED, DIFFERENCE, POINTS = 660, 790, RIGHT - 14  # right-hand edge of each column
WHITE, INK = config.WHITE, config.INK


def ease(t):
    return 1 - (1 - max(0, min(1, t))) ** 3


def smooth(t):
    t = max(0, min(1, t))
    return t * t * (3 - 2 * t)


@lru_cache(maxsize=None)
def pitch():
    image = Image.new("RGB", SIZE)
    draw = ImageDraw.Draw(image)
    for n in range(12):
        draw.rectangle((0, n * 160, W, n * 160 + 160), fill=config.PITCH[n % 2])
    draw.line((0, H // 2, W, H // 2), fill=config.LINES, width=5)
    draw.ellipse((W // 2 - 300, H // 2 - 300, W // 2 + 300, H // 2 + 300), outline=config.LINES, width=5)
    return image


@lru_cache(maxsize=None)
def shirt(kit, size):
    return cards.picture(f"kits/{clubs.file_name(kit)}.png").resize((size, size), Image.LANCZOS)


class TableReel:
    """Draws any moment of the Reel. Times are in seconds."""
    INTRO, MOVING, HOLD, ENDING = 0.9, 1.6, 2.6, 2.4

    def __init__(self, games, before, after, date_label):
        self.games, self.before, self.after, self.date_label = games, before, after, date_label
        self.each = min(2.2, 15 / len(games))
        self.land = self.each * 0.4  # the score shows first, then its points go on
        self.move_at = self.INTRO + self.each * len(games) + 0.5
        self.settle_at = self.move_at + self.MOVING
        self.end_at = self.settle_at + self.HOLD
        self.length = self.end_at + self.ENDING
        self.old = {r.club: n for n, r in enumerate(before)}
        self.new = {r.club: n for n, r in enumerate(after)}
        final, _ = self.rows_at(self.length)
        if final != {r.club: r for r in after}:
            raise standings.NotReady("the games don't lead to the real table")

    def climbed(self, club):
        return self.old[club] - self.new[club]

    def rows_at(self, t):
        """Each club's figures at this moment, and what the latest game gave each side: {club: (points, seconds ago)}."""
        rows, latest = {r.club: r for r in self.before}, {}
        for n, game in enumerate(self.games):
            ago = t - self.INTRO - n * self.each - self.land
            if ago < 0:
                break
            latest = {}
            for club, goals_for, against in game.sides():
                rows[club] = rows[club].change(goals_for, against)
                latest[club] = standings.points(goals_for, against), ago
        return rows, latest

    def frame(self, t):
        image = pitch().copy()
        draw = ImageDraw.Draw(image)
        if t < self.end_at:
            self.table(image, draw, t)
        else:
            self.ending(draw, t - self.end_at)
        text_fit(draw, (LEFT, FOOT), config.BRAND, "Black", 34, 500, WHITE, "lm")
        text_fit(draw, (RIGHT, FOOT), self.date_label, "Medium", 34, 400, WHITE, "rm")
        return image

    def table(self, image, draw, t):
        adding = self.INTRO <= t < self.move_at - 0.25
        game = self.games[min(int((t - self.INTRO) / self.each), len(self.games) - 1)] if adding else None
        since = t - self.INTRO - self.games.index(game) * self.each if game else 0
        if game:
            self.score(image, draw, game, since)
        else:
            climbers = any(self.climbed(club) > 0 for club in self.new)
            title = "Who's moving up?" if climbers and t < self.settle_at else "League table"
            text_fit(draw, (LEFT, TOP + 50), title, "Black", 96, RIGHT - LEFT, WHITE, "lm")
        for x, label in ((PLAYED, "Played"), (DIFFERENCE, "GD"), (POINTS, "Pts")):
            draw.text((x, FIRST_ROW - 26), label, font=font("Medium", 30), fill=WHITE, anchor="rm")
        draw.rectangle((0, FIRST_ROW + 17 * STEP, W, FIRST_ROW + 20 * STEP), fill=INK)
        draw.line((0, FIRST_ROW + 4 * STEP, W, FIRST_ROW + 4 * STEP), fill=WHITE, width=4)
        for n in range(20):
            draw.text((LEFT + 44, FIRST_ROW + STEP * (n + 0.5)), str(n + 1), font=font("Medium", 36), fill=WHITE, anchor="rm")

        rows, latest = self.rows_at(t)
        moved = smooth((t - self.move_at) / self.MOVING)
        for club in sorted(rows, key=self.climbed):  # climbers are drawn last, so they pass in front
            old, new = self.old[club], self.new[club]
            y = FIRST_ROW + STEP * (old + (new - old) * moved + 0.5)
            lit = club in (game.home, game.away) if game else t >= self.move_at - 0.25 and new < old
            added = latest.get(club) if game and lit and since >= self.land else None
            self.row(image, draw, y, rows[club], lit, added)
            if new != old and t > self.settle_at:
                self.arrow(draw, y, old - new, INK if lit else WHITE)

    def row(self, image, draw, y, row, lit, added):
        colour = INK if lit else WHITE
        if lit:
            draw.rounded_rectangle((LEFT + 54, y - STEP / 2 + 3, RIGHT, y + STEP / 2 - 3), 12, fill=WHITE)
        small = shirt(clubs.find(row.club).home, 46)
        image.paste(small, (LEFT + 64, round(y - 23)), small)
        text_fit(draw, (LEFT + 122, y), row.club, "Black", 38, 290, colour, "lm")
        figures = ((PLAYED, str(row.played), "Medium", 36), (POINTS, str(row.points), "Black", 38),
                   (DIFFERENCE, f"{row.difference:+d}" if row.difference else "0", "Medium", 36))
        for x, value, weight, size in figures:
            if not added:
                draw.text((x, y), value, font=font(weight, size), fill=colour, anchor="rm")
                continue
            # Figures that have just changed jump in size inside a green box
            wide = draw.textlength(value, font=font("Black", size))
            draw.rounded_rectangle((x - wide - 9, y - 22, x + 9, y + 22), 10, fill=config.PITCH[0])
            grown = round(size * (1 + 0.45 * (1 - ease(added[1] / 0.45))))
            draw.text((x - wide / 2, y), value, font=font("Black", grown), fill=WHITE, anchor="mm")
        if added:
            draw.text((POINTS - 86, y), f"+{added[0]}", font=font("Black", 30), fill=INK, anchor="mm")

    def arrow(self, draw, y, places, colour):
        x, s = POINTS - 108, -1 if places > 0 else 1
        draw.polygon([(x - 13, y - s * 9), (x + 13, y - s * 9), (x, y + s * 12)], fill=colour)
        draw.text((x + 18, y), str(abs(places)), font=font("Medium", 30), fill=colour, anchor="lm")

    def score(self, image, draw, game, since):
        """The current game, in the space the title uses."""
        sides, y = (clubs.find(game.home), clubs.find(game.away)), TOP + 48
        slide = round((1 - ease(since / 0.25)) * W)
        draw.rounded_rectangle((LEFT + slide, y - 58, RIGHT + slide, y + 58), 22, fill=WHITE)
        for kit, x in zip(clubs.kits(*sides), (LEFT + 14, RIGHT - 14 - 96)):
            image.paste(shirt(kit, 96), (x + slide, y - 48), shirt(kit, 96))
        size = 44
        while max(draw.textlength(c.name, font=font("Black", size)) for c in sides) > 232:
            size -= 1
        draw.text((LEFT + 120 + slide, y), sides[0].name, font=font("Black", size), fill=INK, anchor="lm")
        draw.text((RIGHT - 120 + slide, y), sides[1].name, font=font("Black", size), fill=INK, anchor="rm")
        draw.text((CENTRE + slide, y), "{} - {}".format(*game.goals), font=font("Black", 62), fill=INK, anchor="mm")

    def ending(self, draw, t):
        drop = round((1 - ease(t / 0.35)) * 120)
        for n, line in enumerate(("The table", "after every", "matchday.")):
            draw.text((LEFT, 560 + n * 150 + drop), line, font=font("Black", 138), fill=WHITE, anchor="lm")
        y = 1040 + drop
        cards.box(draw, (LEFT, y, RIGHT, y + 250))
        draw.text((CENTRE, y + 75), "Follow", font=font("Medium", 58), fill=INK, anchor="mm")
        text_fit(draw, (CENTRE, y + 165), config.HANDLE, "Black", 86, RIGHT - LEFT - 80, INK, "mm")

    def save(self, path):
        """Writes the video, sharing the drawing between processor cores."""
        import imageio_ffmpeg  # only needed here
        global _reel
        _reel = self
        encoder = subprocess.Popen(
            [imageio_ffmpeg.get_ffmpeg_exe(), "-y", "-loglevel", "error",
             "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
             "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo", "-shortest",  # a silent track
             "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p", "-c:a", "aac",
             "-movflags", "+faststart", str(path)], stdin=subprocess.PIPE)
        with multiprocessing.get_context("fork").Pool(min(4, os.cpu_count() or 1)) as pool:
            for picture in pool.imap(_draw, range(round(self.length * FPS)), 4):
                encoder.stdin.write(picture)
        encoder.stdin.close()
        if encoder.wait():
            raise RuntimeError("the video could not be made")


def _draw(number):
    return _reel.frame(number / FPS).tobytes()


def ordinal(n):
    return f"{n}{'th' if 10 <= n % 100 <= 20 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"


def make_caption(reel):
    """The first line must differ every day: it's how a re-run recognises a Reel that already went out."""
    climbers = sorted((c for c in reel.new if reel.climbed(c) > 0), key=lambda c: (-reel.climbed(c), reel.new[c]))
    lines = [f"Premier League table update, {reel.date_label}"]
    lines += [f"{c} up from {ordinal(reel.old[c] + 1)} to {ordinal(reel.new[c] + 1)}" for c in climbers[:3]]
    lines += [""] + ["{} {}-{} {}".format(g.home, *g.goals, g.away) for g in reel.games]
    leaders = [reel.after[0].club] + [c for g in reel.games for c in (g.home, g.away)]
    tags = config.HASHTAGS + [clubs.TAGS[c] for c in dict.fromkeys(climbers + leaders) if c in clubs.TAGS]
    return "\n".join(lines + ["", "Where will your club finish?", "", " ".join(tags[:config.MAX_HASHTAGS])])


def build(args):
    day = args.date or ready.reel_day()
    folder = Path(args.out)
    for old in ("reel.json", "table.mp4"):  # never publish what an earlier build left behind
        (folder / old).unlink(missing_ok=True)
    client = data.Client()
    matches = client.get("matches")["matches"]  # the whole season
    chosen = ready.new_games(matches, day, ready.shown(args.posts))
    if len(chosen) < config.REEL_MIN_GAMES:
        print(f"{len(chosen)} new games, so there is no table Reel")
        return
    reel = TableReel(*standings.before_and_after(matches, client.get("standings")["standings"], chosen, day),
                     f"{day.day} {day:%B %Y}")
    folder.mkdir(parents=True, exist_ok=True)
    reel.save(folder / "table.mp4")
    (folder / "reel.json").write_text(json.dumps({
        "date": str(day), "caption": make_caption(reel), "games": [g.id for g in reel.games],
        "cover": round((reel.settle_at + 1) * 1000), "media_id": None}, indent=2, ensure_ascii=False))
    print(f"Built a {reel.length:.0f}-second Reel of {len(reel.games)} games")


def publish(args):
    file = Path(args.out) / "reel.json"
    if not file.exists():
        print("Nothing to publish")
        return
    post = json.loads(file.read_text())
    record = Path(args.posts) / post["date"] / "reel.json"
    if record.exists():
        print("Already published")
        return
    account = instagram.Instagram(os.environ["INSTAGRAM_TOKEN"])
    post["media_id"] = account.publish_reel(Path(args.out) / "table.mp4", post["caption"], post["cover"])
    record.parent.mkdir(parents=True, exist_ok=True)
    record.write_text(json.dumps(post, indent=2, ensure_ascii=False))
    print(f"Published {post['media_id']}")


def past_day(text):
    day = datetime.strptime(text, "%Y-%m-%d").date()
    if day > ready.reel_day():
        raise argparse.ArgumentTypeError("the date must be before today")
    return day


def main():
    parser = argparse.ArgumentParser(prog="bot.reel")
    parser.add_argument("command", choices=("build", "publish"))
    parser.add_argument("--out", default="build", help="where the video goes; never committed")
    parser.add_argument("--posts", default="posts", help="where published Reels are recorded")
    parser.add_argument("--date", type=past_day, help="an earlier matchday (YYYY-MM-DD), to test with")
    args = parser.parse_args()
    if args.command == "publish":
        return publish(args)
    try:
        build(args)
    except (standings.NotReady, requests.RequestException, KeyError, TypeError, ValueError) as err:
        # Nothing is left to publish. A scheduled run tries again later; a manual one should show the failure.
        sys.exit(f"No Reel yet: {type(err).__name__}: {err}")


if __name__ == "__main__":
    try:
        main()
    except instagram.InstagramError as err:
        sys.exit(f"Instagram error: {err}")
