import pandas as pd

import adherence
from tests.test_drill import _report


def _df(rows):
    out = []
    for i, (colour, moves) in enumerate(rows):
        white = colour == "white"
        out.append({"white_player": "me" if white else "opp", "black_player": "opp" if white else "me",
                    "white_result": "win", "black_result": "checkmated", "opening": "X", "pgn": moves,
                    "url": f"u{i}", "start_utc": pd.Timestamp("2026-12-01") + pd.Timedelta(days=i)})
    return pd.DataFrame(out)


def test_followed_left_old_mistake_outside_and_opponent_deviation():
    df = _df([
        ("white", "1. d4 e5 2. dxe5 Nc6 3. Nf3 Qe7 4. Bf4"),   # u0 followed the whole line
        ("white", "1. d4 e5 2. c4 exd4"),                      # u1 repeated the flagged c4
        ("white", "1. d4 e5 2. dxe5 Nc6 3. Bf4"),              # u2 left the line with Bf4 instead of Nf3
        ("white", "1. d4 e5 2. dxe5 d6 3. exd6"),              # u3 opponent left the line: not the player's fault
        ("black", "1. e4 e5 2. Nf3"),                          # u4 left the line with e5 instead of c6
        ("white", "1. e4 e5 2. Nf3"),                          # u5 outside the repertoire
    ])
    by = {c.url: c for c in adherence.check_games(df, "Me", _report())}
    assert by["u0"].status == "followed" and by["u0"].depth == 6
    assert by["u1"].status == "old_mistake" and by["u1"].played == "c4" and by["u1"].expected == "dxe5"
    assert by["u2"].status == "left" and by["u2"].played == "Bf4" and by["u2"].expected == "Nf3" and by["u2"].ply == 4
    assert by["u3"].status == "followed"
    assert by["u4"].status == "left" and by["u4"].expected == "c6"
    assert by["u5"].status == "outside"
    s = adherence.summary(list(by.values()))
    assert s == {"games": 6, "inside": 5, "followed": 2, "left": 2, "old_mistake": 1}
    assert "3.Bf4" in adherence.sentence(by["u2"]) and "Nf3" in adherence.sentence(by["u2"])
    assert "1...e5" in adherence.sentence(by["u4"])


def test_newest_first_and_limit():
    df = _df([("white", "1. d4 e5 2. dxe5")] * 5)
    got = adherence.check_games(df, "me", _report(), last=3)
    assert [c.url for c in got] == ["u4", "u3", "u2"]


def test_deviation_positions_become_todays_first_cards():
    import drill
    df = _df([("white", "1. d4 e5 2. dxe5 Nc6 3. Bf4"), ("white", "1. d4 e5 2. c4")])
    checks = adherence.check_games(df, "me", _report())
    ids = adherence.card_ids(checks)
    cards = {c.id: c for c in drill.build_cards(_report())}
    assert len(ids) == 2 and all(i in cards for i in ids)          # both positions are real training cards
    state = drill.flag_due({}, ids, today=100)
    queue = drill.todays_queue(list(cards.values()), state, today=100)
    assert {c.id for c in queue[:2]} == set(ids)                     # they come first today
    assert drill.flag_due({ids[0]: (3, 100)}, ids, 100)[ids[0]] == (3, 100)   # reviewed today: untouched
