import chess

import move_explain as m


def test_facts_are_true_on_the_board():
    assert m.facts(["d4", "d5", "c4", "dxc4"], "e3") == ["attacks the pawn on c4"]
    f = m.facts(["e4", "d5", "exd5", "Qxd5"], "Nc3")
    assert "develops the knight to c3" in f and "attacks the queen on d5" in f
    assert m.facts(["e4", "e5", "Nf3", "Nc6", "Bb5", "a6", "Bxc6"], "dxc6")[0] == "takes back on c6"
    assert m.facts(["d4", "e5"], "dxe5")[0] == "takes the pawn on e5"      # not a recapture
    assert m.facts(["e4", "e5", "Nf3", "Nc6", "Bc4", "Nf6"], "O-O")[0].startswith("castles")
    assert m.sentence("Nc3", ["a", "b", "c", "d"]) == "Nc3 a, b and c."


def test_refutation_uses_final_material():
    # scripted engine: after 1.d4 e5 2.c4 -> exd4, Qxd4, Nc6 (pawn regained: no material lost)
    moves = iter(["e5d4", "d1d4", "b8c6"])
    line, cost = m.refutation(chess.Board("rnbqkbnr/pppp1ppp/8/4p3/3P4/8/PPP1PPPP/RNBQKBNR w KQkq - 0 2").fen(),
                              "c4", lambda fen: (0.0, next(moves)))
    assert line == ["exd4", "Qxd4", "Nc6"] and cost == "your opponent gets the easier position"
    moves2 = iter(["e5d4", "g1f3", "d4d3"])
    line, cost = m.refutation("rnbqkbnr/pppp1ppp/8/4p3/3P4/8/PPP1PPPP/RNBQKBNR w KQkq - 0 2", "c4", lambda fen: (0.0, next(moves2)))
    assert cost == "you lose a pawn"


def test_ai_answer_verification():
    assert m.verified("Taking with dxe5 wins time; after 2...Nc6 3.Nf3 you are fine.", ["dxe5", "Nc6", "Nf3"])
    assert not m.verified("Better is Nc3 here.", ["dxe5"])
    assert m.verified("Develop quickly and castle.", ["dxe5"])          # no move named: fine
    assert not m.verified("", ["dxe5"])
    assert m.line_text(2, True, ["c4", "exd4"]) == "2.c4 exd4" and m.line_text(3, False, ["Nf6", "e5"]) == "3...Nf6 4.e5"
