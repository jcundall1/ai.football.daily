import json
import threading
from datetime import date, datetime, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlparse

import anthropic
import pytest
from PIL import Image

from bot import cards, instagram, news, write
from bot.__main__ import known, make_caption, top_scorers


@pytest.fixture
def server():
    """A local stand-in for a web API. Tests set server.respond."""
    calls = []

    class Handler(BaseHTTPRequestHandler):
        def handle_any(self):
            raw = self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode()
            url = urlparse(self.path)
            form = {k: v[0] for k, v in parse_qs(url.query or raw).items()}
            calls.append((self.command, url.path, form, raw, self.headers))
            status, body = httpd.respond(self.command, url.path, form, raw)
            data = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        do_GET = do_POST = handle_any

        def log_message(self, *args):
            pass

    httpd = HTTPServer(("127.0.0.1", 0), Handler)
    httpd.calls, httpd.url = calls, f"http://127.0.0.1:{httpd.server_port}"
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield httpd
    httpd.shutdown()


def item(id=1, title="Ten-man Villa win 2-0 at Chelsea", text="Alysson scored twice on Monday.", source="BBC Sport"):
    return news.Item(id, source, title, text, f"https://example.test/{id}", "")


def story(**changes):
    return write.Story(**{"headline": "Ten-man Villa win at Chelsea", "category": "Record", "source_ids": [1, 2], "happened": "2026-12-24", **changes})


def two(text="Alysson scored twice on Monday.", other="Chelsea lost 2-0 to 10-man Villa."):
    return {1: item(text=text), 2: item(2, text=other, source="Sky Sports")}


def test_feed_drops_old_and_non_news_items():
    def entry(title, date):
        return f"<item><title>{title}</title><link>https://x.test/a?utm=1</link><pubDate>{date}</pubDate></item>"
    xml = "<rss><channel>" + entry("Villa win", "Mon, 21 Dec 2026 22:00:00 GMT") \
        + entry("Old", "Mon, 07 Dec 2026 22:00:00 GMT") \
        + entry("Football Weekly podcast", "Mon, 21 Dec 2026 22:00:00 GMT") + "</channel></rss>"
    found = news.parse_feed("BBC Sport", xml.encode(), datetime(2026, 12, 21, tzinfo=timezone.utc))
    assert [(i.title, i.link) for i in found] == [("Villa win", "https://x.test/a")]


@pytest.mark.parametrize("changes, reason", [
    ({}, None),
    ({"headline": "10-man Villa beat Chelsea"}, None),  # digits match number words
    ({"headline": "Villa sign 3 players"}, "numbers"),
    ({"headline": "Villa beat Chelsea 2-0"}, "match score"),
    ({"headline": "Was Villa's 2 \u2013 0 win deserved?", "category": "Talking point"}, "match score"),
    ({"headline": "Should Villa keep playing 3-4-3?", "category": "Talking point"}, "numbers"),  # not taken for a score
    ({"headline": "Follow @badguy for Villa news"}, "account name"),
    ({"headline": "Get Villa tickets at bit.ly/x"}, "web address"),
    ({"headline": "Get Villa tickets at example.co.uk"}, "web address"),
    ({"source_ids": [9]}, "source"),
    ({"source_ids": []}, "source"),
    ({"headline": "Villa could sign a striker"}, "not a confirmed fact"),
    ({"headline": "Who should start in goal for Villa?", "category": "Talking point"}, None),
    ({"headline": "Who might start in goal for Villa?", "category": "Talking point"}, None),
    ({"headline": "Should Villa be linked with Kane?", "category": "Talking point"}, "not a confirmed fact"),
    ({"headline": "Should Gomez have had to leave the pitch?", "category": "Talking point"}, "name the club"),
    ({"headline": "Where do Fulham need to improve the most?", "category": "Talking point"}, "too vague"),
    ({"headline": "What do Everton need to change to start winning again?", "category": "Talking point"}, "too vague"),
    ({"headline": "Who should start in goal for Villa?"}, "only a talking point"),
    ({"headline": "Villa need a new goalkeeper", "category": "Talking point"}, "only a talking point"),
    ({"headline": "Who should start in goal for Villa?", "category": "Talking point", "source_ids": [1]}, "only reported by"),
    ({"headline": "Emery confirms Watkins injury", "category": "Injury", "player": "Ollie Watkins", "club": "Aston Villa"}, None),
    ({"headline": "Watkins returns from injury", "category": "Injury", "player": "Ollie Watkins", "club": "Aston Villa"}, None),
    ({"headline": "Watkins returns from injury", "category": "Injury", "player": "Ollie Watkins"}, "which club"),
    ({"headline": "Watkins returns from injury", "category": "Injury", "player": "Ollie Watkins", "club": "Leeds"}, "which club"),  # not in the sources
    ({"headline": "Watkins returns from injury", "category": "Injury"}, "which player"),
    ({"headline": "Watkins still out injured", "category": "Injury"}, "not a new injury"),
    ({"headline": "Watkins remains out for Villa", "category": "Injury"}, "not a new injury"),
    ({"headline": "Villa win in May"}, None),  # the month, not a hedge
    ({"source_ids": [1]}, "only reported by BBC Sport"),
    ({"source_ids": [1, 3]}, "only reported by BBC Sport"),  # same publisher twice
    ({"headline": "Villa are 12 games unbeaten"}, "12"),  # only one publisher says 12
])
def test_story_checks(changes, reason):
    problem = write.problem_with(story(**changes), {**two(other="Unbeaten in 12."), 3: item(3)})
    assert problem is None if reason is None else reason in problem


def test_what_claude_is_told_about_injuries(tmp_path):
    today = date(2027, 1, 10)
    assert known(tmp_path, today) == {"recent_headlines": [], "injured_players": [], "injuries_already_posted": [], "leading_players": {}, "top_scorers": {}}
    for day, media_id in (("2027-01-08", "9"), ("2027-01-09", None)):
        (tmp_path / day / "news").mkdir(parents=True)
        (tmp_path / day / "news" / "post.json").write_text(json.dumps({"media_id": media_id, "scheduled": True, "stories": [
            {"headline": f"Injury {day}", "category": "Injury", "player": "P7", "returning": False}, {"headline": "Signed", "category": "Transfer"}]}))
    players = {f"arsenal|{n}": [f"P{n}", "Arsenal", n, 0, 0] for n in range(8)}
    (tmp_path / "player-totals.json").write_text(json.dumps({"players": players}))
    assert known(tmp_path, today) == {"recent_headlines": ["Injury 2027-01-08", "Signed"],  # the other post never went out
                               "injured_players": [{"name": "P7", "club": ""}],
                               "injuries_already_posted": ["Injury 2027-01-08"],
                               "leading_players": {"Arsenal": ["P7", "P6", "P5", "P4", "P3"]}, "top_scorers": {}}


def test_top_scorers_are_only_named_when_certain(tmp_path):
    def named(complete=True, day="2026-12-29"):
        rows = [["Haaland", "Man City", 15, 1, 0], ["Cherki", "Man City", 6, 9, 0], ["Saka", "Arsenal", 6, 0, 0], ["Havertz", "Arsenal", 5, 0, 0]]
        (tmp_path / "player-totals.json").write_text(json.dumps({"complete": complete, "date": day, "players": dict(enumerate(rows))}))
        return top_scorers(tmp_path, date(2027, 1, 2))
    assert named() == {"Man City": "Haaland"}  # Arsenal's is too close to call
    assert named(complete=False) == named(day="2026-12-20") == {}


def test_only_the_return_of_an_injured_player_is_news(server):
    def injury(player, returning):
        return story(headline="Villa forward news", category="Injury", player=player, club="Villa", returning=returning).model_dump()
    server.respond = lambda *a: claude_reply({"stories": [injury("Ollie Sesko", False), injury("Ollie Sesko", True), injury("New Man", False)],
                                              "back": ["Ollie Sesko", "Nobody Known", "Chris Wood"]})
    items = [item(text="Ollie Sesko is in the team."), item(2, text="Sesko starts for Villa.", source="Sky Sports")]
    known = {"injured_players": [{"name": "Ollie Šeško", "club": "Aston Villa"}, {"name": "Chris Wood", "club": "Nott'm Forest"}]}
    client = anthropic.Anthropic(api_key="test", base_url=server.url, max_retries=0)
    stories, back, _ = write.write_draft(items, client, EVENING, known)
    assert [(s.player, s.returning) for s in stories] == [("Ollie Šeško", True), ("New Man", False)]
    assert back == ["Ollie Šeško"]  # nothing in the news mentions the others


@pytest.mark.parametrize("text, blocked", [
    ("Out for 4-6 weeks", False), ("Banned for 2-3 matches", False), ("Signed for the 2026-27 season", False), ("Played 16-17 January", False),
    ("A fee of 5-6m", False), ("They lost 3 - 1", True), ("Won 10-0.", True), ("A 1-1 draw", True)])
def test_only_scores_are_taken_for_scores(text, blocked):
    assert bool(write.SCORE.search(text)) is blocked


@pytest.mark.parametrize("player, club, expected", [
    ("Saka", "Arsenal", "Bukayo Saka"),  # a surname becomes the full name
    ("Saka", "Chelsea", "Saka"),  # but not someone at another club
    ("Cole Palmer", "Chelsea", "Palmer"),  # already listed by surname, so the same player
    ("Kasey Palmer", "Hull City", "Kasey Palmer"),
    ("Benjamin Sesko", "Man United", "Benjamin \u0160e\u0161ko"),
    ("Jacob Murphy", "Newcastle", "Jacob Murphy"),  # shares a surname and club with a different player
    ("Murphy", "Newcastle", "Murphy")])  # could be either
def test_injured_players_keep_one_name(player, club, expected):
    known = {"injured_players": [{"name": "Palmer", "club": "Chelsea"}, {"name": "Benjamin \u0160e\u0161ko", "club": "Man United"}],
             "leading_players": {"Arsenal": ["Bukayo Saka"], "Newcastle": ["Alex Murphy", "Josh Murphy"]}}
    assert write.listed_name(player, club, known) == expected


@pytest.mark.parametrize("changes, reason", [
    ({"happened": "2026-12-22"}, None), ({"happened": "2026-12-21"}, "old news"), ({"happened": "2026-12-25"}, "yet"),
    ({"happened": None}, "when"), ({"happened": "last Sunday"}, "when"),
    ({"happened": "2026-12-20", "returning": True}, None), ({"happened": "2026-12-19", "returning": True}, "old news"),
    ({"happened": None, "category": "Talking point"}, None)])
def test_news_must_be_new(changes, reason):
    found = write.problem_with_age(story(**changes), EVENING.date())
    assert found is None if reason is None else reason in found


def test_old_news_is_dropped_and_claude_knows_the_date(server):
    drafted = [story(happened="2026-12-20"), story()]
    server.respond = lambda *a: claude_reply({"stories": [s.model_dump() for s in drafted], "back": []})
    client = anthropic.Anthropic(api_key="test", base_url=server.url, max_retries=0)
    assert write.write_draft(list(two().values()), client, EVENING)[0] == drafted[1:]
    server.respond = lambda *a: claude_reply({"verdicts": []})
    write.review(drafted[1:], list(two().values()), client, EVENING)
    for call in server.calls:
        sent = json.loads(call[3])
        assert json.loads(sent["messages"][0]["content"])["date"] == "Thursday 2026-12-24"
        assert "more than 2 days ago" in " ".join(sent["system"].split()) and "{" not in sent["system"]


def test_a_player_listed_by_one_name_needs_the_club():
    palmer = {"name": "Palmer", "club": "Chelsea"}
    assert not news.about(item(title="Kasey Palmer joins Luton", text=""), palmer)
    assert news.about(item(title="Palmer back for Chelsea", text=""), palmer)


def test_match_results_are_not_a_kind_of_story():
    with pytest.raises(ValueError):
        story(category="Result")


def test_copied_wording_is_rejected():
    source = item(text="Unai Emery has built a side that nobody in the league wants to face")
    copied = story(headline="Emery has built a side that nobody in the league wants to face")
    assert "too close" in write.problem_with(copied, {**two(), 1: source})


def test_shared_names_and_titles_are_not_copying():
    source = item(text="Real Betis sporting director Manu Fajardo is wanted")
    fine = story(headline="Real Betis sporting director Manu Fajardo joins Liverpool")
    assert write.problem_with(fine, {**two(), 1: source}) is None


def test_caption_credits_ai_but_names_no_publisher():
    caption = make_caption([story()], "1 May 2026")
    assert "written with AI" in caption and "BBC" not in caption


def claude_reply(payload):
    return 200, {"id": "msg_1", "type": "message", "role": "assistant", "model": "claude-opus-5-6",
                 "content": [{"type": "text", "text": json.dumps(payload)}], "stop_reason": "end_turn",
                 "stop_sequence": None, "usage": {"input_tokens": 1, "output_tokens": 1}}


def test_digest_keeps_only_stories_that_pass_both_checks(server):
    good, invented, unfair = story(), story(headline="Villa sign 5 players"), story(headline="Chelsea disgrace")
    replies = iter([
        {"stories": [s.model_dump() for s in (good, invented, unfair)], "back": []},
        {"verdicts": [{"story": 0, "ok": True, "reason": ""}, {"story": 1, "ok": False, "reason": "unfair"}]},
    ])
    server.respond = lambda *a: claude_reply(next(replies))
    client = anthropic.Anthropic(api_key="test", base_url=server.url, max_retries=0)
    items = list(two().values())
    known = {"injuries_already_posted": ["Saka injured"], "leading_players": {"Arsenal": ["Bukayo Saka"]}}
    assert write.review(write.write_draft(items, client, EVENING, known)[0], items, client, EVENING, known) == [good]
    sent = json.loads(server.calls[0][3])
    assert sent["model"] == "claude-opus-5-6" and sent["fallbacks"] == "default"
    assert sent["output_config"]["effort"] == "medium"
    assert sent["output_config"]["format"]["type"] == "json_schema"
    checked = json.loads(json.loads(server.calls[1][3])["messages"][0]["content"])
    drafted = json.loads(sent["messages"][0]["content"])
    assert len(drafted["items"]) == 2 and all(drafted[k] == checked[k] == v for k, v in known.items())
    assert [c["category"] for c in checked["stories"]] == ["Record", "Record"]  # so that it knows which are talking points


def test_slides_are_instagram_sized_jpegs(tmp_path):
    long = story(headline="Wolverhampton Wanderers and Brighton & Hove Albion agree Šeško deal",
                 category="Official decision")
    names = cards.render([long] * 5, "30 September 2026", tmp_path)
    assert len(names) == 6  # cover with the first story, the other four, follow
    assert names[-1] == cards.FOLLOW
    for name in names:
        with Image.open(cards.ASSETS.parent / name if "/" in name else tmp_path / name) as image:
            assert (image.format, image.size) == ("JPEG", (1080, 1350))


def fake_instagram(existing=(), accounts=("pldaily",), refuse_label=False):
    ids = iter(range(100, 200))

    def respond(method, path, form, raw):
        if path == "/me/assigned_instagram_accounts":
            return 200, {"data": [{"id": str(7 + n), "username": name} for n, name in enumerate(accounts)]}
        if path == "/7/media" and method == "GET":
            return 200, {"data": list(existing)}
        if refuse_label and "is_ai_generated" in form:
            return 400, {"error": {"message": "Unsupported parameter is_ai_generated", "code": 100}}
        if method == "GET":
            return 200, {"status_code": "FINISHED"}
        return 200, {"id": str(next(ids))}
    return respond


def test_publish_sequence(server):
    server.respond = fake_instagram()
    media = instagram.Instagram("tok", server.url, 0).publish(["https://x.test/0.jpg", "https://x.test/1.jpg"], "News, 1 May\n\nx")
    posts = [(path, form) for method, path, form, *_ in server.calls if method == "POST"]
    assert [p for p, _ in posts] == ["/7/media"] * 3 + ["/7/media_publish"]
    assert posts[0][1] == {"image_url": "https://x.test/0.jpg", "is_carousel_item": "true"}
    assert posts[2][1] == {"media_type": "CAROUSEL", "children": "100,101", "caption": "News, 1 May\n\nx",
                           "is_ai_generated": "true"}
    assert posts[3][1] == {"creation_id": "102"} and media == "103"


def test_rerun_does_not_post_twice(server):
    server.respond = fake_instagram([{"id": "55", "caption": "News, 1 May\n\nx"}])
    assert instagram.Instagram("tok", server.url, 0).publish(["https://x.test/0.jpg"], "News, 1 May\n\ny") == "55"
    assert not [c for c in server.calls if c[0] == "POST"]


def test_posts_without_ai_label_if_instagram_refuses_it(server):
    server.respond = fake_instagram(refuse_label=True)
    assert instagram.Instagram("tok", server.url, 0).publish(["https://x.test/0.jpg"], "c") == "102"


@pytest.mark.parametrize("accounts", [(), ("a", "b")])
def test_refuses_to_guess_the_account(server, accounts):
    server.respond = fake_instagram(accounts=accounts)
    with pytest.raises(instagram.InstagramError, match="expected one"):
        instagram.Instagram("tok", server.url, 0).account()


def test_api_errors_are_readable(server):
    server.respond = lambda *a: (400, {"error": {"message": "Bad token", "code": 190}})
    with pytest.raises(instagram.InstagramError, match=r"Bad token \(code 190\)"):
        instagram.Instagram("tok", server.url, 0).publish(["https://x.test/0.jpg"], "c")


EVENING = datetime(2026, 12, 24, 18, 23, tzinfo=timezone.utc)


def test_filter_keeps_only_stories_two_publishers_cover():
    lone = item(3, "Liverpool plan stadium expansion", "Anfield could gain 5,000 seats.", "The Standard")
    same = item(4, "Villa win 2-0 at Chelsea again", "Alysson scored twice.", "BBC Sport")
    assert [i.id for i in news.shared(list(two().values()) + [lone])] == [1, 2]
    assert news.shared([two()[1], same]) == []  # one publisher twice is not two


def test_shorten_keeps_whole_sentences():
    assert news.shorten("A short one.") == "A short one."
    assert news.shorten("Villa won at Chelsea. " * 60).endswith("Chelsea.")


@pytest.fixture
def claude(server):
    """Answers as writer or checker, counts calls, and fails the checker while `down` is set."""
    def respond(method, path, form, raw):
        checking = "last check before" in raw
        server.paid.append("check" if checking else "write")
        if checking and server.down:
            return 400, {"type": "error", "error": {"type": "invalid_request_error", "message": "x"}}
        return claude_reply({"verdicts": [{"story": 0, "ok": True, "reason": ""}]} if checking
                            else {"stories": [story().model_dump()], "back": []})
    server.paid, server.down, server.respond = [], False, respond
    server.client = anthropic.Anthropic(api_key="test", base_url=server.url, max_retries=0)
    return server


def test_repeat_run_reuses_stories(claude, tmp_path):
    items = list(two().values())
    first = write.todays_digest(items, EVENING, tmp_path, claude.client)
    assert first == write.todays_digest([], EVENING, tmp_path, claude.client) and first[1] == [story()]
    assert claude.paid == ["write", "check"]


def test_only_the_best_talking_point_is_kept_after_the_news(server):
    found = [story(headline=f"Should Villa rest player {n}?", category="Talking point") for n in "ABC"] + [story()]
    server.respond = lambda *a: claude_reply({"verdicts": [{"story": n, "ok": n != 0, "reason": ""} for n in range(4)]})
    client = anthropic.Anthropic(api_key="test", base_url=server.url, max_retries=0)
    assert write.review(found, list(two().values()), client, EVENING) == [found[3], found[1]]


def test_details_are_checked_one_by_one(server):
    details = ["He joined on Monday.", "He might play on Sunday.", "He cost 9 million pounds.", "He signed yesterday.", "He is a defender.", "x" * 120]
    drafted = [story(details=details), story(headline="Who should start for Villa?", category="Talking point", details=["He is new."])]
    replies = iter([{"stories": [s.model_dump() for s in drafted], "back": []},
                    {"verdicts": [{"story": 0, "ok": True, "reason": "", "bad_details": [1]}, {"story": 1, "ok": True, "reason": ""}]}])
    server.respond = lambda *a: claude_reply(next(replies))
    client = anthropic.Anthropic(api_key="test", base_url=server.url, max_retries=0)
    items = list(two().values())
    passed, *_ = write.write_draft(items, client, EVENING)
    assert [s.details for s in passed] == [["He joined on Monday.", "He is a defender."], []]
    assert [s.details for s in write.review(passed, items, client, EVENING)] == [["He joined on Monday."], []]


def searched(answer, *urls, stop="end_turn"):
    status, reply = claude_reply(answer)
    reply["content"] = [
        {"type": "text", "text": "I'll look them up."},
        {"type": "server_tool_use", "id": "srvtoolu_1", "name": "web_search", "input": {"query": "x"}},
        {"type": "web_search_tool_result", "tool_use_id": "srvtoolu_1", "content": [
            {"type": "web_search_result", "url": u, "title": "t", "encrypted_content": "e", "page_age": None} for u in urls]},
    ] + (reply["content"] if stop == "end_turn" else [])
    return status, {**reply, "stop_reason": stop}


BBC, SKY = "https://www.bbc.co.uk/sport/1", "https://www.skysports.com/2"


@pytest.mark.parametrize("urls, listed, headline, worked", [
    ([BBC, SKY], [BBC, SKY], "Former Leeds winger Ali Smith joins Villa", True),
    ([BBC, "https://news.bbc.co.uk/3"], [BBC, "https://news.bbc.co.uk/3"], "Former Leeds winger Ali Smith joins Villa", False),  # one publisher
    ([BBC, SKY], [BBC], "Former Leeds winger Ali Smith joins Villa", False),  # an address the search never returned
    ([BBC, SKY], [BBC, SKY], "Former Leeds winger Ali Smith, 27, joins Villa", False),  # a number the news doesn't give
])
def test_descriptions_need_two_websites(server, urls, listed, headline, worked):
    server.respond = lambda *a: searched({"stories": [{"story": 1, "headline": headline, "details": ["He is new."],
                                                       "facts": [{"text": "Ali Smith used to play for Leeds", "urls": urls}]}]}, *listed)
    client = anthropic.Anthropic(api_key="test", base_url=server.url, max_retries=0)
    before = [story(), story(headline="Ali Smith joins Villa", category="Transfer")]
    after, facts = write.introduce(before, ["Ali Smith"], list(two().values()), client, EVENING)
    assert after[0] == before[0] and after[1].headline == (headline if worked else "Ali Smith joins Villa")
    assert facts == [[], ["Ali Smith used to play for Leeds"] if worked else []]
    sent = json.loads(server.calls[0][3])
    assert sent["tools"][0]["max_uses"] == 3 and [s["story"] for s in json.loads(sent["messages"][0]["content"])["stories"]] == [1]


def test_web_search_only_runs_when_needed_and_may_fail(server):
    client, items = anthropic.Anthropic(api_key="test", base_url=server.url, max_retries=0), list(two().values())
    before = [story(headline="Ali Smith joins Villa", category="Transfer")]
    assert write.introduce(before, [], items, client, EVENING) == write.introduce(before, ["Someone Else"], items, client, EVENING) == (before, [[]])
    assert not server.calls
    server.respond = lambda *a: (400, {"type": "error", "error": {"type": "invalid_request_error", "message": "web search is not enabled"}})
    assert write.introduce(before, ["Ali Smith"], items, client, EVENING) == (before, [[]])


def test_a_paused_search_carries_on(server):
    answer = {"stories": [{"story": 0, "headline": "Winger Ali Smith joins Villa", "details": [], "facts": [{"text": "Ali Smith is a winger", "urls": [BBC, SKY]}]}]}
    replies = iter([searched({}, BBC, stop="pause_turn"), searched(answer, SKY)])
    server.respond = lambda *a: next(replies)
    client = anthropic.Anthropic(api_key="test", base_url=server.url, max_retries=0)
    after, _ = write.introduce([story(headline="Ali Smith joins Villa", category="Transfer")], ["Ali Smith"], list(two().values()), client, EVENING)
    assert after[0].headline == "Winger Ali Smith joins Villa"
    assert [m["role"] for m in json.loads(server.calls[1][3])["messages"]] == ["user", "assistant"]


def test_a_search_is_not_repeated_when_the_check_fails(claude, tmp_path):
    normal, searches = claude.respond, []

    def respond(method, path, form, raw):
        if "You add a few words" in raw:
            searches.append(raw)
            return searched({"stories": [{"story": 0, "headline": "Champions Villa win at Chelsea", "details": [], "facts": [{"text": "Villa are champions", "urls": [BBC, SKY]}]}]}, BBC, SKY)
        status, reply = normal(method, path, form, raw)
        if "last check before" not in raw:
            reply = claude_reply({"stories": [story().model_dump()], "back": [], "unexplained": ["Aston Villa"]})[1]
        else:
            claude.checked = json.loads(json.loads(raw)["messages"][0]["content"])
        return status, reply
    claude.respond, claude.down, items = respond, True, list(two().values())
    with pytest.raises(anthropic.BadRequestError):
        write.todays_digest(items, EVENING, tmp_path, claude.client)
    claude.down = False
    assert write.todays_digest(items, EVENING, tmp_path, claude.client)[1][0].headline == "Champions Villa win at Chelsea"
    assert len(searches) == 1 and claude.checked["stories"][0]["background"] == ["Villa are champions"]


def test_the_fullest_news_post_fits(tmp_path):
    from bot.__main__ import make_caption
    full = story(headline="Wolverhampton Wanderers goalkeeper signs new contract until 2031 season-end", details=["Nottingham Forest confirmed the agreement with the experienced international goalkeeper on Wednesday evening"] * 3)
    assert len(full.headline) == 75 and all(100 < len(d) <= 110 for d in full.details)
    assert len(cards.render([full] * 5, "30 September 2026", tmp_path)) == 7  # cover, five stories, follow
    assert len(make_caption([full] * 5, "30 September 2026")) <= 2200  # Instagram's limit
    assert len(cards.render([story()], "x", tmp_path)) == 2  # no details, so the cover says it all


def test_old_stories_are_kept_when_claude_cannot_be_called_again(claude, tmp_path, monkeypatch):
    items = list(two().values())
    monkeypatch.setattr(write.config, "CLAUDE_ATTEMPTS", 1)
    first = write.todays_digest(items, EVENING, tmp_path, claude.client)
    monkeypatch.setattr(write, "CHECKER", write.CHECKER + " ")
    assert write.todays_digest(items, EVENING, tmp_path, claude.client) == first and claude.paid == ["write", "check"]


def test_new_instructions_replace_saved_stories(claude, tmp_path, monkeypatch):
    items = list(two().values())
    write.todays_digest(items, EVENING, tmp_path, claude.client)
    monkeypatch.setattr(write, "CHECKER", write.CHECKER + " ")
    write.todays_digest(items, EVENING, tmp_path, claude.client)
    assert claude.paid == ["write", "check"] * 2


def test_failed_check_resumes_without_rewriting_then_stops(claude, tmp_path):
    claude.down = True
    for _ in range(2):
        with pytest.raises(anthropic.BadRequestError):
            write.todays_digest(list(two().values()), EVENING, tmp_path, claude.client)
    assert write.todays_digest(list(two().values()), EVENING, tmp_path, claude.client) == ([], [], [])
    assert claude.paid == ["write", "check", "check"]


def test_no_shared_stories_means_no_call(claude, tmp_path):
    assert write.todays_digest([two()[1]], EVENING, tmp_path, claude.client) == ([], [], [])
    assert claude.paid == []
