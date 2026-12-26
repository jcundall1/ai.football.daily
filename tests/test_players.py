import json
from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest
import requests

from bot import config, gameweek, highlightly, instagram, players, ready, standings
from bot.players import Entry
from bot.standings import NotReady
from test_reel import CLUBS, match

LAST, DAY = date(2026, 12, 21), date(2026, 12, 28)
PAIRS = list(zip(CLUBS[::2], CLUBS[1::2]))


def season():
    """A round before the saved totals, then a round after them: every home side wins 3-0, then 2-1."""
    return ([match(n, "2026-12-19", h, a, 3, 0) for n, (h, a) in enumerate(PAIRS)]
            + [match(20 + n, "2026-12-27", h, a, 2, 1) for n, (h, a) in enumerate(PAIRS)]
            + [match(40, "2026-12-30", *PAIRS[0], None, None, "TIMED")])


def figures(matches):
    """In each match one home player gets every home goal and another the assists; an away player gets the away goals."""
    found = {}
    for m in matches:
        game = standings.as_game(m)
        (home, a, _), (away, b, _) = game.sides()
        n = CLUBS.index(home)
        players.add(found, {f"s{n}": [f"Scorer {n}", home, a, 0, 0], f"a{n}": [f"Assister {n}", home, 0, a, 0],
                            f"k{n}": [f"Keeper {n}", home, 0, 0, int(b == 0)],
                            f"v{n}": [f"Visitor {n}", away, b, 0, 0]})
    return found


def saved():
    return {"date": str(LAST), "season": None, "complete": True, "games": list(range(10)), "players": figures(season()[:10])}


def compare(matches=None):
    recent = ready.uncounted(matches or season(), saved()["games"], DAY)
    return players.compare(saved(), figures(recent), recent), recent


def boards(matches=None):
    return {b.title: b for b in players.make_boards(compare(matches)[0])}


def entry(name, before, added=0, club="Arsenal"):
    return Entry(name, club, before, added, club, "Arsenal 2-1 Spurs")


def names(entries):
    return [e.name for e in entries]


def test_level_players_are_never_split():
    def shown(*totals):
        return len(players.leaders([entry(str(n), t) for n, t in enumerate(totals)], lambda e: e.before))
    assert shown(*range(20, 0, -1)) == 10
    assert shown(*[9] * 5, *[6] * 7, 5) == 12  # the group on 6 just fits
    assert shown(*[9] * 5, *[6] * 8, 5) == 5  # one more, so all of them are left out
    assert shown(3, 2, 0, 0) == 2  # nobody appears with nothing


def test_new_names_replace_those_they_pass():
    rows = [entry(f"Star {n}", 20 - n) for n in range(9)] + [entry("Leaving", 6), entry("Arriving", 5, 2)]
    board = players.make_board("Most goals", rows)
    assert names(board.old)[-1] == "Leaving" and "Arriving" not in names(board.old)
    assert names(board.new)[-1] == "Arriving" and "Leaving" not in names(board.new)


def test_totals_before_and_after():
    found = boards()
    goals = found["Most goals"]
    assert {(e.before, e.added) for e in goals.old} == {(3, 2)}
    assert goals.old[0].game == "{} 2-1 {}".format(*next(p for p in PAIRS if p[0] == goals.old[0].club))
    assert {(e.before, e.added) for e in found["Most assists"].new} == {(3, 2)}
    sheets = found["Clean sheets"]
    assert {(e.before, e.added) for e in sheets.new} == {(1, 0)}
    assert sheets.new[0].name.startswith("Keeper") and sheets.new[0].detail == sheets.new[0].club


def test_later_games_are_ignored_and_two_games_are_counted():
    extra = season() + [match(30, "2026-12-28", *PAIRS[0], 0, 0), match(31, "2026-12-29", *PAIRS[0], 9, 0)]
    first = next(e for e in boards(extra)["Clean sheets"].new if e.club == PAIRS[0][0])
    assert (first.before, first.added, first.game) == (1, 1, f"{PAIRS[0][0]}, 2 games")


def test_a_player_who_moves_keeps_the_total_at_the_new_club():
    totals = {"1": ["A", "Leeds", 3, 1, 0]}
    players.add(totals, {"1": ["A", "Arsenal", 1, 0, 0]})
    assert totals == {"1": ["A", "Arsenal", 4, 1, 0]}


def test_a_new_season_starts_from_nothing(tmp_path):
    (tmp_path / ready.COUNTS).write_text(json.dumps({**saved(), "season": 1}))
    now = players.load(tmp_path, [{"season": {"id": 2}}])
    assert not now["complete"] and not now["games"] and not now["players"] and now["season"] == 2


def test_every_moment_can_be_drawn():
    long = [entry(f"Konstantinos Tzolakis-Longname {n}", 20 - n, n % 3, club) for n, club in enumerate(CLUBS[:14])]
    found = [players.make_board(title, long[k:] + [entry("Arriving", 0, 30)]) for k, title in
             enumerate(("Most goals", "Most assists", "Clean sheets"))]
    video = players.PlayerReel(found, "28 December 2026")
    assert 25 < video.length < 32 and video.cover < video.starts[1]
    for step in range(int(video.length * 4) + 1):
        assert video.frame(min(step / 4, video.length)).size == (1080, 1920)


def test_caption():
    leader = entry("Bruno Fernandes", 9, 2, "Man United")
    rows = [leader] + [entry(f"P{n}", 8, 0) for n in range(3)] + [entry("Newcomer", 0, 9, "Leeds")]
    video = players.PlayerReel([players.make_board("Most goals", rows), players.make_board("Clean sheets", rows[1:] + [entry("P9", 9)])],
                               "28 December 2026")
    lines = players.make_caption(video).split("\n")
    assert lines[0] == "Premier League goals and clean sheets, 28 December 2026"
    assert "Most goals: Bruno Fernandes (11)" in lines and "New to the list: Newcomer" in lines
    assert "Most clean sheets: P9 and Newcomer (9)" in lines
    assert lines[-1].startswith("#PremierLeague #MUFC") and len(lines[-1].split()) <= config.MAX_HASHTAGS


def test_when_it_goes_ahead(tmp_path):
    now = datetime(2026, 12, 29, 12, 7, tzinfo=ZoneInfo("Europe/London"))

    def go(on=True, token="t", matches=None, error=None):
        def fetch(when, key, back):
            assert back is None
            if error:
                raise error
            return matches or season()
        return ready.decide_players(now, tmp_path, on, token, fetch)[0]
    assert not go(on=False) and not go(token="")
    assert go()  # nothing saved yet
    (tmp_path / ready.COUNTS).write_text(json.dumps({**saved(), "complete": False}))
    assert go(matches=season()[:10])
    (tmp_path / ready.COUNTS).write_text(json.dumps(saved()))
    assert go() and not go(matches=season()[:17]) and not go(error=OSError())
    (tmp_path / ready.COUNTS).write_text(json.dumps({**saved(), "games": list(range(40))}))
    assert not go()


class Stats:
    """Stands in for Highlightly, with a daily allowance and matches that have wrong figures."""
    def __init__(self, matches, allowed=99, wrong=()):
        self.matches, self.allowed, self.wrong = matches, allowed, wrong

    def games(self, season):
        assert season == "2026"
        return {(m["homeTeam"]["name"], m["awayTeam"]["name"]): m["id"] for m in self.matches if m["status"] == "FINISHED"}

    def players(self, id, game):
        if not self.allowed:
            raise highlightly.OutOfRequests("used up")
        self.allowed -= 1
        if id in self.wrong:
            raise highlightly.Mismatch("odd")
        found = figures([match(0, "2026-12-01", game.home, game.away, *game.goals)])
        return {key: row for key, row in found.items() if any(row[2:])}


@pytest.fixture
def bot(tmp_path, monkeypatch):
    """Runs the commands against made-up services. `bot.stats` and `bot.matches` can be changed between runs."""
    class Bot:
        out, posts = tmp_path / "build", tmp_path / "posts"
        matches, day, stats, reels, slides, fail = one_leg(), DAY, None, [], [], set()

        def run(self, *command):
            monkeypatch.setattr("sys.argv", ["players", *command, "--out", str(self.out), "--posts", str(self.posts),
                                             "--image-base", "https://x/sha/"])
            players.main()

        def kept(self):
            return json.loads((self.posts / ready.COUNTS).read_text())
    it = Bot()
    it.reels, it.slides, it.fail = [], [], set()

    def send(kind, sent):
        def publish(self, *args, **more):
            if kind in it.fail:
                raise instagram.InstagramError(kind)
            sent.append(args)
            return "99"
        return publish
    monkeypatch.setattr(players.data.Client, "get", lambda self, path, **k: {"matches": it.matches})
    monkeypatch.setattr(highlightly, "Client", lambda: it.stats or Stats(it.matches))
    monkeypatch.setattr(players.PlayerReel, "save", lambda self, path: path.write_bytes(b"video"))
    monkeypatch.setattr(ready, "reel_day", lambda now=None: it.day)
    monkeypatch.setattr(instagram.Instagram, "publish_reel", send("reel", it.reels))
    monkeypatch.setattr(instagram.Instagram, "publish", send("slides", it.slides))
    monkeypatch.setenv("INSTAGRAM_TOKEN", "t")
    monkeypatch.setenv("HIGHLIGHTLY_KEY", "k")
    return it


def one_leg():
    """As season(), but with the second round the other way round, as each pairing only happens once at each ground."""
    return season()[:10] + [match(20 + n, "2026-12-27", a, h, 2, 1) for n, (h, a) in enumerate(PAIRS)]


def test_catching_up_over_two_days_then_the_first_reel(bot, capsys):
    bot.stats = Stats(bot.matches, allowed=6)
    bot.run("catchup")
    assert len(bot.kept()["games"]) == 6 and not bot.kept()["complete"] and "4 still to do" in capsys.readouterr().out
    bot.stats = None
    bot.run("catchup")
    assert bot.kept()["games"] == list(range(10)) and bot.kept()["complete"] and bot.kept()["players"] == {
        k: v for k, v in figures(bot.matches[:10]).items() if any(v[2:])}
    before = bot.kept()
    bot.run("catchup")  # nothing left to do
    assert bot.kept() == before

    bot.run("build")
    assert bot.kept() == before  # looking alone saves nothing
    bot.fail = {"reel"}
    with pytest.raises(instagram.InstagramError, match="reel"):
        bot.run("publish")
    bot.fail = {"slides"}
    with pytest.raises(instagram.InstagramError, match="slides"):
        bot.run("publish")
    assert bot.kept() == before and len(bot.reels) == 1  # the Reel went out, and the slides are tried again
    bot.fail = set()
    bot.run("publish")
    bot.run("publish")
    (urls, caption), = bot.slides
    assert len(bot.reels) == 1 and caption.startswith("Premier League gameweek round-up: 27 Dec\n")
    assert urls == [f"https://x/sha/posts/2026-12-28/gameweek/0{n}.jpg" for n in range(2)] + ["https://x/sha/assets/follow.jpg"]
    assert all((bot.out / u.split("sha/")[1]).exists() for u in urls[:-1])
    record = json.loads((bot.posts / str(DAY) / "players.json").read_text())
    assert record["media_id"] == "99" and len(record["games"]) == 10
    after = bot.kept()
    assert after["date"] == str(DAY) and len(after["games"]) == 20
    assert sum(p[2] for p in after["players"].values()) == 60  # every goal of both rounds, once
    bot.run("build")
    assert [f.name for f in bot.out.iterdir()] == ["posts"]  # nothing new, and nothing old left to publish


def test_one_bad_match_holds_up_the_week(bot):
    bot.run("catchup")
    bot.stats = Stats(bot.matches, wrong=[23])
    with pytest.raises(SystemExit, match="odd"):
        bot.run("build")
    assert not (bot.out / "players.json").exists()
    bot.stats = Stats([m for m in bot.matches if m["id"] != 24])
    with pytest.raises(SystemExit, match="not listed as finished"):
        bot.run("build")


def test_catching_up_leaves_out_bad_matches_and_stops_if_there_are_many(bot, capsys):
    bot.stats = Stats(bot.matches, wrong=[2])
    bot.run("catchup")
    assert len(bot.kept()["games"]) == 9 and not bot.kept()["complete"] and "odd" in capsys.readouterr().out
    bot.posts.joinpath(ready.COUNTS).unlink()
    bot.stats = Stats(bot.matches, wrong=range(10))
    bot.run("catchup")
    assert bot.stats.allowed == 99 - players.MAX_PROBLEMS


def test_a_scheduled_run_can_catch_up_too(bot):
    bot.run("build")
    assert not bot.posts.exists()
    bot.run("publish")
    assert bot.kept()["complete"] and not bot.reels


def test_a_dropped_connection_keeps_what_was_counted(bot, capsys):
    class Dropped(Stats):
        def players(self, id, game):
            if id == 4:
                raise requests.ConnectionError("gone")
            return super().players(id, game)
    bot.stats = Dropped(bot.matches)
    bot.run("build")
    bot.run("publish")
    assert bot.kept()["games"] == [0, 1, 2, 3] and not bot.kept()["complete"] and not bot.reels and not bot.slides
    assert "ConnectionError" in capsys.readouterr().out


def test_a_missing_key_is_explained(bot, monkeypatch):
    monkeypatch.delenv("HIGHLIGHTLY_KEY")
    with pytest.raises(SystemExit, match="HIGHLIGHTLY_KEY is not set"):
        bot.run("catchup")


def test_gameweek_lists_everyone_who_gained():
    lists, recent = compare()
    found = gameweek.added(lists, players.goals_by_club(map(standings.as_game, recent)))
    assert len(found["Most goals"]) == 20 and len(found["Most assists"]) == 10 and "Clean sheets" not in found
    assert [e.added for e in found["Most goals"]] == [2] * 10 + [1] * 10
    assert sum(e.added for e in found["Most goals"]) == 30


def test_gameweek_refuses_figures_that_cannot_be_right():
    twice = {"Most goals": [entry("A", 0, 2), entry("B", 0, 1)]}
    with pytest.raises(NotReady, match="Arsenal"):
        gameweek.added(twice, {"Arsenal": 2})
    assert gameweek.added(twice, {"Arsenal": 3})


def test_gameweek_dates():
    def at(day, number=17):
        return {"utcDate": f"{day}T15:00:00Z", "matchday": number}
    assert gameweek.period([at("2026-12-28"), at("2026-12-26")]) == "Gameweek 17, 26 to 28 Dec"
    assert gameweek.period([at("2026-12-30"), at("2027-01-01", 18)]) == "30 Dec to 1 Jan"
    assert gameweek.period([at("2026-12-30")]) == "Gameweek 17, 30 Dec"


@pytest.mark.parametrize("count, pages", [(1, 1), (7, 1), (8, 1), (26, 1), (27, 2), (60, 3)])
def test_gameweek_slides_hold_any_number_of_names(tmp_path, count, pages):
    rows = [entry(f"Konstantinos Tzolakis-Longname {n}", 0, 1 + n % 3, CLUBS[n % 20]) for n in range(count)]
    names = gameweek.render({"Most goals": rows}, "Gameweek 17, 26 to 28 Dec", tmp_path)
    assert len(names) == pages and all((tmp_path / n).stat().st_size > 20000 for n in names)
    caption = gameweek.make_caption({"Most goals": rows}, "26 to 28 Dec")
    assert len(caption) < 2200 and len(caption.split("\n")[-1].split()) <= config.MAX_HASHTAGS
