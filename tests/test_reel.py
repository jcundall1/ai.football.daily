import json
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from bot import clubs, config, instagram, ready, reel, standings
from test_bot import server  # noqa: F401  (a fixture)

LONDON = ZoneInfo("Europe/London")
CLUBS = [club.name for _, club in clubs.CLUBS]
DAY = date(2026, 12, 26)


def match(id, day, home, away, a, b, status="FINISHED"):
    return {"id": id, "utcDate": f"{day}T15:00:00Z", "status": status, "homeTeam": {"name": home}, "awayTeam": {"name": away},
            "score": {"fullTime": {"home": a, "away": b}}}


def season():
    """Two earlier rounds, then five games on the 26th and one the day after."""
    pairs = list(zip(CLUBS[::2], CLUBS[1::2]))
    played = [match(n, "2026-12-01", h, a, n % 4, n % 3) for n, (h, a) in enumerate(pairs)]
    played += [match(20 + n, "2026-12-08", a, h, n % 3, n % 2) for n, (h, a) in enumerate(pairs)]
    played += [match(40 + n, DAY, h, a, *score) for n, ((h, a), score) in
               enumerate(zip(pairs, [(4, 0), (2, 1), (2, 2), (3, 2), (0, 2)]))]
    return played + [match(60, "2026-12-27", *pairs[7], 5, 0), match(61, "2026-12-28", *pairs[8], None, None, "TIMED")]


def table(matches):
    """An independent sum, in the shape football-data.org sends."""
    rows = {c: dict(team={"name": c}, playedGames=0, goalDifference=0, goalsFor=0, points=0) for c in CLUBS}
    for m in matches:
        a, b = m["score"]["fullTime"]["home"], m["score"]["fullTime"]["away"]
        if a is None:
            continue
        for team, f, g in ((m["homeTeam"], a, b), (m["awayTeam"], b, a)):
            row = rows[team["name"]]
            row["playedGames"] += 1
            row["goalDifference"] += f - g
            row["goalsFor"] += f
            row["points"] += (f > g) * 3 + (f == g)
    order = sorted(rows.values(), key=lambda r: (-r["points"], -r["goalDifference"], -r["goalsFor"], r["team"]["name"]))
    return [{"type": "TOTAL", "table": order}]


def figures(rows):
    return {r.club: (r.played, r.difference, r.scored, r.points) for r in rows}


def expected(matches):
    return figures(standings.official(table(matches)))


def make(matches=None, day=DAY):
    matches = matches or season()
    return reel.TableReel(*standings.before_and_after(matches, table(matches), ready.new_games(matches, day, set()), day),
                          "26 December 2026")


def test_before_and_after_ignore_later_games():
    earlier = [m for m in season() if m["utcDate"] < "2026-12-26"]
    video = make()
    assert [g.id for g in video.games] == [40, 41, 42, 43, 44]
    assert figures(video.before) == expected(earlier)
    assert figures(video.after) == expected(earlier + [m for m in season() if m["id"] in range(40, 45)])
    order = [(-r.points, -r.difference, -r.scored) for r in video.before]
    assert order == sorted(order)


def test_every_column_updates_after_each_game():
    video = make()
    so_far = [m for m in season() if m["utcDate"] < "2026-12-26"]
    for n, game in enumerate(video.games):
        start = video.INTRO + n * video.each
        assert figures(video.rows_at(start + video.land - 0.01)[0].values()) == expected(so_far)
        so_far += [m for m in season() if m["id"] == game.id]
        rows, latest = video.rows_at(start + video.land + 0.01)
        assert figures(rows.values()) == expected(so_far) and set(latest) == {game.home, game.away}


def test_table_that_lags_behind_the_results_is_refused():
    stale = table([m for m in season() if m["id"] != 44])
    with pytest.raises(standings.NotReady, match="doesn't match"):
        standings.before_and_after(season(), stale, [40, 41], DAY)


def test_points_deduction_is_allowed():
    official = table(season())
    official[0]["table"][0]["points"] -= 6
    _, before, after = standings.before_and_after(season(), official, [40, 41, 42, 43, 44], DAY)
    assert len(before) == len(after) == 20


def test_games_already_shown_or_too_old_are_left_out():
    games = [match(1, "2026-12-23", "A", "B", 1, 0), match(2, "2026-12-24", "A", "B", 1, 0),
             match(3, "2026-12-25", "A", "B", 1, 0), match(4, DAY, "A", "B", 1, 0)]
    assert ready.new_games(games, DAY, {3}) == [2, 4]
    assert ready.new_games(games[:3], DAY, set()) == []  # nobody played that day


def test_when_the_reel_goes_ahead(tmp_path):
    now = datetime(2026, 12, 27, 8, 7, tzinfo=LONDON)
    asked = []

    def fetch(when, token, back):
        asked.append((when.date() - timedelta(days=back), when.date()))
        return season()
    go = lambda **k: ready.decide_reel(now, tmp_path, k.get("on", True), k.get("token", "t"), k.get("fetch", fetch))[0]
    assert not go(on=False) and not go(token="") and not asked
    assert go() and asked == [(date(2026, 12, 24), DAY)]

    def broken(*a, **k):
        raise OSError
    assert not go(fetch=broken)
    (tmp_path / "2026-12-26").mkdir()
    (tmp_path / "2026-12-26" / "reel.json").write_text('{"games": [40]}')
    assert not go()


def test_caption_names_climbers_and_scores():
    video = make()
    lines = reel.make_caption(video).split("\n")
    assert lines[0] == "Premier League table update, 26 December 2026"
    assert "{} 4-0 {}".format(*CLUBS[:2]) in lines and " up from " in lines[1]
    assert lines[-1].startswith("#PremierLeague ") and len(lines[-1].split()) == config.MAX_HASHTAGS
    assert [reel.ordinal(n) for n in (1, 2, 3, 4, 11, 12, 13, 20)] == "1st 2nd 3rd 4th 11th 12th 13th 20th".split()


def test_every_moment_can_be_drawn():
    pairs = list(zip(CLUBS[:10], CLUBS[10:]))
    full = make([match(n, DAY, h, a, n % 5, n % 3) for n, (h, a) in enumerate(pairs)])
    for video in (make(), full):
        assert video.length < 24
        for step in range(int(video.length * 2) + 1):
            assert video.frame(min(step / 2, video.length)).size == (1080, 1920)


def test_build_then_publish(tmp_path, monkeypatch):
    replies = {"matches": {"matches": season()}, "standings": {"standings": table(season())}}
    monkeypatch.setattr(reel.data.Client, "get", lambda self, path, **k: replies[path])
    monkeypatch.setattr(reel.TableReel, "save", lambda self, path: path.write_bytes(b"video"))
    monkeypatch.setattr(ready, "reel_day", lambda now=None: DAY)
    sent = []
    monkeypatch.setattr(instagram.Instagram, "publish_reel", lambda self, *a: sent.append(a) or "99")
    monkeypatch.setenv("INSTAGRAM_TOKEN", "t")
    flags = ["--out", str(tmp_path / "build"), "--posts", str(tmp_path / "posts")]

    def run(command):
        monkeypatch.setattr("sys.argv", ["reel", command] + flags)
        reel.main()
    run("build")
    assert not (tmp_path / "posts").exists()  # building alone records nothing
    run("publish")
    run("publish")
    record = json.loads((tmp_path / "posts/2026-12-26/reel.json").read_text())
    assert len(sent) == 1 and record["media_id"] == "99" and record["games"] == [40, 41, 42, 43, 44]
    run("build")  # everything has been shown, and the old video must not be left to publish
    assert not list((tmp_path / "build").iterdir())
    replies["standings"] = {"standings": table(season()[:-3])}
    (tmp_path / "posts/2026-12-26/reel.json").unlink()
    with pytest.raises(SystemExit, match="No Reel yet"):
        run("build")


def test_video_goes_straight_to_instagram(server, tmp_path):  # noqa: F811
    def respond(method, path, form, raw):
        if path == "/me/assigned_instagram_accounts":
            return 200, {"data": [{"id": "7", "username": "x"}]}
        if method == "GET":
            return 200, {"data": []} if path == "/7/media" else {"status_code": "FINISHED"}
        return 200, {"id": "9" if path == "/7/media_publish" else "5"}
    server.respond = respond
    video = tmp_path / "v.mp4"
    video.write_bytes(b"12345")
    account = instagram.Instagram("tok", server.url, 0, upload=server.url + "/up")
    assert account.publish_reel(video, "Table, 1 May", 1500) == "9"
    posts = [c for c in server.calls if c[0] == "POST"]
    assert [p[1] for p in posts] == ["/7/media", "/up/5", "/7/media_publish"]
    assert posts[0][2] == {"media_type": "REELS", "upload_type": "resumable", "caption": "Table, 1 May",
                           "share_to_feed": "true", "thumb_offset": "1500"}
    headers = posts[1][4]
    assert posts[1][3] == "12345" and headers["file_size"] == "5" and headers["offset"] == "0"
    assert headers["Authorization"] == "OAuth tok"
    server.respond = lambda m, p, f, r: (400, {"debug": "bad"}) if p == "/up/5" else respond(m, p, f, r)
    with pytest.raises(instagram.InstagramError, match="refused"):
        account.publish_reel(video, "Table, 1 May", 1500)


def test_real_video(tmp_path, monkeypatch):
    pytest.importorskip("imageio_ffmpeg")
    video = make()
    monkeypatch.setattr(video, "length", 0.5)
    video.save(tmp_path / "v.mp4")
    assert b"ftyp" in (tmp_path / "v.mp4").read_bytes()[:12]
