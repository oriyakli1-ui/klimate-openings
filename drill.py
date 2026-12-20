"""Repertoire drills: turn My Repertoire into position cards and schedule them with spaced repetition (pure, tested).

A *card* is one position from the player's repertoire where it is the player's move, with the move to play.
Cards come from the fixes first (the moves that cost points) and then from the recommended lines.

Scheduling is a Leitner system: a right answer moves a card up one box, a wrong one sends it back to box 0.
Box k is due again ``INTERVALS[k]`` days later. A daily budget keeps reviews short (long review piles are the
most common complaint about opening trainers).

Progress is a short text code (``encode``/``decode``) so the page can keep it in the address without accounts.
"""
from __future__ import annotations

import hashlib
import random
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

import chess

import move_explain
import repertoire

INTERVALS = [0, 1, 3, 7, 16, 35]     # days until a card in box k is due again
MASTERED_BOX = 3                     # remembered after a week: counts as learned
DAILY_REVIEWS = 12                   # due cards shown per day at most
DAILY_NEW = 5                        # new cards introduced per day at most
CHOICES = 4


@dataclass
class Card:
    id: str
    colour: str
    opening: str            # e.g. "1.d4 e5 · Englund Gambit"
    path: List[str]         # SAN moves leading to the position
    fen: str
    answer: str             # SAN of the move to play
    old_move: str           # the player's usual move when it is the thing being fixed ("" otherwise)
    kind: str               # "fix" | "line"
    why: str
    priority: float         # higher = learn first
    facts: List[str] = field(default_factory=list)    # checked facts about the answer (for the AI coach)
    refute: List[str] = field(default_factory=list)   # engine line after the old move (fix cards)
    cost: str = ""
    reply: str = ""                                    # usual reply after the answer, if known


def card_id(fen: str) -> str:
    key = " ".join(fen.split(" ")[:4])
    return hashlib.sha1(key.encode()).hexdigest()[:6]


def _board_after(path: List[str]) -> chess.Board:
    board = chess.Board()
    for san in path:
        board.push_san(san)
    return board


def build_cards(report: Dict[str, List["repertoire.Situation"]]) -> List[Card]:
    """Cards from a My Repertoire report, most valuable first, one card per position."""
    cards: Dict[str, Card] = {}
    for colour in ("white", "black"):
        for sit in report.get(colour, []):
            label = f"{repertoire.move_text(sit.path)} · {sit.name}"
            for fix in sit.fixes:
                if fix.kind in ("error", "inconsistent") and fix.best_move:
                    cid = card_id(fix.fen)
                    old = fix.your_move if fix.your_move != fix.best_move else ""
                    cards.setdefault(cid, Card(cid, colour, label, list(fix.path), fix.fen, fix.best_move, old, "fix",
                                               fix.text, 2.0 + sit.share + fix.games / 100.0,
                                               move_explain.facts(fix.path, fix.best_move), list(fix.refute), fix.cost))
            usual = sit.usual_line
            for i in range(len(sit.path), len(sit.recommended)):
                board = _board_after(sit.recommended[:i])
                if board.turn != (colour == "white"):
                    continue
                cid = card_id(board.fen())
                if cid in cards:
                    continue
                answer = sit.recommended[i]
                kept = i < len(usual) and usual[:i + 1] == sit.recommended[:i + 1]
                card_facts = move_explain.facts(sit.recommended[:i], answer)
                why = move_explain.sentence(answer, card_facts)
                why += " You already play it here: keep it." if kept else " It is part of your fixed line."
                if i + 1 < len(sit.recommended):
                    why += f" The usual reply is {sit.recommended[i + 1]}."
                # earlier moves of a line matter more (they come up in more games)
                reply = sit.recommended[i + 1] if i + 1 < len(sit.recommended) else ""
                cards[cid] = Card(cid, colour, label, sit.recommended[:i], board.fen(), answer, "", "line", why,
                                  sit.share + 1.0 / (1 + i - len(sit.path)), card_facts, [], "", reply)
    return sorted(cards.values(), key=lambda c: -c.priority)


def ai_request(card: Card) -> Tuple[str, List[str]]:
    """Prompt for the optional AI coach and the only moves its answer may mention."""
    refute = " ".join(card.refute)
    prompt = move_explain.ai_prompt(card.fen, card.answer, card.facts, card.old_move, refute, card.cost, card.reply)
    allowed = [card.answer, card.old_move, card.reply, *card.refute, *card.path[-2:]]
    return prompt, [a for a in allowed if a]


# ------------------------------------------------------------------ answer choices
def _plausible(board: chess.Board, move: chess.Move) -> int:
    """Rough 'a club player might play this' score, so wrong options are not silly."""
    score = 0
    if board.is_capture(move):
        score += 3
    if board.gives_check(move):
        score += 2
    piece = board.piece_at(move.from_square)
    if piece is not None:
        home = 0 if piece.color == chess.WHITE else 7
        if piece.piece_type in (chess.KNIGHT, chess.BISHOP) and chess.square_rank(move.from_square) == home:
            score += 3      # developing a minor piece
        if piece.piece_type == chess.KNIGHT and chess.square_file(move.to_square) in (0, 7):
            score -= 5      # "a knight on the rim is dim": nobody's natural candidate
        to_file, to_rank = chess.square_file(move.to_square), chess.square_rank(move.to_square)
        if 2 <= to_file <= 5 and 2 <= to_rank <= 5:
            score += 1      # towards the centre
        if piece.piece_type == chess.PAWN and chess.square_file(move.from_square) in (2, 3, 4, 5):
            score += 2      # central pawn move
        if piece.piece_type == chess.KING and not board.is_castling(move):
            score -= 3
        if piece.piece_type == chess.QUEEN and len(board.move_stack) < 12:
            score -= 1
    if board.is_castling(move):
        score += 2
    return score


def choices(card: Card, n: int = CHOICES) -> List[str]:
    """The answer, the player's old move (if this card fixes it) and plausible other moves, shuffled (SAN)."""
    board = chess.Board(card.fen)
    rng = random.Random(card.id)
    picked = [card.answer]
    if card.old_move and card.old_move != card.answer:
        picked.append(card.old_move)
    others = [m for m in board.legal_moves if board.san(m) not in picked]
    rng.shuffle(others)
    others.sort(key=lambda m: -_plausible(board, m))
    for m in others:
        if len(picked) >= n:
            break
        picked.append(board.san(m))
    rng.shuffle(picked)
    return picked


# ------------------------------------------------------------------ spaced repetition
State = Dict[str, Tuple[int, int]]   # card id -> (box, day of last review)


def is_due(entry: Optional[Tuple[int, int]], today: int) -> bool:
    if entry is None:
        return False
    box, day = entry
    return today - day >= INTERVALS[min(box, len(INTERVALS) - 1)]


def todays_queue(cards: List[Card], state: State, today: int, done_today: int = 0, new_today: int = 0,
                 only_opening: str = "") -> List[Card]:
    """Due reviews first (oldest box first), then new cards by priority, within the daily budget."""
    pool = [c for c in cards if not only_opening or c.opening == only_opening]
    due = [c for c in pool if is_due(state.get(c.id), today)]
    due.sort(key=lambda c: (state[c.id][0], -c.priority))
    fresh = [c for c in pool if c.id not in state]
    reviews = due[: max(0, DAILY_REVIEWS - done_today)]
    new = fresh[: max(0, DAILY_NEW - new_today)]
    # a card missed a moment ago comes back after the new ones, not straight away (spacing within the day)
    missed_today = [c for c in reviews if state[c.id][1] == today]
    older = [c for c in reviews if state[c.id][1] != today]
    return older + new + missed_today


def flag_due(state: State, ids, today: int) -> State:
    """Bring positions the player just got wrong in a real game to the front of today's queue."""
    out = dict(state)
    for cid in ids:
        if out.get(cid, (0, -1))[1] != today:       # not already reviewed today
            out[cid] = (0, today - 1)
    return out


def grade(state: State, card: Card, correct: bool, today: int) -> State:
    box = state.get(card.id, (0, today))[0]
    seen = card.id in state
    new_box = (box + 1 if seen else 1) if correct else 0
    out = dict(state)
    out[card.id] = (min(new_box, len(INTERVALS) - 1), today)
    return out


def mastery(cards: List[Card], state: State) -> Tuple[int, int, int]:
    """(learned, started, total) over the given cards."""
    learned = sum(1 for c in cards if c.id in state and state[c.id][0] >= MASTERED_BOX)
    started = sum(1 for c in cards if c.id in state)
    return learned, started, len(cards)


# ------------------------------------------------------------------ progress code
def encode(state: State) -> str:
    """'id.box.day' entries joined by '-' (days are counted from 2026-01-01 to keep it short)."""
    return "-".join(f"{cid}.{box}.{day}" for cid, (box, day) in sorted(state.items()))


def decode(code: str) -> State:
    state: State = {}
    for part in (code or "").split("-"):
        bits = part.split(".")
        if len(bits) != 3 or len(bits[0]) != 6:
            continue
        try:
            box, day = int(bits[1]), int(bits[2])
        except ValueError:
            continue
        if 0 <= box < len(INTERVALS) and day >= 0:
            state[bits[0]] = (box, day)
    return state
