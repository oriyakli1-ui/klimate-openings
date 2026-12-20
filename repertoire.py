"""My Repertoire: the player's three most-played openings per colour, where they leak points, and fixes.

Pure module (no Streamlit). The engine is injected as ``analyse(fen) -> (pawns from White's view, best move UCI)``
so tests run without Stockfish.

How it works
1. ``build_trees`` turns every game into a path in a move tree per colour (first ``MAX_PLY`` half-moves). Each node
   counts games and the player's score.
2. A *situation* is the player's opening as seen at the board: as White the position after the player's first move
   and the opponent's reply (1.d4 e5 is not 1.d4 d5); as Black the opponent's first move. The three most frequent
   ones per colour cover most games of a 600-1800 player.
3. Inside each situation the main line (player's usual move, opponent's usual reply) is checked by the engine.
   A move that gives away ``DROP_PAWNS`` or more is an *error*; three different answers to one position is
   *inconsistent*; a position the player scores badly in although the engine finds no move error is a *plan*
   problem (the trouble comes after the opening).
4. ``recommended_line`` keeps the player's own moves wherever they are sound (personal repertoire, nothing to
   relearn) and replaces only the moves that need fixing.
"""
from __future__ import annotations

import io
import math
from collections import Counter
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Tuple

import chess
import chess.pgn
import pandas as pd

import move_explain
from metrics import score_result

MAX_PLY = 14            # moves 1-7 of both sides: the opening for a 600-1800 player
MIN_NODE = 8            # fewer games in a position say nothing reliable
SITUATIONS = 3
LINE_PLIES = 12         # length of a recommended line after the situation starts
DROP_PAWNS = 0.7        # a move this much worse than the engine's best is a real error at this level
OK_PAWNS = 0.3          # alternatives within this margin count as equally good
Z_LEAK = 1.64           # one-sided 95%: score in a position clearly below the player's colour average
MIN_POINTS_LOST = 3.0   # and at least three game points lost there in total
MIN_SITUATION = 5       # a newer account still gets its openings shown (with honest sample sizes)

Analyse = Callable[[str], Tuple[Optional[float], str]]


@dataclass
class Node:
    ply: int
    fen: str
    move_uci: str = ""
    n: int = 0
    score: float = 0.0
    children: Dict[str, "Node"] = field(default_factory=dict)
    names: Counter = field(default_factory=Counter)

    @property
    def mean(self) -> float:
        return self.score / self.n if self.n else float("nan")

    def top(self) -> Optional[Tuple[str, "Node"]]:
        return max(self.children.items(), key=lambda kv: kv[1].n) if self.children else None


@dataclass
class Fix:
    kind: str               # "error" | "inconsistent" | "plan"
    path: List[str]         # SAN moves from the start position to the position in question
    fen: str
    games: int
    score: float
    your_move: str          # the player's usual move here ("" for a plan problem before the player moves)
    your_share: float
    best_move: str          # recommended move (SAN), "" when none is needed
    loss: float             # pawns given away by the usual move compared with the best one
    text: str = ""
    refute: List[str] = field(default_factory=list)   # engine line after the old move (errors only)
    cost: str = ""                                     # what that line costs, e.g. "you lose a pawn"


@dataclass
class Situation:
    colour: str
    path: List[str]
    name: str
    games: int
    score: float
    baseline: float
    z: float
    share: float            # share of this colour's games that reach the situation
    verdict: str            # "leak" | "strong" | "watch" | "normal"
    usual_line: List[str]
    fixes: List[Fix]
    recommended: List[str]


# ------------------------------------------------------------------ tree
def build_trees(games: pd.DataFrame, username: str, max_ply: int = MAX_PLY) -> Dict[str, Node]:
    """One move tree per colour from the player's games (raw games with pgn, players and results)."""
    me = username.strip().lower()
    roots = {"white": Node(0, chess.STARTING_FEN), "black": Node(0, chess.STARTING_FEN)}
    for r in games.itertuples(index=False):
        w, b = str(getattr(r, "white_player", "")).strip().lower(), str(getattr(r, "black_player", "")).strip().lower()
        if me not in (w, b):
            continue
        colour = "white" if w == me else "black"
        mine, opp = (r.white_result, r.black_result) if colour == "white" else (r.black_result, r.white_result)
        sc = score_result(mine, opp)
        if sc is None:
            continue
        try:
            game = chess.pgn.read_game(io.StringIO(str(getattr(r, "pgn", "") or "")))
        except Exception:  # noqa: BLE001 - one broken PGN must not stop the analysis
            continue
        if game is None or game.headers.get("SetUp") == "1":
            continue
        name = str(getattr(r, "opening", "") or "")
        node = roots[colour]
        node.n += 1
        node.score += sc
        board = game.board()
        for i, move in enumerate(game.mainline_moves()):
            if i >= max_ply:
                break
            san = board.san(move)
            board.push(move)
            child = node.children.get(san)
            if child is None:
                child = node.children[san] = Node(i + 1, board.fen(), move.uci())
            child.n += 1
            child.score += sc
            if name and name != "Unknown":
                child.names[name] += 1
            node = child
    return roots


def _z(mean: float, base: float, n: int) -> float:
    return (mean - base) / math.sqrt(0.25 / n) if n else 0.0


def _walk(root: Node, path: List[str]) -> Optional[Node]:
    node = root
    for san in path:
        node = node.children.get(san)
        if node is None:
            return None
    return node


def pick_situations(roots: Dict[str, Node], colour: str, k: int = SITUATIONS) -> List[Tuple[List[str], Node]]:
    """The k most frequent openings at the board: White = (my move, reply), Black = opponent's first move."""
    root = roots[colour]
    if colour == "white":
        cands = [([m1, m2], n2) for m1, n1 in root.children.items() for m2, n2 in n1.children.items()]
    else:
        cands = [([m1], n1) for m1, n1 in root.children.items()]
    cands = [c for c in cands if c[1].n >= MIN_SITUATION]
    return sorted(cands, key=lambda c: -c[1].n)[:k]


def _is_my_turn(fen: str, colour: str) -> bool:
    return chess.Board(fen).turn == (colour == "white")


def _san(fen: str, uci: str) -> str:
    try:
        board = chess.Board(fen)
        return board.san(chess.Move.from_uci(uci))
    except Exception:  # noqa: BLE001
        return ""


def _mine(pawns_white: Optional[float], colour: str) -> Optional[float]:
    if pawns_white is None:
        return None
    return pawns_white if colour == "white" else -pawns_white


def _moves(path: List[str]) -> str:
    """'1.d4 e5 2.dxe5' style text for a SAN path."""
    out = []
    for i, san in enumerate(path):
        out.append(f"{i // 2 + 1}.{san}" if i % 2 == 0 else san)
    return " ".join(out) if out else "the start"


# ------------------------------------------------------------------ engine checks
def _check_position(node: Node, path: List[str], colour: str, analyse: Analyse) -> Optional[Fix]:
    """Fix for a position where the player is to move, or None when the usual move is sound and consistent."""
    if not node.children:
        return None
    ev_best, best_uci = analyse(node.fen)
    best_val = _mine(ev_best, colour)
    best_san = _san(node.fen, best_uci) if best_uci else ""
    ranked = sorted(node.children.items(), key=lambda kv: -kv[1].n)
    usual_san, usual = ranked[0]
    share = usual.n / node.n
    usual_val = _mine(analyse(usual.fen)[0], colour)
    if best_val is None or usual_val is None:
        return None
    loss = max(0.0, best_val - usual_val)
    if loss >= DROP_PAWNS and best_san and best_san != usual_san:
        return Fix("error", list(path), node.fen, node.n, node.mean, usual_san, share, best_san, loss)
    if share < 0.6 and len(ranked) >= 2:
        # several answers: keep the soundest one the player already knows (3+ games), favouring the usual one
        options = []
        for san, child in ranked[:3]:
            if child.n < 3:
                continue
            val = _mine(analyse(child.fen)[0], colour)
            if val is not None:
                options.append((val, child.n, san))
        if len(options) >= 2:
            top_val = max(v for v, _, _ in options)
            good = [o for o in options if o[0] >= top_val - OK_PAWNS]
            pick = max(good, key=lambda o: o[1])[2]
            return Fix("inconsistent", list(path), node.fen, node.n, node.mean, usual_san, share, pick,
                       max(0.0, top_val - usual_val))
    return None


def _check_move(parent: Node, path: List[str], san: str, colour: str, analyse: Analyse) -> Optional[Fix]:
    """Error fix when the player's move ``san`` from ``parent`` is clearly worse than the engine's best."""
    child = parent.children.get(san)
    if child is None:
        return None
    ev_best, best_uci = analyse(parent.fen)
    best_val, mine_val = _mine(ev_best, colour), _mine(analyse(child.fen)[0], colour)
    best_san = _san(parent.fen, best_uci) if best_uci else ""
    if best_val is None or mine_val is None or not best_san or best_san == san:
        return None
    loss = best_val - mine_val
    if loss < DROP_PAWNS:
        return None
    return Fix("error", list(path), parent.fen, child.n, child.mean, san, child.n / parent.n, best_san, loss)


def _explain(fix: Fix, colour: str) -> str:
    where = _moves(fix.path)
    if fix.kind == "error":
        why = move_explain.sentence(fix.best_move, move_explain.facts(fix.path, fix.best_move))
        punish = ""
        if fix.refute:
            board = chess.Board(fix.fen)
            line = move_explain.line_text(board.fullmove_number, board.turn == chess.WHITE, [fix.your_move] + fix.refute)
            punish = f" The engine's answer: {line}, and {fix.cost}."
        return (f"After {where} you played {fix.your_move} in {fix.your_share:.0%} of {fix.games} games (score {fix.score:.0%}). "
                f"It gives away about {fix.loss:.1f} pawns.{punish} Learn {fix.best_move} instead: {why}"
                + (f" This is a new opening for you: the training starts with its first moves." if len(fix.path) < 2 else ""))
    if fix.kind == "inconsistent":
        same = fix.best_move == fix.your_move
        why = move_explain.sentence(fix.best_move, move_explain.facts(fix.path, fix.best_move))
        return (f"After {where} you switch between several moves ({fix.games} games). "
                + (f"Stick to {fix.best_move}: it is your most played move and as good as the alternatives."
                   if same else f"Settle on {fix.best_move}: it is one you already play and the soundest of them.")
                + f" {why}")
    return (f"After {where} you score {fix.score:.0%} in {fix.games} games, yet the engine finds no clear opening mistake here. "
            "The points go later: study the typical plan of this position rather than more moves.")


def analyse_situation(roots: Dict[str, Node], colour: str, path: List[str], analyse: Analyse) -> Situation:
    root = roots[colour]
    node = _walk(root, path)
    assert node is not None
    base = root.mean
    z = _z(node.mean, base, node.n)
    verdict = ("leak" if z <= -Z_LEAK else "strong" if z >= Z_LEAK
               else "watch" if node.mean <= base - 0.10 else "normal")  # clearly lower, but too few games to be sure
    name = node.names.most_common(1)[0][0] if node.names else _moves(path)
    fixes: List[Fix] = []
    seen = set()

    # 1) the usual line: player's usual moves against the usual replies, checked move by move
    usual = list(path)
    cur = node
    while cur.ply < MAX_PLY and cur.n >= MIN_NODE:
        if _is_my_turn(cur.fen, colour):
            fix = _check_position(cur, usual, colour, analyse)
            if fix:
                fixes.append(fix)
                if fix.kind == "error":
                    seen.add(cur.fen)
                    break  # after the fix the positions are new; nothing further down applies
        top = cur.top()
        if top is None:
            break
        usual.append(top[0])
        cur = top[1]

    # 2) costly positions anywhere in the situation (opponent sidelines included)
    leaks = []
    stack = [(node, list(path))]
    while stack:
        cur, p = stack.pop()
        for san, child in cur.children.items():
            if child.n >= MIN_NODE:
                stack.append((child, p + [san]))
        if cur is node or cur.n < MIN_NODE:
            continue
        lost = cur.n * (base - cur.mean)
        if _z(cur.mean, base, cur.n) <= -Z_LEAK and lost >= MIN_POINTS_LOST:
            leaks.append((lost, cur, p))
    leaks.sort(key=lambda x: -x[0])
    for lost, cur, p in leaks:
        if len([f for f in fixes if f.kind != "inconsistent"]) >= 3:
            break
        branches = [f.path + [f.your_move] if f.kind == "error" else f.path for f in fixes if f.kind != "inconsistent"]
        if any(b == p[: len(b)] or p == b[: len(p)] for b in branches):
            continue  # already covered by a fix on the same branch
        fix = None
        # first: was the player's own last move on the way here the mistake?
        k = len(p) - 1 if not _is_my_turn(cur.fen, colour) else len(p) - 2
        if k >= len(path):
            parent = _walk(root, p[:k])
            fix = _check_move(parent, p[:k], p[k], colour, analyse) if parent else None
        if fix is None and _is_my_turn(cur.fen, colour):
            fix = _check_position(cur, p, colour, analyse)
        if fix is None or fix.kind == "inconsistent":
            fix = Fix("plan", p, cur.fen, cur.n, cur.mean, "", 0.0, "", 0.0)
        if fix.fen in seen:
            continue
        seen.add(fix.fen)
        fixes.append(fix)

    for f in fixes:
        if f.kind == "error" and f.your_move:
            f.refute, f.cost = move_explain.refutation(f.fen, f.your_move, analyse)
        f.text = _explain(f, colour)
    order = {"error": 0, "plan": 1, "inconsistent": 2}
    fixes.sort(key=lambda f: (order[f.kind], -f.games))
    consistent = [f for f in fixes if f.kind != "inconsistent"]
    fixed_fens = {f.fen for f in consistent}
    fixes = consistent + [f for f in fixes if f.kind == "inconsistent" and f.fen not in fixed_fens]
    consistent = [f for f in fixes if f.kind != "inconsistent"]
    fixes = consistent + [f for f in fixes if f.kind == "inconsistent"][:1]  # one "settle on a move" tip is enough
    return Situation(colour, list(path), name, node.n, node.mean, base, z, node.n / root.n if root.n else 0.0, verdict,
                     usual, fixes, recommended_line(roots, colour, path, fixes, analyse))


def recommended_line(roots: Dict[str, Node], colour: str, path: List[str], fixes: List[Fix], analyse: Analyse,
                     plies: int = LINE_PLIES) -> List[str]:
    """The player's own moves where sound, the fixes where not; opponents' most common replies, else the engine."""
    by_fen = {f.fen: f.best_move for f in fixes if f.best_move}
    board = chess.Board()
    for san in path:
        board.push_san(san)
    line = list(path)
    node = _walk(roots[colour], path)
    for _ in range(plies):
        if board.is_game_over():
            break
        fen = board.fen()
        san = ""
        if _is_my_turn(fen, colour):
            if fen in by_fen:
                san = by_fen[fen]
            elif node is not None and node.top() and node.top()[1].n >= 3:
                san = node.top()[0]
        elif node is not None and node.top() and node.top()[1].n >= 3:
            san = node.top()[0]
        if not san:
            _, uci = analyse(fen)
            san = _san(fen, uci) if uci else ""
        if not san:
            break
        board.push_san(san)
        line.append(san)
        node = node.children.get(san) if node is not None else None
    return line


def build_report(games: pd.DataFrame, username: str, analyse: Analyse,
                 progress: Optional[Callable[[int, int], None]] = None) -> Dict[str, List[Situation]]:
    """Three situations per colour, each with fixes and a recommended line."""
    roots = build_trees(games, username)
    todo = [(colour, p) for colour in ("white", "black") for p, _ in pick_situations(roots, colour)]
    out: Dict[str, List[Situation]] = {"white": [], "black": []}
    for i, (colour, p) in enumerate(todo, start=1):
        out[colour].append(analyse_situation(roots, colour, p, analyse))
        if progress:
            progress(i, len(todo))
    return out


def top_fix(report: Dict[str, List[Situation]]) -> Optional[Tuple[Situation, Fix]]:
    """The single most valuable thing to learn: the most frequent move error, else the most frequent plan problem."""
    best = None
    for sits in report.values():
        for s in sits:
            for f in s.fixes:
                rank = ({"error": 0, "plan": 1, "inconsistent": 2}[f.kind], -f.games)
                if best is None or rank < best[0]:
                    best = (rank, s, f)
    return (best[1], best[2]) if best else None


def cached(analyse: Analyse) -> Analyse:
    memo: Dict[str, Tuple[Optional[float], str]] = {}

    def run(fen: str) -> Tuple[Optional[float], str]:
        key = " ".join(fen.split(" ")[:4])
        if key not in memo:
            memo[key] = analyse(fen)
        return memo[key]

    return run


def move_text(path: List[str]) -> str:
    return _moves(path)
