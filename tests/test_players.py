import json
from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest

from bot import config, gameweek, instagram, players, ready, standings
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


def scorers(*rows):
    """(id, club number, goals, assists)"""
    return {"scorers": [{"player": {"id": n, "name": f"Player {n}"}, "team": {"name": CLUBS[c]}, "goals": g, "assists": a}
                        for n, c, g, a in rows]}


def before():
    return scorers(*[(n, n * 2, 3, 0) for n in range(10)], *[(50 + n, n * 2, 0, 3) for n in range(10)])


def after():
    """Each home scorer gets both goals; ten new players score the away goals. Assists go to the same people."""
    return scorers(*[(n, n * 2, 5, 0) for n in range(10)], *[(50 + n, n * 2, 0, 5) for n in range(10)],
                   *[(100 + n, n * 2 + 1, 1, None) for n in range(10)])


def saved(reply=None):
    return json.loads(json.dumps({"date": str(LAST), "season": None, **players.read_scorers(reply or before(), season()[:10])}))


def compare(now=None, was=None, matches=None):
    matches = matches or season()
    return players.compare(matches, players.read_scorers(now or after(), matches), was or saved(), DAY)


def boards(now=None, was=None, matches=None):
    return {b.title: b for b in players.make_boards(compare(now, was, matches)[0])}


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
    assert goals.old[0].game == "{} 2-1 {}".format(*PAIRS[int(goals.old[0].name.split()[1])])
    assert {(e.before, e.added) for e in found["Most assists"].new} == {(3, 2)}
    sheets = found["Clean sheets"]
    assert {(e.before, e.added, e.detail) for e in sheets.new} == {(1, 0, "2 games")}


def test_later_games_are_ignored_and_two_games_are_counted():
    extra = season() + [match(30, "2026-12-28", *PAIRS[0][::-1], 0, 0)]
    first = next(e for e in boards(matches=extra)["Clean sheets"].new if e.name == PAIRS[0][0])
    assert (first.before, first.added, first.game) == (1, 1, f"{PAIRS[0][0]}, 2 games")


def test_scorers_that_lag_behind_are_refused():
    with pytest.raises(NotReady, match="latest games"):
        boards(now=before())


def test_correction_is_not_shown_as_new_goals():
    now = after()
    now["scorers"][0]["goals"] = 8  # five more than last time, but the club only scored two
    now["scorers"][1]["goals"] = 2  # one taken away
    found = {e.name: (e.before, e.added) for e in boards(now=now)["Most goals"].new}
    assert found["Player 0"] == (6, 2) and found.get("Player 1", (2, 0)) == (2, 0)


def test_assists_need_players_without_goals():
    """Otherwise the list leaves out anyone who has only made goals."""
    now = after()
    now["scorers"] = [s for s in now["scorers"] if s["goals"]]
    now["scorers"][0]["assists"] = 9
    assert set(boards(now=now)) == {"Most goals", "Clean sheets"}


def test_list_cut_short_by_the_data_plan():
    short = scorers(*[(n, n * 2, 3, 0) for n in range(5)])
    assert not players.read_scorers(short, season()[:10])["all"] and players.read_scorers(before(), season()[:10])["all"]
    with pytest.raises(NotReady, match="no earlier total"):
        boards(was=saved(short))


def test_new_season_starts_from_nothing():
    old = {**saved(), "season": 1}
    matches = [{**m, "season": {"id": 2}} for m in season()[10:]]
    found, _ = players.compare(matches, players.read_scorers(scorers(*[(n, n * 2, 2, 0) for n in range(10)], *[
        (100 + n, n * 2 + 1, 1, 0) for n in range(10)]), matches), old, DAY)
    assert players.make_boards(found) == []  # nobody was on a list before, so there is nothing to compare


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
    (tmp_path / ready.COUNTS).write_text(json.dumps({"date": str(LAST)}))
    assert go() and not go(matches=season()[:17]) and not go(error=OSError())
    (tmp_path / ready.COUNTS).write_text(json.dumps({"date": str(DAY)}))
    assert not go()


def test_first_run_saves_totals_then_the_next_posts(tmp_path, monkeypatch):
    replies = {"matches": {"matches": season()[:10]}, "scorers": before()}
    today, sent = [LAST], []
    monkeypatch.setattr(players.data.Client, "get", lambda self, path, **k: replies[path])
    monkeypatch.setattr(players.PlayerReel, "save", lambda self, path: path.write_bytes(b"video"))
    monkeypatch.setattr(ready, "reel_day", lambda now=None: today[0])
    monkeypatch.setattr(instagram.Instagram, "publish_reel", lambda self, *a: sent.append(a) or "99")
    slides, down = [], [True]

    def post_slides(self, urls, caption, ai):
        if down[0]:
            raise instagram.InstagramError("slides")
        slides.append((urls, caption, ai))
        return "88"
    monkeypatch.setattr(instagram.Instagram, "publish", post_slides)
    monkeypatch.setenv("INSTAGRAM_TOKEN", "t")
    out, posts = tmp_path / "build", tmp_path / "posts"

    def run(command):
        monkeypatch.setattr("sys.argv", ["players", command, "--out", str(out), "--posts", str(posts), "--image-base", "https://x/sha/"])
        players.main()

    def kept():
        return json.loads((posts / ready.COUNTS).read_text())["date"]
    run("check")
    run("build")
    assert not posts.exists()  # looking alone saves nothing
    run("publish")
    assert not sent and kept() == str(LAST)

    today[0] = DAY
    replies.update(matches={"matches": season()}, scorers=after())
    run("build")
    monkeypatch.setattr(instagram.Instagram, "publish_reel", lambda self, *a: (_ for _ in ()).throw(instagram.InstagramError("no")))
    with pytest.raises(instagram.InstagramError):
        run("publish")
    assert kept() == str(LAST)  # a failed post doesn't lose the week
    monkeypatch.setattr(instagram.Instagram, "publish_reel", lambda self, *a: sent.append(a) or "99")
    with pytest.raises(instagram.InstagramError, match="slides"):
        run("publish")
    assert kept() == str(LAST) and len(sent) == 1  # the Reel went out, and the slides are tried again
    down[0] = False
    run("publish")
    run("publish")
    urls, caption, ai = slides[0]
    assert len(slides) == 1 and not ai and caption.startswith("Premier League gameweek round-up: 27 Dec\n")
    assert urls == [f"https://x/sha/posts/2026-12-28/gameweek/0{n}.jpg" for n in range(2)] + ["https://x/sha/assets/follow.jpg"]
    assert all((out / u.split("sha/")[1]).exists() for u in urls[:-1])
    record = json.loads((posts / str(DAY) / "players.json").read_text())
    assert len(sent) == 1 and record["media_id"] == "99" and len(record["games"]) == 10 and kept() == str(DAY)
    run("build")
    assert [f.name for f in out.iterdir()] == ["posts"]  # nothing new, and nothing old left to publish

    replies["matches"] = {"matches": season() + [match(41, "2026-12-29", *PAIRS[1], 0, 0, "IN_PLAY")]}
    with pytest.raises(SystemExit, match="started today"):
        run("build")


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
    unknown = Entry("C", "Arsenal", 0, 1, "", "", guessed=True)
    with pytest.raises(NotReady, match="too few players"):
        gameweek.added({"Most goals": [unknown]}, {"Arsenal": 3})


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
