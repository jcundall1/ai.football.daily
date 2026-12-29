import json
import sys
from datetime import date, datetime, timedelta
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest
import requests
from PIL import Image, ImageDraw

from bot import cards, config, gameweek, highlightly, instagram, players, ready, standings, stats
from bot.players import Entry
from bot.standings import NotReady
from bot.video import LEFT, RIGHT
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
    return {"date": str(LAST), "season": None, "complete": True, "gameweek": 16, "games": list(range(10)), "players": figures(season()[:10])}


def compare(matches=None):
    recent = ready.uncounted(matches or season(), saved()["games"], DAY, 38)
    return players.compare(saved(), figures(recent), recent), recent


def boards(matches=None):
    return {title: players.make_board(title, entries) for title, entries in compare(matches)[0].items()}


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
    assert sheets.new[0].name.startswith("Keeper") and sheets.new[0].detail == f"Goalkeeper, {sheets.new[0].club}"
    assert goals.new[0].detail == goals.new[0].club


def test_later_games_are_ignored_and_two_games_are_counted():
    extra = season() + [match(30, "2026-12-28", *PAIRS[0], 0, 0), match(31, "2026-12-29", *PAIRS[0], 9, 0)]
    first = next(e for e in boards(extra)["Clean sheets"].new if e.club == PAIRS[0][0])
    assert (first.before, first.added, first.game) == (1, 1, f"{PAIRS[0][0]}, 2 games")


def test_a_player_who_moves_keeps_the_total_at_the_new_club():
    totals = {"1": ["A", "Leeds", 3, 1, 0]}
    players.add(totals, {"1": ["A", "Arsenal", 1, 0, 0]})
    assert totals == {"1": ["A", "Arsenal", 4, 1, 0]}


def test_another_service_can_take_over(tmp_path, monkeypatch):
    """A new service only has to answer three questions. Its player ids differ, so the season is counted again."""
    class Client(stats.Source):
        def games(self, season):
            return {(home, away): (home, away) for home, away in PAIRS}

        def lines(self, id):
            return [stats.Line(f"new-{club}", club, club, goals, 0, 90, True) for club, goals in zip(id, (3, 0))]
    (tmp_path / ready.COUNTS).write_text(json.dumps(saved()))
    matches = season()
    assert players.load(tmp_path, matches)["games"]  # saved before the service was recorded
    monkeypatch.setitem(sys.modules, "bot.other", SimpleNamespace(NAME="Other", KEY="OTHER_KEY", Client=Client))
    monkeypatch.setattr(config, "STATS_SOURCE", "other")
    now = players.load(tmp_path, matches)
    assert now["source"] == "Other" and not now["games"] and not now["players"] and not now["complete"]
    with pytest.raises(NotReady, match="OTHER_KEY is not set"):
        players.count(matches[:1], matches, None)
    monkeypatch.setenv("OTHER_KEY", "k")
    found = []
    assert players.count(matches[:2], matches, lambda match, rows: found.append(rows)) == []
    home = PAIRS[0][0]
    assert found[0] == {f"new-{home}": [home, home, 3, 0, 1]} and len(found) == 2


def test_a_new_season_starts_from_nothing(tmp_path):
    (tmp_path / ready.COUNTS).write_text(json.dumps({**saved(), "season": 1}))
    now = players.load(tmp_path, [{"season": {"id": 2}}])
    assert not now["complete"] and not now["games"] and not now["players"] and now["season"] == 2


@pytest.mark.parametrize("skip, title", enumerate(players.COLUMNS))
def test_every_moment_can_be_drawn(skip, title):
    long = [entry(f"Konstantinos Tzolakis-Longname {n}", 20 - n, n % 3, club) for n, club in enumerate(CLUBS[:14])]
    video = players.PlayerReel(players.make_board(title, long[skip:] + [entry("Arriving", 0, 30)]), "28 December 2026", 16, 17)
    assert 12 < video.length < 15 and video.cover < video.end_at
    for step in range(int(video.length * 4) + 1):
        assert video.frame(min(step / 4, video.length)).size == (1080, 1920)


def reel(title, rows, before=16, after=17):
    return players.PlayerReel(players.make_board(title, rows), "28 December 2026", before, after)


def test_words_on_screen():
    rows = [entry("Erling Haaland", 9, 2)] + [entry(f"P{n}", 7, 0) for n in range(3)]
    video = reel("Most goals", rows)
    assert video.words(0, 6) == ("Who can catch Haaland?", "Most goals at the end of gameweek 16")
    assert video.words(3, 6) == ("Most goals", "Goals scored this gameweek")
    assert video.words(6, 6) == ("Most goals", "At the end of gameweek 17")
    level = reel("Clean sheets", rows[1:], 16, 18)
    assert level.words(0, 6)[0] == "Which keeper will finish top?" and level.words(3, 6)[1] == "Goalkeepers' clean sheets since gameweek 16"
    assert level.words(6, 6) == ("Clean sheets", "Goalkeepers at the end of gameweek 18")


def test_text_keeps_its_size():
    """Long names shouldn't make one Reel's headings smaller than another's."""
    draw = ImageDraw.Draw(Image.new("RGB", (9, 9)))

    def fits(words, size):
        return draw.textlength(words, font=cards.font("Black", size)) <= RIGHT - LEFT
    assert all(fits(line, 138) for title in players.LAST_WORDS.values() for line in (title, "after every", "gameweek.", "matchday."))
    for name in ("Dominic Calvert-Lewin", "Bart Verbruggen", "João Pedro", "Micky van de Ven", "Alisson"):
        assert fits(f"Who can catch {players.surname(name)}?", 64)
    assert [players.surname(n) for n in ("João Pedro", "Alisson", "Erling Haaland")] == ["João Pedro", "Alisson", "Haaland"]
    assert all(fits(words, 64) for words in players.QUESTION.values()) and fits("Who's moving up?", 104)
    assert draw.textlength("Goalkeepers' clean sheets this gameweek", font=cards.font("Medium", 44)) <= RIGHT - LEFT
    assert all(draw.textlength(t, font=cards.font("Black", 104)) <= cards.WIDTH for t in gameweek.TITLES.values())


def test_caption():
    leader = entry("Bruno Fernandes", 9, 2, "Man United")
    rows = [leader] + [entry(f"P{n}", 8, 0) for n in range(3)] + [entry("Newcomer", 0, 9, "Leeds")]
    lines = players.make_caption(reel("Most goals", rows)).split("\n")
    assert lines[0] == "Premier League top scorers at the end of gameweek 17"
    assert "Most goals: Bruno Fernandes (11)" in lines and "New to the list: Newcomer" in lines
    assert "Who can catch Bruno Fernandes?" in lines
    assert lines[-1].startswith("#PremierLeague #MUFC") and len(lines[-1].split()) <= config.MAX_HASHTAGS
    lines = players.make_caption(reel("Clean sheets", rows[1:] + [entry("P9", 9)])).split("\n")
    assert "Clean sheets: P9 and Newcomer (9)" in lines and "Which keeper will finish top?" in lines


def test_when_it_goes_ahead(tmp_path):
    now = datetime(2026, 12, 29, 12, 7, tzinfo=ZoneInfo("Europe/London"))

    def go(on=True, token="t", matches=None, error=None):
        def fetch(when, key, back):
            assert back is None
            if error:
                raise error
            return matches or one_leg()
        return ready.decide_players(now, tmp_path, on, token, fetch)[0]
    assert not go(on=False) and not go(token="")
    assert go()  # nothing saved yet
    (tmp_path / ready.COUNTS).write_text(json.dumps({**saved(), "complete": False}))
    assert go(matches=one_leg()[:10])
    (tmp_path / ready.COUNTS).write_text(json.dumps(saved()))
    assert go() and not go(matches=one_leg()[:17] + unplayed(17)) and not go(error=OSError())
    (tmp_path / ready.COUNTS).write_text(json.dumps({**saved(), "gameweek": 17}))
    assert not go()
    queued = {**saved(), "gameweek": 17, "date": str(DAY), "latest": {"todo": ["Clean sheets"]}}
    (tmp_path / ready.COUNTS).write_text(json.dumps(queued))
    assert go()
    (tmp_path / str(DAY)).mkdir()
    (tmp_path / str(DAY) / "players-most-assists.json").write_text("{}")
    assert not go() and not go(matches=one_leg() + unplayed(0, day="2026-12-30", week=18))  # one a day
    assert go(matches=one_leg() + unplayed(0, day="2026-12-29", week=18))  # it starts today, so tomorrow is too late
    assert not go(matches=one_leg() + unplayed(0, day="2026-12-28", week=18))


class Stats:
    """Stands in for the stats service, with a daily allowance and matches that have wrong figures."""
    def __init__(self, matches, allowed=99, wrong=()):
        self.matches, self.allowed, self.wrong = matches, allowed, wrong

    def games(self, season):
        assert season == "2026"
        return {(m["homeTeam"]["name"], m["awayTeam"]["name"]): m["id"] for m in self.matches if m["status"] == "FINISHED"}

    def players(self, id, game):
        if not self.allowed:
            raise stats.OutOfRequests("used up")
        self.allowed -= 1
        if id in self.wrong:
            raise stats.Mismatch("odd")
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
    return [{**m, "matchday": 16} for m in season()[:10]] + [
        {**match(20 + n, "2026-12-27", a, h, 2, 1), "matchday": 17} for n, (h, a) in enumerate(PAIRS)]


def unplayed(*numbers, day="2026-12-29", status="TIMED", week=17):
    return [{**match(100 + n, day, *PAIRS[n % 10], None, None, status), "matchday": week} for n in numbers]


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
    assert len(bot.reels) == 1 and caption.startswith("Premier League gameweek round-up: Gameweek 17, 27 Dec\n")
    assert urls == [f"https://x/sha/posts/2026-12-28/gameweek/0{n}.jpg" for n in range(2)] + ["https://x/sha/assets/follow.jpg"]
    assert all((bot.out / u.split("sha/")[1]).exists() for u in urls[:-1])
    record = json.loads((bot.posts / str(DAY) / "players-most-goals.json").read_text())
    assert record["media_id"] == "99" and len(record["games"]) == 10
    after = bot.kept()
    assert after["date"] == str(DAY) and len(after["games"]) == 20
    assert sum(p[2] for p in after["players"].values()) == 60  # every goal of both rounds, once
    bot.run("build")
    assert [f.name for f in bot.out.iterdir()] == ["posts"]  # one a day, and nothing old left to publish

    bot.stats = Stats([], allowed=0)  # the others need no more requests
    captions = [bot.reels[0][1]]
    for later in (1, 2, 3):
        bot.day = DAY + timedelta(days=later)
        bot.run("build")
        bot.run("publish")
        bot.run("publish")
        captions = [r[1] for r in bot.reels]
        assert len(captions) == min(later + 1, 3) and len(bot.slides) == 1
    assert [c.split("\n")[0] for c in captions] == [
        f"Premier League {kind} at the end of gameweek 17" for kind in ("top scorers", "most assists", "goalkeepers with the most clean sheets")]
    assert bot.kept()["players"] == after["players"] and bot.kept()["latest"]["todo"] == []


def test_reels_left_over_are_dropped_when_the_next_gameweek_starts(bot):
    bot.run("catchup")
    bot.run("build")
    bot.run("publish")
    bot.matches = one_leg() + unplayed(0, day="2026-12-30", week=18)
    bot.day = DAY + timedelta(days=1)
    assert ready.reels_left(bot.matches, bot.kept(), bot.day) == ["Most assists", "Clean sheets"]
    bot.day = DAY + timedelta(days=2)
    bot.run("build")
    assert len(bot.reels) == 1 and not list(bot.out.glob(ready.PLAYER_REELS))


def test_the_rest_go_out_together_when_the_next_gameweek_is_about_to_start(bot):
    def once():
        bot.run("build")
        bot.run("publish")
        return [r[1].split(" at the end")[0].replace("Premier League ", "") for r in bot.reels]
    bot.run("catchup")
    bot.matches = one_leg() + unplayed(0, day="2026-12-30", week=18)
    assert once() == once() == ["top scorers"]  # there is still tomorrow
    bot.day = DAY + timedelta(days=1)
    assert once() == ["top scorers", "most assists"]
    bot.run("build")
    bot.fail = {"reel"}
    with pytest.raises(instagram.InstagramError):
        bot.run("publish")
    assert bot.kept()["latest"]["todo"] == ["Clean sheets"]  # still to do, so the next run tries again
    bot.fail = set()
    everything = ["top scorers", "most assists", "goalkeepers with the most clean sheets"]
    assert once() == once() == everything and len(bot.slides) == 1
    assert len(list((bot.posts / str(bot.day)).glob(ready.PLAYER_REELS))) == 2


def test_taking_gains_away_gives_the_old_totals():
    old, gained = figures(season()[:10]), figures(season()[10:20])
    now = json.loads(json.dumps(old))
    players.add(now, gained)
    assert players.take_away(now, gained) == {**{k: [*now[k][:2], 0, 0, 0] for k in now}, **{k: [*now[k][:2], *v[2:]] for k, v in old.items()}}


def test_when_a_gameweek_is_over():
    done = one_leg()
    assert ready.gameweek_over(done, DAY) == 17 and ready.gameweek_over(done, LAST) == 16 and ready.gameweek_over([], DAY) == 0
    assert ready.gameweek_over(done[:19] + unplayed(19), DAY) == 16  # one still to play
    assert ready.gameweek_over(done[:19] + unplayed(19, status="POSTPONED"), DAY) == 17
    assert ready.gameweek_over(done[:19] + unplayed(19, day="2027-02-10"), DAY) == 17
    early = [{**match(90, "2026-12-27", *PAIRS[0], 1, 0), "matchday": 25}] + unplayed(*range(9), day="2027-02-20", week=25)
    assert ready.gameweek_over(done + early, DAY) == 17  # a game brought forward doesn't finish its gameweek
    assert 90 not in [m["id"] for m in ready.uncounted(done + early, [], DAY, 17)]


def test_nothing_is_built_until_the_gameweek_is_over(bot, capsys):
    bot.matches = one_leg()[:19] + unplayed(19)
    bot.run("catchup")
    assert bot.kept()["games"] == list(range(10)) and bot.kept()["complete"] and bot.kept()["gameweek"] == 16
    bot.run("build")
    assert "No gameweek has finished since gameweek 16" in capsys.readouterr().out and not list(bot.out.glob(ready.PLAYER_REELS))
    bot.matches = one_leg()
    bot.run("build")
    assert list(bot.out.glob(ready.PLAYER_REELS))


def test_one_bad_match_holds_up_the_week(bot):
    bot.run("catchup")
    bot.stats = Stats(bot.matches, wrong=[23])
    with pytest.raises(SystemExit, match="odd"):
        bot.run("build")
    assert not list(bot.out.glob(ready.PLAYER_REELS))
    bot.stats = Stats([m for m in bot.matches if m["id"] != 24])
    with pytest.raises(SystemExit, match="not listed as finished"):
        bot.run("build")


def test_a_match_can_be_counted_without_player_figures(bot, monkeypatch, capsys):
    monkeypatch.setattr(config, "SKIP_PLAYER_FIGURES", {2, 23})
    bot.stats = Stats(bot.matches, wrong=[2, 23])
    bot.run("catchup")
    assert bot.kept()["complete"] and 2 in bot.kept()["games"] and "(match 2) without player figures" in capsys.readouterr().out
    bot.run("build")
    bot.run("publish")
    assert len(bot.reels) == 1 and 23 in bot.kept()["games"]
    missing = sum(sum(m["score"]["fullTime"].values()) for m in bot.matches if m["id"] in (2, 23))
    assert sum(p[2] for p in bot.kept()["players"].values()) == 60 - missing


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


def test_corrected_names_reach_saved_players(tmp_path):
    (tmp_path / ready.COUNTS).write_text(json.dumps({"season": 1, "complete": True, "players": {
        "1": ["Alysson Edward", "Aston Villa", 8, 0, 0], "2": ["John  McGinn", "Aston Villa", 2, 5, 0]}}))
    saved = players.load(tmp_path, [{"season": {"id": 1}}])
    assert saved["players"] == {"1": ["Alysson", "Aston Villa", 8, 0, 0], "2": ["John McGinn", "Aston Villa", 2, 5, 0]}
