from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import pytest

from bot import cards, clubs, config, data
from bot.__main__ import make_caption

NOW = datetime(2026, 12, 26, 18, 23, tzinfo=ZoneInfo("Europe/London"))


def match(id, when, status="FINISHED", home=2, away=1):
    return {"id": id, "utcDate": when, "status": status, "homeTeam": {"name": f"Home {id} FC", "shortName": f"Home {id}"},
            "awayTeam": {"name": f"Away {id} FC", "shortName": None}, "score": {"fullTime": {"home": home, "away": away}}}


STANDINGS = [{"type": "TOTAL", "table": [
    {"position": n, "team": {"name": "Wolverhampton Wanderers Football Club"}, "playedGames": 17, "goalDifference": 10 - n,
     "points": 40 - n} for n in range(1, 21)]}]


def test_results_table_and_fixtures():
    matches = [match(1, "2026-12-26T15:00:00Z"), match(2, "2026-12-25T20:00:00Z", home=0, away=0),
               match(3, "2026-12-24T20:00:00Z"),  # too old
               match(8, "2026-12-27T12:00:00Z"),  # later, as when testing an earlier date
               match(4, "2026-12-26T17:30:00Z", "IN_PLAY"), match(5, "2026-12-27T14:00:00Z", "TIMED"),
               match(6, "2026-12-27T15:00:00Z", "POSTPONED"), match(7, "2026-12-28T15:00:00Z", "TIMED")]
    results, table, fixtures = data.make_boards(matches, STANDINGS, set(), NOW)
    assert results.rows == [("Home 2", "0-0", "Away 2 FC"), ("Home 1", "2-1", "Away 1 FC")]
    assert table.rows[0][2:] == ("17", "+9", "39") and table.rows[19][3] == "-10" and table.rows[9][3] == "0"
    assert fixtures.rows == [("Home 5", "14:00", "Away 5 FC")] and fixtures.headline == "Sunday's fixtures"


def test_results_are_not_repeated():
    assert data.make_boards([match(1, "2026-12-26T15:00:00Z")], STANDINGS, {"match:1"}, NOW) == []


def test_kick_offs_use_british_summer_time():
    now = datetime(2027, 4, 9, 19, 23, tzinfo=ZoneInfo("Europe/London"))
    board, = data.make_boards([match(1, "2027-04-10T14:00:00Z", "TIMED")], [], set(), now)
    assert board.rows[0][1] == "15:00"


@pytest.mark.parametrize("matches, waits", [
    ([], True), ([match(1, "2026-12-26T15:00:00Z", "TIMED")], True),  # an incomplete reply
    ([match(1, "2026-12-29T15:00:00Z", "TIMED")], False)])  # really no football
def test_an_incomplete_reply_is_not_a_day_without_football(monkeypatch, matches, waits):
    monkeypatch.setenv("FOOTBALL_DATA_TOKEN", "x")
    monkeypatch.setattr(data.Client, "get", lambda self, path, **k: {"matches": matches, "standings": []})
    late = NOW.replace(hour=23, minute=23)
    assert data.collect(set(), late) == []  # by hand, nothing is recorded anyway
    if waits:
        with pytest.raises(data.NotYet):
            data.collect(set(), late, scheduled=True)
    else:
        assert data.collect(set(), late, scheduled=True) == []


def test_no_token_or_failure_falls_back(monkeypatch):
    monkeypatch.delenv("FOOTBALL_DATA_TOKEN", raising=False)
    assert data.collect(set(), NOW) == []
    monkeypatch.setenv("FOOTBALL_DATA_TOKEN", "x")
    monkeypatch.setattr(config, "DATA_URL", "http://127.0.0.1:9")
    assert data.collect(set(), NOW) == []


def test_slides_and_caption(tmp_path):
    boards = data.make_boards([match(n, "2026-12-26T15:00:00Z") for n in range(10)], STANDINGS, set(), NOW)
    assert len(cards.render(boards, "26 December 2026", tmp_path)) == 4
    caption = make_caption(boards, "26 December 2026")
    assert "Football-Data" not in caption and "AI" not in caption


class Reply:
    def __init__(self, status=200, **headers):
        self.status_code, self.headers = status, {k.replace("_", "-"): v for k, v in headers.items()}

    def raise_for_status(self):
        if self.status_code >= 400:
            raise data.requests.HTTPError(str(self.status_code))

    def json(self):
        return {"ok": True}


def run(monkeypatch, replies, requests_to_make):
    """Returns the waits made and how many replies were used."""
    monkeypatch.setenv("FOOTBALL_DATA_TOKEN", "x")
    queue, waits = list(replies), []
    monkeypatch.setattr(data.requests, "get", lambda *a, **k: queue.pop(0))
    client = data.Client(sleep=waits.append)
    for _ in range(requests_to_make):
        client.get("matches")
    return waits, len(replies) - len(queue)


def test_no_wait_while_requests_remain(monkeypatch):
    plenty = Reply(X_Requests_Available="9", X_RequestCounter_Reset="60")
    assert run(monkeypatch, [plenty, plenty], 2) == ([], 2)


@pytest.mark.parametrize("header", ["X_Requests_Available", "X_RequestsAvailable"])
def test_waits_for_reset_when_requests_run_out(monkeypatch, header):
    assert run(monkeypatch, [Reply(**{header: "0"}, X_RequestCounter_Reset="23"), Reply()], 2) == ([24], 2)


def test_retries_after_429_then_gives_up(monkeypatch):
    limited = Reply(429, X_RequestCounter_Reset="10")
    assert run(monkeypatch, [limited, Reply()], 1) == ([11], 2)
    with pytest.raises(data.requests.HTTPError):
        run(monkeypatch, [limited] * 3, 1)


def test_does_not_wait_for_hours(monkeypatch):
    with pytest.raises(ValueError, match="resets in"):
        run(monkeypatch, [Reply(429, X_RequestCounter_Reset="86400")], 1)


def results(*rows):
    return data.Board("Results", "Latest results", "", list(rows), [])


def test_cover_picks_the_biggest_result():
    assert cards.ranked_matches([results(("Leeds", "1-0", "Hull"), ("Brighton", "4-0", "Ipswich"))])[0][0] == "Brighton"


def fixtures_only(places):
    """Three matches tomorrow in kick-off order, with `places` as each match's (home, away) league positions."""
    matches = [match(n, f"2026-12-27T1{n}:00:00Z", "TIMED") for n in (2, 5, 7)]
    table = [{"position": place, "team": m[side]} for m, pair in zip(matches, places)
             for side, place in zip(("homeTeam", "awayTeam"), pair)]
    return data.make_boards(matches, [{"type": "TOTAL", "table": table}] if places else [], set(), NOW)


@pytest.mark.parametrize("places, order", [
    ([(7, 5), (17, 3), (8, 2)], [7, 2, 5]),  # highest-placed pair first
    ([(9, 9), (8, 2), (6, 4)], [7, 5, 2]),  # level totals: later kick-off first
    ([], [7, 5, 2])])  # no table: latest kick-off first
def test_fixture_cover_picks_the_highest_placed_teams(places, order, tmp_path):
    boards = fixtures_only(places)
    assert [row[0] for row in cards.ranked_matches(boards)] == [f"Home {n}" for n in order]
    assert [b.category for b in boards] == ["Fixtures"]  # no table slide
    assert [row[1] for row in boards[0].rows] == ["12:00", "15:00", "17:00"]  # the list stays in kick-off order
    assert len(cards.render(boards, "26 December 2026", tmp_path)) == 3


def test_level_fixtures_prefer_tv_then_the_latest_kick_off():
    rows = [("A", "12:30", "B"), ("C", "15:00", "D"), ("E", "17:30", "F"), ("G", "20:00", "H"), ("I", "TBC", "J")]
    channels = ["TNT Sports", "Not live on TV", "", "Not live on TV", ""]  # "" is live, on a channel we can't be sure of
    board = data.Board("Fixtures", "", "", rows, [], channels)
    assert [row[0] for row in cards.ranked_matches([board])] == ["E", "A", "I", "G", "C"]


def test_level_results_stay_in_kick_off_order():
    rows = [("Leeds", "1-0", "Hull"), ("Arsenal", "0-1", "Fulham")]
    assert cards.ranked_matches([results(*rows)]) == rows


@pytest.mark.parametrize("name, expected", [
    ("Manchester United FC", "Man United"), ("Man City", "Man City"), ("Nottingham", "Nott'm Forest"),
    ("Tottenham", "Spurs"), ("Brighton Hove", "Brighton"), ("New Town FC", "New Town FC")])
def test_club_names(name, expected):
    assert clubs.find(name).name == expected


EVERY = [club for _, club in clubs.CLUBS]


def test_every_kit_is_listed_and_readable():
    assert len(EVERY) == 20
    for club in EVERY:
        for kit in (club.home, club.away, club.third):
            assert clubs.contrast(kit.main, kit.ink) >= 3, (club.name, kit)


def test_no_fixture_clashes():
    for home in EVERY:
        for away in EVERY:
            if home is not away:
                # A few striped shirts leave no perfect option, but the choice must still be easy to tell apart
                assert clubs.difference(*clubs.kits(home, away)) >= 85, (home.name, away.name)


def test_visitors_change_only_when_they_clash(monkeypatch):
    arsenal, united, chelsea = (clubs.find(n) for n in ("Arsenal", "Man United", "Chelsea"))
    assert clubs.kits(arsenal, chelsea) == (arsenal.home, chelsea.home)
    assert clubs.kits(arsenal, united) == (arsenal.home, united.away)
    monkeypatch.setitem(clubs.WORN, ("Arsenal", "Man United"), ("home", "third"))
    assert clubs.kits(arsenal, united) == (arsenal.home, united.third)


def test_full_news_day_with_long_headlines_fits(tmp_path):
    from bot.write import Story
    story = Story(headline="Wolverhampton Wanderers appoint former Bournemouth manager on long contract",
                  category="Manager", source_ids=[1, 2])
    assert len(cards.render([story] * 5, "24 December 2026", tmp_path)) == 6


def evening(hour, minute=23, day=26):
    return datetime(2026, 12, day, hour, minute, tzinfo=ZoneInfo("Europe/London"))


@pytest.fixture
def bot(monkeypatch, tmp_path):
    """Runs the real build and publish commands against pretend services."""
    import json
    from types import SimpleNamespace
    from bot import __main__ as main
    state = SimpleNamespace(status="FINISHED", down=False, posted=[], digests=0, matches=True, news=([], [], []))
    state.used, state.standings, state.season, state.more = [], [], None, []
    monkeypatch.setenv("FOOTBALL_DATA_TOKEN", "x")
    monkeypatch.setenv("INSTAGRAM_TOKEN", "x")

    def get(self, path, **params):
        if state.down:
            raise data.requests.ConnectionError("down")
        if path == "standings":
            return {"standings": state.standings}
        if state.season and not params:
            return {"matches": state.season}
        return {"matches": [{"id": 1, "utcDate": "2026-12-26T20:00:00Z", "status": state.status,
                             "homeTeam": {"name": "Newcastle"}, "awayTeam": {"name": "Man City"},
                             "score": {"fullTime": {"home": 2, "away": 1}}}] + state.more if state.matches else []}

    def digest(items, now, known):
        state.digests += 1
        return state.news

    class Insta:
        def __init__(self, token): pass

        def publish(self, urls, caption, ai):
            state.posted.append(caption)
            state.urls = urls
            return "99"
    monkeypatch.setattr(data.Client, "get", get)
    monkeypatch.setattr(main, "fetch", lambda now, token: get(None, "matches")["matches"])
    monkeypatch.setattr(main.news, "collect", lambda used, watched: state.used.append(used) or ["item"])
    monkeypatch.setattr(main.write, "todays_digest", digest)
    monkeypatch.setattr(main.instagram, "Instagram", Insta)
    real_today = main.today

    def run(now, scheduled=True, publish=True, news=False):
        monkeypatch.setattr(main, "today", lambda: real_today(now))
        flags = (["--scheduled"] if scheduled else []) + (["--news"] if news else [])
        for command in [["build"] + flags] + ([["publish", "--image-base", "http://x"] + flags] if publish else []):
            monkeypatch.setattr("sys.argv", ["bot"] + command + ["--out", str(tmp_path)])
            main.main()
        return len(state.posted)
    state.run = run
    state.saved = lambda day="2026-12-26": json.loads((tmp_path / day / "post.json").read_text())
    return state


def test_posts_once_after_the_last_match(bot):
    bot.status = "IN_PLAY"
    assert bot.run(evening(18)) == bot.run(evening(21, 53)) == 0
    bot.status = "FINISHED"
    assert bot.run(evening(22)) == bot.run(evening(22, 53)) == bot.run(evening(23)) == 1


def test_an_outage_means_no_match_post_and_no_claude(bot):
    bot.down = True
    bot.run(evening(18))
    bot.run(evening(23))
    assert bot.digests == 0 and not bot.posted
    bot.down = False
    assert bot.run(evening(22, day=27)) == 1 and "Newcastle 2-1 Man City" in bot.posted[0]  # the next post catches up


def test_an_outage_late_at_night_is_tried_again(bot):
    from bot import ready
    bot.down = True
    assert bot.run(evening(23)) == 0
    bot.down = False
    assert bot.run(evening(3, 9, day=27)) == 1 and bot.saved()["scheduled"]
    bot.run(evening(23, day=28))
    assert bot.saved("2026-12-28")["images"] == []  # a day without football is still recorded, so it's only checked once


@pytest.mark.parametrize("scheduled", [True, False])
def test_a_table_that_lags_is_never_shown(bot, scheduled):
    from test_reel import season, table
    played = {"id": 1, "utcDate": "2026-12-26T20:00:00Z", "status": "FINISHED", "homeTeam": {"name": "Newcastle"},
              "awayTeam": {"name": "Man City"}, "score": {"fullTime": {"home": 2, "away": 1}}}
    earlier = season()[:20]
    bot.season = earlier + [played]
    rows = {"behind": table(earlier), "right": table(bot.season)}
    for group in rows.values():
        for place, row in enumerate(group[0]["table"], 1):
            row["position"] = place

    def categories(day="2026-12-26"):
        return [story["category"] for story in bot.saved(day)["stories"]]
    bot.standings = rows["behind"]
    if scheduled:
        assert bot.run(evening(22)) == 0  # a later run could do better
        bot.standings = rows["right"]
        assert bot.run(evening(22, 53)) == 1 and categories() == ["Results", "Table"]
    else:
        bot.run(evening(22), scheduled=False, publish=False)
        assert categories() == ["Results"]
        assert bot.run(evening(23)) == 1 and categories() == ["Results"]  # too late to wait any longer


def test_no_early_post_by_hand(bot):
    bot.status = "TIMED"
    bot.more = [match(2, "2026-12-27T15:00:00Z", "TIMED")]  # tomorrow's fixtures are ready to post
    with pytest.raises(SystemExit, match="1 of today's matches not finished"):
        bot.run(evening(12), scheduled=False)
    bot.status = "FINISHED"
    assert not bot.posted and bot.run(evening(22)) == 1  # the evening's post is unaffected
    assert "Newcastle 2-1 Man City" in bot.posted[0]


def test_posting_by_hand_after_the_last_match(bot):
    assert bot.run(evening(22), scheduled=False) == 1


def test_news_goes_out_on_a_matchday_as_well(bot, tmp_path):
    from bot.news import Item
    from bot.write import Story
    items = [Item(1, "A", "x", "", "http://a", ""), Item(2, "B", "x", "", "http://b", "")]
    bot.news = items, [Story(headline="Everton sign a goalkeeper", category="Transfer", source_ids=[1, 2])], []
    assert bot.run(evening(17, 7), news=True) == bot.run(evening(17, 37), news=True) == 1
    assert bot.digests == 1 and bot.posted[0].startswith("Premier League news, 26 December 2026\nEverton sign")
    assert bot.urls[0].endswith("/2026-12-26/news/00.jpg") and (tmp_path / "2026-12-26/news/00.jpg").exists()
    assert bot.run(evening(22)) == 2 and bot.posted[1].startswith("Premier League results, 26 December 2026")
    assert bot.urls[0].endswith("/2026-12-26/00.jpg") and bot.saved()["ai"] is False
    bot.run(evening(17, 7, day=27), news=True)
    assert bot.used == [set(), {i.key for i in items}]  # match posts in between don't push out yesterday's news


def test_the_talking_point_is_a_post_of_its_own(bot, tmp_path):
    from bot.news import Item
    from bot.ready import decide_news
    from bot.write import Story
    items = [Item(1, "A", "x", "", "http://a", ""), Item(2, "B", "x", "", "http://b", "")]
    fact = Story(headline="Everton sign a goalkeeper", category="Transfer", source_ids=[1])
    question = Story(headline="Should Hull have had a penalty?", category="Talking point", source_ids=[2])

    def go(day, minute=7):
        return decide_news(evening(17, minute, day=day), tmp_path, True)[0]
    bot.news = items, [fact, question], []
    assert go(26) and bot.run(evening(17, 7), news=True) == 1 and go(26)  # one post in each run
    assert bot.run(evening(17, 37), news=True) == bot.run(evening(18, 7), news=True) == 2 and not go(26)
    assert bot.digests == 1 and "?" not in bot.posted[0]
    assert bot.posted[1].startswith("Premier League talking point, 26 December 2026\nShould Hull have had a penalty?")
    assert bot.urls == ["http://x/" + tmp_path.name + "/2026-12-26/talk/00.jpg", "http://x/assets/follow.jpg"]

    bot.news = items, [question], []  # no news, so the talking point goes straight out
    assert bot.run(evening(17, 7, day=27), news=True) == 3 and not go(27)
    assert bot.used[-1] == {i.key for i in items}  # neither post's stories are used again

    bot.news = items, [fact, question], []  # by hand, each run posts one, and automatic runs then leave the day alone
    assert bot.run(evening(12, day=28), scheduled=False, news=True) == 4 and not go(28)
    assert bot.run(evening(13, day=28), scheduled=False, news=True) == 5 and bot.digests == 3
    bot.run(evening(12, day=29), scheduled=False, publish=False, news=True)  # a test build doesn't count
    assert go(29) and bot.run(evening(17, 7, day=29), news=True) == 6

    bot.news = items, [], []
    assert bot.run(evening(17, 7, day=30), news=True) == 6 and not go(30)


def test_an_injured_player_is_followed_until_the_return_is_posted(bot, tmp_path):
    from bot.__main__ import injured
    from bot.news import Item
    from bot.write import Story
    items = [Item(1, "A", "x", "", "http://a", ""), Item(2, "B", "x", "", "http://b", "")]

    def post(day, *stories, back=(), publish=True):
        bot.news = items, list(stories), list(back)
        bot.run(evening(17, 7, day=day), news=True, publish=publish)

    def out(day):
        return [p["name"] for p in injured(tmp_path, evening(17, day=day).date())]
    (tmp_path / "injured.json").write_text('{"players": [{"name": "Reece James", "club": "Chelsea"}, {"name": "Chris Wood", "club": "Nott\'m Forest"}]}')
    assert out(20) == ["Reece James", "Chris Wood"]
    hurt = Story(headline="Arsenal lose Saka to a knee injury", category="Injury", source_ids=[1, 2], player="Bukayo Saka")
    post(20, hurt, publish=False)
    assert "Bukayo Saka" not in out(21)  # nobody saw it
    post(21, hurt)
    assert injured(tmp_path, evening(17, day=22).date())[-1] == {"name": "Bukayo Saka", "club": "Arsenal"}
    post(22, back=["Chris Wood"])  # one publisher has seen him play, so there is no story yet
    assert "Chris Wood" in out(24) and out(25) == ["Reece James", "Bukayo Saka"]
    post(26, Story(headline="Saka returns for Arsenal", category="Injury", source_ids=[1, 2], player="Bukayo Saka", returning=True))
    assert out(27) == ["Reece James"]


def test_an_injured_player_is_saved_with_the_right_club(bot, tmp_path):
    from bot.__main__ import injured
    from bot.news import Item
    from bot.write import Story
    bot.news = [Item(1, "A", "x", "", "http://a", "")], [Story(
        headline="Saka to miss Chelsea trip with knee injury", category="Injury", source_ids=[1], player="Bukayo Saka", club="Arsenal")], []
    bot.run(evening(17, 7), news=True)
    assert injured(tmp_path, evening(17, day=27).date()) == [{"name": "Bukayo Saka", "club": "Arsenal"}]


def test_older_news_is_kept_only_for_injured_players(monkeypatch):
    from types import SimpleNamespace
    from bot import config, news
    rows = [("Sesko back for Manchester United", 24), ("Sesko is a surname", 24), ("Benjamin Sesko plays", 22), ("New", 26)]
    feed = "<rss><channel>" + "".join(f"<item><title>{title}</title><link>http://x/{n}</link><pubDate>{day} Dec 2026 18:00:00 GMT</pubDate></item>"
                                      for n, (title, day) in enumerate(rows)) + "</channel></rss>"
    monkeypatch.setattr(config, "FEEDS", {"X": "http://x"})
    monkeypatch.setattr(news.requests, "get", lambda *a, **k: SimpleNamespace(content=feed.encode(), raise_for_status=lambda: None))
    now, sesko = datetime(2026, 12, 26, 20, tzinfo=timezone.utc), {"name": "Benjamin Šeško", "club": "Man United"}
    assert [i.title for i in news.collect(now=now)] == ["New"]
    items = news.collect(now=now, watched=[sesko])
    assert [i.title for i in items] == ["Sesko back for Manchester United", "New"]
    assert [i.title for i in news.shared(items, watched=[sesko])] == ["Sesko back for Manchester United"]


def test_the_starting_list_of_injured_players_is_usable():
    import json
    from bot import news
    players = json.loads((cards.ASSETS.parent / "posts" / "injured.json").read_text())["players"]
    assert len({p["name"] for p in players}) == len(players) and {p["club"] for p in players} <= {c.name for c in EVERY}
    assert all(news.about(news.Item(1, "A", f"{p['name']} is back", "", "", ""), p) for p in players)


def test_when_news_goes_ahead(tmp_path):
    import json
    from bot import ready
    now, folder = evening(17, 7), tmp_path / "2026-12-26" / "news"
    assert ready.decide_news(now, tmp_path, True)[0] and not ready.decide_news(now, tmp_path, False)[0]
    folder.mkdir(parents=True)
    (folder.parent / "post.json").write_text(json.dumps({"images": ["0"], "scheduled": True, "media_id": "9"}))
    assert ready.decide_news(now, tmp_path, True)[0]  # the match post doesn't count
    (folder / "post.json").write_text(json.dumps({"images": [], "scheduled": True, "media_id": None}))
    assert not ready.decide_news(now, tmp_path, True)[0]


def test_no_news_asks_claude_only_once(bot):
    assert bot.run(evening(17), news=True) == bot.run(evening(17, 37), news=True) == 0
    assert bot.digests == 1


def test_run_after_midnight_belongs_to_the_evening_before(bot):
    assert bot.run(evening(0, 20, day=27)) == 1
    assert bot.saved()["media_id"] == "99"


def test_test_build_is_never_posted_by_the_schedule(bot):
    bot.run(evening(12), scheduled=False, publish=False)
    assert bot.saved()["scheduled"] is False
    bot.status = "IN_PLAY"
    assert bot.run(evening(18)) == 0
    bot.status = "FINISHED"
    assert bot.run(evening(22)) == 1
    assert "Newcastle 2-1 Man City" in bot.posted[0]
    assert bot.urls[0].endswith("/2026-12-26/00.jpg") and bot.urls[-1] == "http://x/assets/follow.jpg"


def test_single_match_post_skips_the_results_list(tmp_path):
    assert cards.render([results(("Leeds", "1-0", "Hull"))], "x", tmp_path) == ["00.jpg", cards.FOLLOW]


def test_ready_made_images_match_the_current_colours():
    """If this fails, run `python -m bot artwork`."""
    from PIL import Image, ImageChops
    from bot import artwork
    images = artwork.everything()
    assert len(images) == 66
    assert {f"kits/{f.name}" for f in (cards.ASSETS / "kits").glob("*.png")} == {n for n in images if "/" in n}
    for name, image in images.items():
        saved = Image.open(cards.ASSETS / name).convert(image.mode)
        spread = ImageChops.difference(saved, image).getextrema()
        assert max(high for _, high in (spread if isinstance(spread[0], tuple) else [spread])) < 60, name


def test_scheduled_runs_stop_early(tmp_path):
    import json
    from bot import ready
    playing = [{"utcDate": "2026-12-26T20:00:00Z", "status": "IN_PLAY"}]
    done = [{"utcDate": "2026-12-26T20:00:00Z", "status": "FINISHED"}]

    def go(hour, matches, publishing=True):
        def fetch(now, token):
            if matches is None:
                raise OSError("down")
            return matches
        return ready.decide(evening(hour), tmp_path, publishing, "x", fetch)[0]
    assert [go(18, playing), go(22, done), go(23, playing), go(18, []), go(18, None), go(23, None)] == [
        False, True, True, True, False, True]
    folder = tmp_path / "2026-12-26"
    folder.mkdir()
    for post, publishing, expected in [
            ({"images": ["00.jpg"], "scheduled": True, "media_id": None}, True, True),  # publishing failed, so retry
            ({"images": ["00.jpg"], "scheduled": True, "media_id": None}, False, False),
            ({"images": [], "scheduled": True, "media_id": None}, True, False),
            ({"images": ["00.jpg"], "scheduled": True, "media_id": "9"}, True, False),
            ({"images": ["00.jpg"], "scheduled": False, "media_id": None}, True, True)]:  # only a test build
        (folder / "post.json").write_text(json.dumps(post))
        assert go(22, done, publishing) is expected


# Published UK listings for December 2026 and January 2027: date, home, away, kick-off, broadcaster
LISTINGS = """12-01 Coventry Ipswich 20:00 Sky|12-02 Chelsea Palace 19:30 Sky|12-02 Newcastle Man_United 20:15 Sky
12-03 Spurs Fulham 20:00 Sky|12-05 Chelsea Liverpool 12:30 TNT|12-05 Nott Brighton 17:30 Sky|12-05 Brentford Man_City 20:00 Sky
12-06 Everton Fulham 14:00 Sky|12-06 Newcastle Sunderland 14:00 Sky|12-06 Spurs Arsenal 16:30 Sky|12-12 Man_City Chelsea 17:30 Sky
12-13 Arsenal Bournemouth 14:00 Sky|12-13 Coventry Villa 16:30 Sky|12-13 Palace Man_United 19:00 TNT|12-14 Hull Spurs 20:00 Sky
12-19 Brentford Newcastle 12:30 TNT|12-19 Liverpool Spurs 17:30 Sky|12-20 Arsenal Man_United 16:30 Sky|12-21 Chelsea Villa 20:00 Sky
12-26 Villa Leeds 12:30 TNT|12-26 Everton Sunderland 15:00 None|12-26 Hull Liverpool 17:30 Sky|12-26 Newcastle Man_City 20:00 Sky
12-27 Coventry Chelsea 14:00 Sky|12-27 Man_United Nott 16:30 Sky|12-27 Palace Arsenal 19:00 Sky|01-16 Coventry Everton 12:30 TNT
01-16 Villa Man_United 17:30 Sky|01-17 Spurs Leeds 16:30 Sky|01-18 Brentford Brighton 20:00 Sky|01-23 Arsenal Newcastle 17:30 Sky
01-23 Brighton Man_City 20:00 TNT|01-24 Man_United Liverpool 16:30 Sky|01-25 Leeds Chelsea 20:00 Sky|01-30 Liverpool Everton 12:30 TNT
01-30 Chelsea Nott 17:30 Sky|01-31 Man_City Arsenal 16:30 Sky|02-01 Brentford Man_United 20:00 Sky"""


def listed():
    for n, line in enumerate(LISTINGS.replace("\n", "|").split("|")):
        day, home, away, kick_off, shown = line.split()
        year = 2026 if day.startswith("12") else 2027
        yield {"id": n, "utcDate": f"{year}-{day}T{kick_off}:00Z", "status": "TIMED", "shown": shown,
               "homeTeam": {"name": home.replace("_", " ")}, "awayTeam": {"name": away.replace("_", " ")}}


def test_channels_match_the_published_listings():
    from bot import tv
    names = {"Sky": tv.SKY, "TNT": tv.TNT, "None": tv.NONE}
    matches = list(listed())
    assert len(matches) == 38
    for m in matches:
        assert tv.channel(m, matches) == names[m["shown"]], m


def test_no_channel_is_claimed_when_unsure(monkeypatch):
    from bot import tv
    matches = [m for m in listed() if m["utcDate"][:10] in ("2027-01-23", "2027-01-24", "2027-01-25")]
    monkeypatch.setattr(tv, "TNT_PICKS", set())
    assert {tv.channel(m, matches) for m in matches} == {""}
    rearranged = {**matches[0], "utcDate": "2027-04-14T19:00:00Z"}
    assert tv.channel(rearranged, [rearranged]) == ""
    assert tv.channel({**matches[0], "status": "SCHEDULED"}, matches) == ""


def test_fixture_slides_carry_channels():
    boards = data.make_boards(list(listed()), [], set(), evening(18, day=25))
    assert boards[0].category == "Fixtures"
    assert boards[0].channels == ["TNT Sports", "Not live on TV", "Sky Sports", "Sky Sports"]


def test_earlier_date_posts_that_days_results_without_claude(bot, tmp_path, monkeypatch):
    from bot import __main__ as main
    monkeypatch.setattr(main, "today", lambda: evening(21, day=28))
    flags = ["--out", str(tmp_path), "--date", "2026-12-26"]
    for command in (["build"], ["publish", "--image-base", "http://x"]):
        monkeypatch.setattr("sys.argv", ["bot"] + command + flags)
        main.main()
    assert "26 December 2026" in bot.posted[0] and "/2026-12-26/00.jpg" in bot.urls[0]
    bot.matches = False
    monkeypatch.setattr("sys.argv", ["bot", "build", "--out", str(tmp_path), "--date", "2026-12-20"])
    main.main()
    assert bot.digests == 0 and not (tmp_path / "2026-12-20").exists()
    monkeypatch.setattr("sys.argv", ["bot", "build", "--date", "2026-12-28"])
    with pytest.raises(SystemExit):
        main.main()


def test_caption_names_clubs_scores_and_channels():
    boards = [results(("Leeds United", "1-0", "Hull City"), ("Brighton Hove", "4-0", "Ipswich Town"), ("Arsenal", "3-2", "Man United")),
              data.Board("Fixtures", "Sunday's fixtures", "", [("Fulham", "15:00", "Everton")], [], ["Not live on TV"])]
    lines = make_caption(boards, "26 December 2026").split("\n")
    assert lines[:2] == ["Premier League results, 26 December 2026", "Leeds 1-0 Hull City"]
    assert "15:00 Fulham v Everton (not live on TV)" in lines
    assert lines[-1] == "#PremierLeague #BHAFC #ITFC #Arsenal #MUFC"


@pytest.mark.parametrize("days, posted, line", [
    (["2026-12-27"], "27 December 2026", "Premier League results, 27 December 2026"),
    (["2026-12-27"], "28 December 2026", "Premier League results from Sunday 27 December 2026"),  # not the same as the 27th's
    (["2026-12-26", "2026-12-27"], "27 December 2026", "Premier League results, 26 and 27 December 2026"),
    (["2026-11-30", "2026-12-01"], "1 December 2026", "Premier League results, 30 November and 1 December 2026"),
    (["2026-12-31", "2027-01-01"], "1 January 2027", "Premier League results, 31 December 2026 and 1 January 2027"),
])
def test_caption_says_when_the_matches_were_played(days, posted, line):
    board = data.Board("Results", "Latest results", "", [("Coventry City", "1-3", "Chelsea")], [], days=days)
    assert make_caption([board], posted).split("\n")[0] == line


def test_results_from_the_day_before_are_dated_correctly(monkeypatch):
    boards = data.make_boards([match(1, "2026-12-25T15:00:00Z")], STANDINGS, set(), NOW)
    assert make_caption(boards, "26 December 2026").startswith("Premier League results from Friday 25 December 2026\n")
    notes, base = [], cards.base
    monkeypatch.setattr(cards, "base", lambda note, *more: notes.append(note) or base(note, *more))
    cards.match_cover(boards, "26 December 2026")
    assert notes == ["25 December 2026"]


def test_fixtures_only_caption():
    board = data.Board("Fixtures", "Saturday's fixtures", "", [("Aston Villa", "12:30", "Leeds United")], [], ["TNT Sports"])
    caption = make_caption([board], "25 December 2026")
    assert caption.startswith("Premier League fixtures, 25 December 2026\nSaturday's fixtures (UK times)\n12:30 Aston Villa v Leeds (TNT Sports)")


def test_every_club_has_a_hashtag():
    assert set(clubs.TAGS) == {club.name for club in EVERY}
    assert clubs.mentioned("Spurs sell striker as Manchester United wait") == ["Spurs", "Man United"]


def test_used_stories_are_recorded_without_links(monkeypatch):
    from types import SimpleNamespace
    from bot import config, news
    feed = b"""<rss><channel><item><title>Villa win</title><link>https://x.test/a?b=1</link>
    <pubDate>Sat, 26 Dec 2026 18:00:00 GMT</pubDate></item></channel></rss>"""
    monkeypatch.setattr(config, "FEEDS", {"X": "http://x"})
    monkeypatch.setattr(news.requests, "get", lambda *a, **k: SimpleNamespace(content=feed, raise_for_status=lambda: None))
    now = datetime(2026, 12, 26, 20, tzinfo=timezone.utc)
    [item] = news.collect(now=now)
    assert item.key.startswith("news:") and "x.test" not in item.key
    assert news.collect({item.key}, now) == []
