"""The closed loop: check the player's latest games against their repertoire (pure, tested).

For each recent game we walk the opening: did the player stay on their recommended line, leave it with a different
move, or repeat a move the repertoire flagged as a fix? The answer turns the repertoire from a one-off report into a
weekly habit ("you followed your repertoire in 14 of your last 20 games; here are the 3 places you left it").
"""
from __future__ import annotations

import io
from dataclasses import dataclass
from typing import Dict, List, Optional

import chess
import chess.pgn
import pandas as pd

import repertoire

MAX_PLY = repertoire.MAX_PLY


@dataclass
class Check:
    url: str
    when: object             # timestamp of the game
    colour: str
    opening: str             # label of the repertoire situation, "" if the game is outside the repertoire
    status: str              # followed | left | old_mistake | outside
    ply: int = 0             # ply of the deviation (0 when followed / outside)
    played: str = ""
    expected: str = ""
    path: Optional[List[str]] = None   # moves before the deviation
    depth: int = 0           # how many plies of the repertoire line the game followed
    result: Optional[float] = None


def _key(fen: str) -> str:
    return " ".join(fen.split()[:4])


def _label(sit: repertoire.Situation) -> str:
    return f"{repertoire.move_text(sit.path)} · {sit.name}" if sit.name else repertoire.move_text(sit.path)


def move_no(ply: int) -> str:
    """'3.' for White's third move, '3...' for Black's (ply counted from 0)."""
    return f"{ply // 2 + 1}{'.' if ply % 2 == 0 else '...'}"


def check_games(games: pd.DataFrame, username: str, report: Dict[str, List[repertoire.Situation]],
                last: int = 20) -> List[Check]:
    """Newest ``last`` games of the player, each compared with the matching repertoire line."""
    me = username.strip().lower()
    fixes = {c: {_key(f.fen): f for s in report.get(c, []) for f in s.fixes if f.kind == "error"}
             for c in ("white", "black")}
    if "start_utc" in games.columns:
        games = games.sort_values("start_utc", ascending=False)
    out: List[Check] = []
    for r in games.itertuples(index=False):
        if len(out) >= last:
            break
        w, b = str(getattr(r, "white_player", "")).strip().lower(), str(getattr(r, "black_player", "")).strip().lower()
        if me not in (w, b):
            continue
        colour = "white" if w == me else "black"
        try:
            game = chess.pgn.read_game(io.StringIO(str(getattr(r, "pgn", "") or "")))
        except Exception:  # noqa: BLE001 - one broken PGN must not stop the check
            continue
        if game is None or game.headers.get("SetUp") == "1":
            continue
        board = game.board()
        sans: List[str] = []
        keys: List[str] = []
        for i, mv in enumerate(game.mainline_moves()):
            if i >= MAX_PLY:
                break
            keys.append(_key(board.fen()))
            sans.append(board.san(mv))
            board.push(mv)
        mine, opp = (r.white_result, r.black_result) if colour == "white" else (r.black_result, r.white_result)
        res = repertoire.score_result(mine, opp)
        when, url = getattr(r, "start_utc", None), str(getattr(r, "url", "") or "")
        my_turn = 0 if colour == "white" else 1
        # 1) a move the repertoire marked as a mistake, played again
        repeat = None
        for i in range(my_turn, len(sans), 2):
            f = fixes[colour].get(keys[i])
            if f is not None and sans[i] == f.your_move and sans[i] != f.best_move:
                repeat = (i, f)
                break
        sit = next((s for s in report.get(colour, []) if sans[:len(s.path)] == s.path), None)
        label = _label(sit) if sit else ""
        if repeat is not None:
            i, f = repeat
            out.append(Check(url, when, colour, label or repertoire.move_text(f.path), "old_mistake", i, sans[i],
                             f.best_move, sans[:i], i, res))
            continue
        if sit is None:
            out.append(Check(url, when, colour, "", "outside", result=res))
            continue
        line = sit.recommended
        status, ply = "followed", 0
        depth = len(sit.path)
        for i in range(len(sit.path), min(len(line), len(sans))):
            if sans[i] == line[i]:
                depth = i + 1
                continue
            if i % 2 == my_turn:
                status, ply = "left", i
            break                # the opponent left the line: the player did nothing wrong
        if status == "left":
            out.append(Check(url, when, colour, label, "left", ply, sans[ply], line[ply], sans[:ply], depth, res))
        else:
            out.append(Check(url, when, colour, label, "followed", depth=depth, result=res))
    return out


def card_ids(checks: List[Check]) -> List[str]:
    """Training-card ids of the positions where the player left the repertoire (see drill.card_id)."""
    import drill
    import move_explain
    ids = []
    for c in checks:
        if c.status in ("left", "old_mistake") and c.path is not None:
            ids.append(drill.card_id(move_explain.board_after(c.path).fen()))
    return list(dict.fromkeys(ids))


def summary(checks: List[Check]) -> Dict[str, int]:
    """Counts over the games that entered the repertoire."""
    inside = [c for c in checks if c.status != "outside"]
    return {"games": len(checks), "inside": len(inside),
            "followed": sum(c.status == "followed" for c in inside),
            "left": sum(c.status == "left" for c in inside),
            "old_mistake": sum(c.status == "old_mistake" for c in inside)}


def sentence(c: Check) -> str:
    """One line per game for the page."""
    if c.status == "followed":
        return f"Stayed on your line for {c.depth} moves (both sides)."
    if c.status == "outside":
        return "Opening outside your repertoire."
    before = repertoire.move_text(c.path or [])
    where = f"after {before}" if before else "on move 1"
    if c.status == "old_mistake":
        return f"Repeated the old mistake {move_no(c.ply)}{c.played} {where}; your repertoire move is {c.expected}."
    return f"Left your line {where}: played {move_no(c.ply)}{c.played}, your repertoire move is {c.expected}."
