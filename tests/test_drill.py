import chess

import drill
import repertoire


def _fen(*sans):
    b = chess.Board()
    for s in sans:
        b.push_san(s)
    return b.fen()


def _report():
    fix = repertoire.Fix("error", ["d4", "e5"], _fen("d4", "e5"), 61, 0.45, "c4", 0.34, "dxe5", 1.4, "After 1.d4 e5 ... Learn dxe5 here.")
    plan = repertoire.Fix("plan", ["d4", "e5", "dxe5", "d6"], _fen("d4", "e5", "dxe5", "d6"), 13, 0.15, "", 0.0, "", 0.0, "plan")
    w = repertoire.Situation("white", ["d4", "e5"], "Englund Gambit", 177, 0.49, 0.53, -1.0, 0.12, "normal",
                             ["d4", "e5", "c4"], [fix, plan], ["d4", "e5", "dxe5", "Nc6", "Nf3", "Qe7"])
    b = repertoire.Situation("black", ["e4"], "Caro-Kann Defense", 900, 0.48, 0.49, 0.0, 0.6, "normal",
                             ["e4", "c6", "d4", "d5"], [], ["e4", "c6", "d4", "d5", "e5", "Bf5"])
    return {"white": [w], "black": [b]}


def test_cards_fix_first_one_per_position_player_to_move_only():
    cards = drill.build_cards(_report())
    assert cards[0].kind == "fix" and cards[0].answer == "dxe5" and cards[0].old_move == "c4"
    ids = [c.id for c in cards]
    assert len(ids) == len(set(ids))                      # the fix position is not repeated as a line card
    for c in cards:
        assert chess.Board(c.fen).turn == (c.colour == "white")
        assert chess.Board(c.fen).parse_san(c.answer)     # the answer is legal there
    answers = {(c.colour, c.answer) for c in cards}
    assert ("white", "Nf3") in answers and ("black", "c6") in answers and ("black", "Bf5") in answers
    caro = next(c for c in cards if c.answer == "c6")
    assert "already play" in caro.why                       # kept move from the player's usual line


def test_choices_contain_answer_and_old_move_and_are_legal_and_stable():
    card = drill.build_cards(_report())[0]
    ch = drill.choices(card)
    assert len(ch) == drill.CHOICES and len(set(ch)) == len(ch)
    assert "dxe5" in ch and "c4" in ch
    board = chess.Board(card.fen)
    assert all(board.parse_san(s) for s in ch)
    assert ch == drill.choices(card)                        # same card, same options


def test_leitner_schedule_and_daily_budget():
    cards = drill.build_cards(_report())
    state = {}
    q = drill.todays_queue(cards, state, today=100)
    assert len(q) == drill.DAILY_NEW and q[0].kind == "fix"
    state = drill.grade(state, q[0], True, 100)
    assert state[q[0].id] == (1, 100)
    assert not drill.is_due(state[q[0].id], 100) and drill.is_due(state[q[0].id], 101)
    state = drill.grade(state, q[0], True, 101)
    assert state[q[0].id] == (2, 101) and not drill.is_due(state[q[0].id], 103) and drill.is_due(state[q[0].id], 104)
    state = drill.grade(state, q[0], False, 104)
    assert state[q[0].id] == (0, 104) and drill.is_due(state[q[0].id], 104)   # wrong: back today
    assert drill.todays_queue(cards, state, 104, done_today=drill.DAILY_REVIEWS, new_today=drill.DAILY_NEW) == []
    only = drill.todays_queue(cards, {}, 100, only_opening=cards[-1].opening)
    assert only and all(c.opening == cards[-1].opening for c in only)


def test_mastery_and_progress_code_round_trip():
    cards = drill.build_cards(_report())
    state = {cards[0].id: (3, 120), cards[1].id: (1, 121)}
    assert drill.mastery(cards, state) == (1, 2, len(cards))
    assert drill.decode(drill.encode(state)) == state
    assert drill.decode("garbage-zz.1.2-abcdef.x.3-abcdef.99.3") == {}
    assert drill.decode("") == {}


def test_card_missed_today_comes_back_after_new_ones():
    cards = drill.build_cards(_report())
    state = drill.grade({}, cards[0], False, 100)
    q = drill.todays_queue(cards, state, 100, done_today=0, new_today=1)
    assert q[-1].id == cards[0].id and q[0].id != cards[0].id


def test_cards_carry_checked_facts_and_ai_request_limits_moves():
    cards = drill.build_cards(_report())
    fix = cards[0]
    assert fix.facts and "takes the pawn on e5" in fix.facts[0]
    line = next(c for c in cards if c.answer == "Nf3")
    assert line.reply == "Qe7" and "The usual reply is Qe7." in line.why
    prompt, allowed = drill.ai_request(fix)
    assert "dxe5" in prompt and "c4" in prompt and set(allowed) >= {"dxe5", "c4"}
