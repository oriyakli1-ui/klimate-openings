import pytest

import metrics as M


@pytest.mark.parametrize("mine,opp,expected", [
    ("win", "checkmated", 1.0), ("win", "timeout", 1.0), ("win", "abandoned", 1.0),
    ("checkmated", "win", 0.0), ("timeout", "win", 0.0), ("resigned", "win", 0.0), ("abandoned", "win", 0.0),
    ("agreed", "agreed", 0.5), ("repetition", "repetition", 0.5), ("stalemate", "stalemate", 0.5),
    ("insufficient", "insufficient", 0.5), ("50move", "50move", 0.5), ("timevsinsufficient", "insufficient", 0.5),
    ("kingofthehill", "checkmated", 1.0), ("checkmated", "kingofthehill", 0.0),   # unusual winner strings
    ("weird", "weird", None),
])
def test_score_result(mine, opp, expected):
    assert M.score_result(mine, opp) == expected


def test_count_plies():
    pgn = '[Event "x"]\n\n1. e4 {[%clk 0:10:00]} 1... c5 {[%clk 0:10:00]} 2. Nf3 {[%clk 0:09:58]} 1-0'
    assert M.count_plies(pgn) == 3
    assert M.count_plies("1. e4 e5 2. Nf3 Nc6 3. Bb5 a6") == 6
    assert M.count_plies("") == 0 and M.count_plies(None) == 0
