import pytest

from bot import highlightly, stats
from bot.highlightly import Client
from bot.standings import Game
from bot.stats import Mismatch, OutOfRequests

GAME = Game(1, "Arsenal", "Leeds", (2, 0))


def player(id, goals=0, assists=0, position="Midfielder", minutes=90, name=None, full=None):
    return {"id": id, "name": name or f"P{id}", "fullName": full, "position": position, "minutesPlayed": minutes,
            "statistics": {"goalsScored": goals, "assists": assists}}


def keeper(id, minutes=90):
    return player(id, position="Goalkeeper", minutes=minutes)


def box(home, away):
    return [{"team": {"name": "Arsenal"}, "players": home}, {"team": {"name": "Leeds United"}, "players": away}]


def goal(kind="Goal", who=5, assist=None, team="Arsenal"):
    return {"type": kind, "team": {"name": team}, "playerId": who, "player": f"P{who}",
            "assistingPlayerId": assist, "assist": assist and f"P{assist}"}


def look(monkeypatch, boxes, events=None, game=GAME):
    asked = []

    def get(self, path, **params):
        asked.append(path)
        return boxes if path.startswith("box-score") else events
    monkeypatch.setattr(Client, "get", get)
    return Client().players(9, game), asked


def test_a_normal_match_takes_one_request(monkeypatch):
    bench = {**player(8), "minutesPlayed": None, "statistics": None}
    found, asked = look(monkeypatch, box([keeper(1), player(5, 1, 1), player(6, 1), bench], [keeper(2), player(7)]))
    assert found == {"1": ["P1", "Arsenal", 0, 0, 1], "5": ["P5", "Arsenal", 1, 1, 0], "6": ["P6", "Arsenal", 1, 0, 0]}
    assert asked == ["box-score/9"]


def test_clean_sheet_goes_to_the_keeper_who_played_most(monkeypatch):
    found, _ = look(monkeypatch, box([keeper(1, 25), keeper(3, 65), player(5, 2)], [keeper(2)]))
    assert "1" not in found and found["3"][4] == 1
    found, _ = look(monkeypatch, box([keeper(1), player(5, 2)], [keeper(2), player(7, 1)]), game=Game(1, "Arsenal", "Leeds", (2, 1)))
    assert "1" not in found


def test_own_goals_are_confirmed(monkeypatch):
    found, asked = look(monkeypatch, box([keeper(1), player(5, 1)], [keeper(2)]), [goal(), goal("Own Goal", 7)])
    assert asked == ["box-score/9", "events/9"] and found["5"][2] == 1 and "7" not in found


def test_the_list_of_goals_is_used_when_the_player_figures_are_wrong(monkeypatch):
    found, _ = look(monkeypatch, box([keeper(1), player(5, 3, 1)], [keeper(2)]),
                    [goal(who=5, assist=6), goal("Penalty", 6), goal("Missed Penalty", 6)])
    assert found == {"1": ["P1", "Arsenal", 0, 0, 1], "5": ["P5", "Arsenal", 1, 0, 0], "6": ["P6", "Arsenal", 1, 1, 0]}


@pytest.mark.parametrize("boxes, events, reason", [
    ([], None, "no player figures"),
    (box([player(5, 2)], [keeper(2)]), None, "no goalkeeper for Arsenal"),
    (box([keeper(1), player(5, 1)], [keeper(2)]), [goal()], "1 goals listed, but the score has 2"),
    (box([keeper(1)], [keeper(2)]), [goal(), goal(who=7, team="Leeds")], "don't fit"),
    (box([keeper(1)], [keeper(2)]), [goal(), {**goal(), "playerId": None}], "no id"),
])
def test_figures_that_do_not_fit_are_refused(monkeypatch, boxes, events, reason):
    with pytest.raises(Mismatch, match=reason):
        look(monkeypatch, boxes, events)


@pytest.mark.parametrize("short, full, shown", [
    ("E. Haaland", "Erling Braut Haaland", "Erling Haaland"),
    ("R. Someone", "Kouassi Ryan Someone", "Ryan Someone"),  # the initial is for a middle name
    ("M. van de Ven", "Micky van de Ven", "Micky van de Ven"),
    ("Z. Someone", "Ann Bee Someone", "Ann Someone"),
    ("B. White", "Benjamin William White", "Ben White"),
    ("Alisson Becker", None, "Alisson"),
    ("J.  McGinn", "John  McGinn", "John McGinn"), ("John  McGinn", None, "John McGinn"),  # double spaces
    ("A. Edward", "Alysson Edward", "Alysson"), ("A. Edward", "Alysson Edward Someone", "Alysson"), ("Alysson Edward", None, "Alysson"),
    ("Bruno Fernandes", "Bruno Miguel Borges Fernandes", "Bruno Fernandes"),
    ("B. Fernandes", None, "B. Fernandes"),
    ("Evanilson", "Francisco Evanilson de Lima Barbosa", "Evanilson"),
])
def test_players_get_the_name_supporters_use(short, full, shown):
    assert stats.familiar(short, full) == shown


def listed(id, home, away, state="Finished", league="Premier League"):
    return {"id": id, "league": {"name": league}, "homeTeam": {"name": home}, "awayTeam": {"name": away}, "state": {"description": state}}


def test_every_page_of_matches_is_read(monkeypatch):
    rows = ([listed(n, "Arsenal", "Leeds", league="Premier League 2") for n in range(250)]
            + [listed(300, "Manchester United", "Tottenham Hotspur"), listed(301, "Arsenal", "Leeds", "Not started")])
    asked = []

    def get(self, path, limit, offset, **params):
        asked.append(offset)
        return {"data": rows[offset:offset + limit], "pagination": {"totalCount": len(rows)}}
    monkeypatch.setattr(Client, "get", get)
    assert Client().games("2026") == {("Man United", "Spurs"): 300} and asked == [0, 100, 200]
    rows *= 5
    with pytest.raises(ValueError, match="longer than expected"):
        Client().games("2026")


def test_it_stops_before_the_daily_limit(monkeypatch):
    class Reply:
        status_code, headers = 200, {"x-ratelimit-requests-remaining": "3"}

        def raise_for_status(self):
            pass

        def json(self):
            return []
    sent = []
    monkeypatch.setenv("HIGHLIGHTLY_KEY", "k")
    monkeypatch.setattr(highlightly.requests, "get", lambda *a, **k: sent.append(a) or Reply())
    client = Client(sleep=lambda _: None)
    client.get("a")
    Reply.headers = {"x-ratelimit-requests-remaining": "2"}
    client.get("b")
    with pytest.raises(OutOfRequests):
        client.get("c")
    assert len(sent) == 2
    Reply.status_code = 429
    with pytest.raises(OutOfRequests):
        Client(sleep=lambda _: None).get("d")
