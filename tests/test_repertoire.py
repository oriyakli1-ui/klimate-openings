import chess
import pandas as pd

import repertoire


def _games(lines, username="me"):
    """lines: list of (colour, pgn moves, result 'win'/'loss'/'draw') from the user's view."""
    mapping = {"win": ("win", "checkmated"), "loss": ("checkmated", "win"), "draw": ("agreed", "agreed")}
    rows = []
    for colour, moves, res in lines:
        mine, opp = mapping[res]
        white = colour == "white"
        rows.append({
            "white_player": username if white else "opp", "black_player": "opp" if white else username,
            "white_result": mine if white else opp, "black_result": opp if white else mine,
            "opening": "Test Opening", "pgn": moves,
        })
    return pd.DataFrame(rows)


def _fen(*sans):
    b = chess.Board()
    for s in sans:
        b.push_san(s)
    return b.fen()


def _key(fen):
    return " ".join(fen.split(" ")[:4])


def fake_engine(table):
    """table: {fen key: (pawns for White, best uci)}; anything else is equal (0.0) with no best move."""
    def analyse(fen):
        return table.get(_key(fen), (0.0, ""))
    return analyse


def test_tree_counts_games_and_scores_per_colour():
    g = _games([("white", "1. d4 d5 2. c4", "win")] * 3 + [("black", "1. e4 c6 2. d4", "loss")] * 2)
    roots = repertoire.build_trees(g, "ME")
    assert roots["white"].n == 3 and roots["white"].mean == 1.0
    assert roots["black"].n == 2 and roots["black"].mean == 0.0
    assert roots["white"].children["d4"].children["d5"].n == 3
    assert roots["black"].children["e4"].children["c6"].children["d4"].n == 2


def test_situations_white_by_reply_black_by_first_move():
    g = _games([("white", "1. d4 d5", "win")] * 9 + [("white", "1. d4 e5", "loss")] * 6 + [("white", "1. d4 f5", "win")] * 2
               + [("black", "1. e4 c6", "draw")] * 7)
    roots = repertoire.build_trees(g, "me")
    white = [p for p, _ in repertoire.pick_situations(roots, "white")]
    assert white == [["d4", "d5"], ["d4", "e5"]]  # 1.d4 f5 has too few games
    assert [p for p, _ in repertoire.pick_situations(roots, "black")] == [["e4"]]


def test_error_fix_against_a_sideline_and_recommended_line_uses_it():
    # Against 1.d4 e5 the player usually answers 2.c4 (bad) and scores poorly.
    g = _games([("white", "1. d4 e5 2. c4 exd4", "loss")] * 10 + [("white", "1. d4 e5 2. dxe5 Nc6", "win")] * 4
               + [("white", "1. d4 d5 2. c4 e6", "win")] * 12)
    table = {
        _key(_fen("d4", "e5")): (0.8, "d4e5"),        # best: 2.dxe5, White clearly better
        _key(_fen("d4", "e5", "c4")): (-0.6, "e5d4"),  # after 2.c4 Black is better
        _key(_fen("d4", "e5", "dxe5")): (0.8, "b8c6"),
    }
    rep = repertoire.build_report(g, "me", repertoire.cached(fake_engine(table)))
    sit = next(s for s in rep["white"] if s.path == ["d4", "e5"])
    errors = [f for f in sit.fixes if f.kind == "error"]
    assert errors and errors[0].your_move == "c4" and errors[0].best_move == "dxe5"
    assert abs(errors[0].loss - 1.4) < 1e-9
    assert "dxe5" in errors[0].text and "c4" in errors[0].text
    assert sit.recommended[:3] == ["d4", "e5", "dxe5"]


def test_sound_usual_moves_are_kept_and_no_fix_invented():
    g = _games([("black", "1. e4 c6 2. d4 d5 3. e5 Bf5", "win")] * 12)
    rep = repertoire.build_report(g, "me", fake_engine({}))
    sit = rep["black"][0]
    assert sit.fixes == []
    assert sit.recommended[:6] == ["e4", "c6", "d4", "d5", "e5", "Bf5"]


def test_plan_problem_when_moves_are_fine_but_results_are_bad():
    g = _games([("black", "1. e4 c6 2. d4 d5 3. e5 Bf5 4. Nf3 e6", "loss")] * 12
               + [("black", "1. e4 c6 2. Nf3 d5", "win")] * 30 + [("black", "1. d4 d5", "win")] * 20)
    rep = repertoire.build_report(g, "me", fake_engine({}))
    sit = next(s for s in rep["black"] if s.path == ["e4"])
    plans = [f for f in sit.fixes if f.kind == "plan"]
    assert plans and plans[0].path == ["e4", "c6", "d4"]  # first position where the branch turns bad
    assert "plan" in plans[0].text


def test_broken_pgn_and_unknown_results_are_skipped():
    g = _games([("white", "1. d4 d5", "win")] * 5)
    g.loc[0, "pgn"] = "not a game"
    g.loc[1, "white_result"] = "???"
    g.loc[1, "black_result"] = "???"
    roots = repertoire.build_trees(g, "me")
    assert roots["white"].n == 4  # broken PGN still counts as a game at the root, unknown result does not
    assert repertoire.move_text(["d4", "d5", "c4"]) == "1.d4 d5 2.c4"


def test_watch_verdict_when_clearly_lower_but_not_significant():
    g = _games([("white", "1. d4 g6", "loss")] * 4 + [("white", "1. d4 g6", "win")] * 2 + [("white", "1. d4 d5", "win")] * 20
               + [("white", "1. d4 d5", "loss")] * 14)
    rep = repertoire.build_report(g, "me", fake_engine({}))
    sit = next(s for s in rep["white"] if s.path == ["d4", "g6"])
    assert sit.verdict == "watch"


def test_top_fix_prefers_errors_then_frequency():
    f_plan = repertoire.Fix("plan", ["e4"], "", 40, 0.3, "", 0.0, "", 0.0)
    f_err_small = repertoire.Fix("error", ["d4"], "", 9, 0.3, "c4", 0.5, "dxe5", 1.2)
    f_err_big = repertoire.Fix("error", ["d4", "e5"], "", 30, 0.3, "c4", 0.5, "dxe5", 1.2)
    sit = lambda fixes: repertoire.Situation("white", ["d4"], "x", 50, 0.5, 0.5, 0.0, 0.5, "normal", [], fixes, [])
    rep = {"white": [sit([f_plan, f_err_small])], "black": [sit([f_err_big])]}
    assert repertoire.top_fix(rep)[1] is f_err_big
    assert repertoire.top_fix({"white": [], "black": []}) is None


def test_first_move_error_is_worded_as_an_opening_switch():
    f = repertoire.Fix("error", ["d4"], _fen("d4"), 21, 0.45, "e5", 0.95, "Nf6", 1.2)
    assert "new opening" in repertoire._explain(f, "black")
    g = repertoire.Fix("error", ["d4", "e5"], _fen("d4", "e5"), 61, 0.45, "c4", 0.34, "dxe5", 1.4)
    assert "new opening" not in repertoire._explain(g, "white")
