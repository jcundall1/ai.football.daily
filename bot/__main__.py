"""Commands: build, check, publish and artwork."""
import argparse
import json
import os
import sys
from dataclasses import asdict
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from . import artwork, cards, clubs, config, data, instagram, news, tv, write
from .ready import COUNTS, INJURED, NEWS, TALK, fetch, today, unfinished


def past_day(text):
    """An earlier date for a manual test, as the end of that day."""
    day = datetime.strptime(text, "%Y-%m-%d").replace(hour=23, minute=59, tzinfo=ZoneInfo(config.TIMEZONE))
    if day.date() >= today().date():
        raise argparse.ArgumentTypeError("the date must be before today")
    return day


def uses_data(stories):
    return isinstance(stories[0], data.Board)


def make_caption(stories, date_label):
    """The first line must differ every day: it's how a re-run recognises a post that already went out."""
    if uses_data(stories):
        lines, featured = match_lines(stories, date_label)
    elif stories[0].category == write.TALKING:
        lines = [f"Premier League talking point, {date_label}", stories[0].headline, "", "Tell us in the comments.", "", "Question written with AI."]
        featured = clubs.mentioned(stories[0].headline)
    else:
        lines = [f"Premier League news, {date_label}", *(line for s in stories for line in ([s.headline, *s.details, ""] if s.details else [s.headline]))]
        lines += ([""] if lines[-1] else []) + ["News written with AI."]
        featured = clubs.mentioned(" ".join(s.headline for s in stories))
    tags = config.HASHTAGS + [clubs.TAGS[name] for name in dict.fromkeys(featured) if name in clubs.TAGS]
    return "\n".join(lines + ["", " ".join(tags[:config.MAX_HASHTAGS])])


def match_lines(boards, date_label):
    """Every score and fixture by club name, so that search and fans can find them."""
    def name(team):
        return clubs.find(team).name
    kinds = {b.category: b for b in boards}
    results, fixtures = kinds.get("Results"), kinds.get("Fixtures")
    title = f"Premier League {'results' if results else 'fixtures'}, {date_label}"
    if results and results.days:
        # Matches left over from the day before are worded differently, or the post would look the same as that day's own
        # post and be skipped as a repeat
        late = len(results.days) == 1 and results.played() != date_label
        title = f"Premier League results{f' from {date.fromisoformat(results.days[0]):%A} ' if late else ', '}{results.played()}"
    lines = [title]
    if results:
        lines += [f"{name(home)} {score} {name(away)}" for home, score, away in results.rows]
    if fixtures:
        lines += ["", f"{fixtures.headline} (UK times)"] if results else [f"{fixtures.headline} (UK times)"]
        for (home, kick_off, away), channel in zip(fixtures.rows, fixtures.channels or [""] * len(fixtures.rows)):
            shown = channel[0].lower() + channel[1:] if channel == tv.NONE else channel
            lines.append(f"{kick_off} {name(home)} v {name(away)}" + (f" ({shown})" if shown else ""))
    lines += ["", "Who impressed you most?" if results else "Which game are you looking forward to?"]
    return lines, [name(team) for home, _, away in cards.ranked_matches(boards) for team in (home, away)]


def folders_for(args, now):
    """Each day has a match post, a news post and a talking point, kept apart."""
    folder = Path(args.out) / now.strftime("%Y-%m-%d")
    return [folder / NEWS, folder / TALK] if args.news else [folder]


def read(folder):
    file = folder / "post.json"
    return json.loads(file.read_text()) if file.exists() else {}


def published(posts, news_posts):
    """Earlier match posts, or news posts and talking points, oldest first. Test builds don't count, as nobody saw them."""
    files = sorted(f for kind in ([f"{NEWS}/", f"{TALK}/"] if news_posts else [""]) for f in posts.glob(f"*/{kind}post.json"))
    return [post for post in map(json.loads, (file.read_text() for file in files)) if post["media_id"]]


def recent_links(posts, news_posts=False):
    """What the last few posts covered."""
    limit = 8 if news_posts else 4  # up to two news posts a day
    return {link for post in published(posts, news_posts)[-limit:] for link in post["links"]}


def injured(posts, today):
    """Players the news is checked for each day: those out at the start, then everyone whose injury we've posted, until
    they return."""
    file = posts / INJURED
    out = {p["name"]: p["club"] for p in json.loads(file.read_text())["players"]} if file.exists() else {}
    for file in sorted(posts.glob(f"*/{NEWS}/post.json")):
        post, day = json.loads(file.read_text()), date.fromisoformat(file.parts[-3])
        for story in post.get("stories", []) if post["media_id"] else []:
            if story["category"] == "Injury" and story.get("player"):
                out.pop(story["player"], None)
                if not story["returning"]:
                    out[story["player"]] = story.get("club") or next(iter(clubs.mentioned(story["headline"])), "")
        # Seen playing, but not posted: a few more days gives a second publisher time to report it
        if post["scheduled"] and (today - day).days >= 3:
            for name in post.get("back", []):
                out.pop(name, None)
    return [{"name": name, "club": club} for name, club in out.items()]


def top_scorers(posts, today, lead=3):
    """{club: its top scorer}, only when every match is counted, the count is recent and nobody is close behind, as the
    totals can miss the latest few matches."""
    file = posts / COUNTS
    saved = json.loads(file.read_text()) if file.exists() else {}
    if not saved.get("complete") or (today - date.fromisoformat(saved["date"])).days > 10:
        return {}
    by_club = {}
    for name, club, goals, *_ in sorted(saved["players"].values(), key=lambda p: -p[2]):
        by_club.setdefault(club, []).append((name, goals))
    return {club: best[0][0] for club, best in by_club.items() if best[0][1] - (best[1][1] if best[1:] else 0) >= lead}


def known(posts, today, each=5):
    """What helps Claude avoid repeats and judge injuries: earlier headlines, and each club's top players this season."""
    earlier = [post["stories"] for post in published(posts, news_posts=True)]
    injuries = [s["headline"] for stories in earlier for s in stories if s["category"] == "Injury"]
    file, clubs_players = posts / COUNTS, {}
    players = json.loads(file.read_text())["players"].values() if file.exists() else []
    for name, club, *figures in sorted(players, key=lambda p: -sum(p[2:])):
        if len(clubs_players.setdefault(club, [])) < each:
            clubs_players[club].append(name)
    return {"recent_headlines": [s["headline"] for stories in earlier[-14:] for s in stories],
            "injured_players": injured(posts, today), "injuries_already_posted": injuries[-50:], "leading_players": clubs_players,
            "top_scorers": top_scorers(posts, today)}


def build(args):
    now = args.date or today()
    folders = folders_for(args, now)
    if not args.force:
        # A scheduled run replaces a test build, which may hold old scores, but never its own finished one. The news
        # and the talking point are built together, so once one is out the other stays as it is.
        if any(post.get("media_id") or (args.scheduled and post.get("scheduled")) for post in map(read, folders)):
            print(f"{folders[0].parent if args.news else folders[0]} is already done")
            return
    back = []
    if args.stories:  # offline preview from a saved file, no API key needed
        saved = json.loads(Path(args.stories).read_text())
        items = [news.Item(**i) for i in saved["items"]]
        stories = [write.Story(**s) for s in saved["stories"]]
    else:
        used = recent_links(Path(args.out), args.news)
        if args.news:
            facts = known(Path(args.out), now.date())
            found = news.collect(used, watched=facts["injured_players"])
            items, stories, back = write.todays_digest(found, now, known=facts)
        else:
            items, stories = [], data.collect(used, now, args.scheduled)
    keys = {i.id: i.key for i in items}
    if args.news:
        questions = [s for s in stories if s.category == write.TALKING]
        save(args, now, folders[0], [s for s in stories if s not in questions], keys, "news", {"back": back})
        save(args, now, folders[1], questions[:1], keys, "talking point")
    else:
        save(args, now, folders[0], stories, keys, "match post")


def save(args, now, folder, stories, keys, kind, extra=None):
    """Draws one post and records it. With no stories, a scheduled run records that, so later runs don't pay to look again."""
    file = folder / "post.json"
    record = {"images": [], "links": [], **(extra or {}), "scheduled": args.scheduled, "media_id": None}
    if not stories:
        print(f"Nothing to show, so there is no {kind}")
        if not args.scheduled:
            if args.news and read(folder) and not read(folder)["scheduled"]:
                file.unlink()  # an earlier test build, now out of date
            return
    folder.mkdir(parents=True, exist_ok=True)
    if stories:
        date_label = f"{now.day} {now:%B %Y}"
        record = {
            "caption": make_caption(stories, date_label), **record,
            "images": cards.render(stories, date_label, folder),
            "links": sorted({i for s in stories for i in s.ids} if uses_data(stories)
                            else {keys[i] for s in stories for i in s.source_ids}),
            "stories": [asdict(s) if uses_data(stories) else s.model_dump() for s in stories],
            "ai": not uses_data(stories),
        }
        print(f"Built {len(record['images'])} slides in {folder}")
    file.write_text(json.dumps(record, indent=2, ensure_ascii=False))


def too_early(now):
    """Why a match post shouldn't go out by hand yet, or None. The day's post goes out once, so an early one would leave
    out the results still to come."""
    if now.hour >= config.LAST_CALL:
        return None
    try:
        left = len(unfinished(fetch(now, os.environ["FOOTBALL_DATA_TOKEN"]), now))
    except (OSError, ValueError, KeyError, TypeError) as err:
        return f"couldn't check whether today's matches have finished ({type(err).__name__})"
    return f"{left} of today's matches not finished" if left else None


def publish(args):
    """Posts one carousel. The talking point waits for the run after the news, so that they don't go out together."""
    for folder in folders_for(args, args.date or today()):
        post = read(folder)
        if not post.get("images"):
            print(f"Nothing to publish in {folder}")
        elif args.scheduled and not post.get("scheduled"):
            print("Only a test build exists, so waiting for the scheduled one")
        elif post["media_id"]:
            print(f"{folder} is already published")
        else:
            break
    else:
        return
    if not (args.scheduled or args.news or args.date):
        reason = too_early(today())
        if reason:
            sys.exit(f"Not published: {reason}. Try again after the last match")
    base = args.image_base.rstrip("/")
    urls = [f"{base}/{name}" if "/" in name else f"{base}/{Path(args.out).name}/{folder.relative_to(args.out)}/{name}"
            for name in post["images"]]
    post["media_id"] = instagram.Instagram(os.environ["INSTAGRAM_TOKEN"]).publish(urls, post["caption"], ai=post["ai"])
    (folder / "post.json").write_text(json.dumps(post, indent=2, ensure_ascii=False))
    print(f"Published {post['media_id']}")


def check(args):
    token = os.environ.get("INSTAGRAM_TOKEN")
    if not token:
        print("INSTAGRAM_TOKEN is not set yet, so the Instagram check was skipped")
        return
    print(f"Token works for @{instagram.Instagram(token).account()['username']}")


def main():
    parser = argparse.ArgumentParser(prog="bot")
    commands = parser.add_subparsers(dest="command", required=True)
    b = commands.add_parser("build", help="draw today's match or news carousel; posts nothing")
    b.add_argument("--out", default="preview")
    b.add_argument("--stories", help="use saved stories instead of calling Claude")
    b.add_argument("--force", action="store_true", help="rebuild even if today exists")
    b.add_argument("--scheduled", action="store_true", help="wait for today's matches to finish")
    p = commands.add_parser("publish", help="post today's carousel to Instagram")
    p.add_argument("--out", default="posts")
    p.add_argument("--scheduled", action="store_true", help="never post a test build")
    for command in (b, p):
        command.add_argument("--news", action="store_true", help="the news and talking point posts, instead of the match post")
        command.add_argument("--date", type=past_day, help="an earlier day (YYYY-MM-DD), to test with its results")
    p.add_argument("--image-base", required=True, help="public URL of the repository's files")
    commands.add_parser("artwork", help="remake the kits, backgrounds and follow slide in assets/")
    commands.add_parser("check", help="test the Instagram token; posts nothing")
    args = parser.parse_args()
    if getattr(args, "news", False) and args.date:
        parser.error("--date is only for match posts, as the news feeds hold today's stories")
    if args.command == "build":
        try:
            build(args)
        except data.NotYet as reason:
            print(f"Not posting yet: {reason}")
    elif args.command == "publish":
        publish(args)
    elif args.command == "artwork":
        artwork.make()
    else:
        check(args)


if __name__ == "__main__":
    try:
        main()
    except instagram.InstagramError as err:
        sys.exit(f"Instagram error: {err}")
