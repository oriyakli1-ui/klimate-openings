"""Why a move is played: facts read from the board, and the engine's answer to the move it replaces (pure, tested).

Every sentence here is computed by python-chess or Stockfish, so it cannot invent moves. The optional AI coach
(``ai_prompt`` + ``verified``) may only rephrase these facts; an answer that names any other move is rejected.
"""
from __future__ import annotations

import re
from typing import Callable, List, Optional, Sequence, Tuple

import chess

NAMES = {chess.PAWN: "pawn", chess.KNIGHT: "knight", chess.BISHOP: "bishop", chess.ROOK: "rook",
         chess.QUEEN: "queen", chess.KING: "king"}
VALUES = {chess.PAWN: 1, chess.KNIGHT: 3, chess.BISHOP: 3, chess.ROOK: 5, chess.QUEEN: 9, chess.KING: 0}
CENTRE = [chess.D4, chess.E4, chess.D5, chess.E5]
SAN_TOKEN = re.compile(r"(?<![\w-])(O-O-O|O-O|[KQRBN][a-h]?[1-8]?x?[a-h][1-8]|[a-h]x[a-h][1-8](?:=[QRBN])?|[a-h][1-8](?:=[QRBN])?)[+#]?(?![\w-])")

Analyse = Callable[[str], Tuple[Optional[float], str]]


def board_after(path: Sequence[str]) -> chess.Board:
    board = chess.Board()
    for san in path:
        board.push_san(san)
    return board


def _sq(square: int) -> str:
    return chess.square_name(square)


def _mobility(board: chess.Board, colour: bool, piece_type: int) -> int:
    total = 0
    for sq in board.pieces(piece_type, colour):
        total += len(board.attacks(sq))
    return total


def _castle_ready(board: chess.Board, colour: bool) -> bool:
    """Could ``colour`` castle short next move if it were their turn (ignoring checks)?"""
    rank = 0 if colour == chess.WHITE else 7
    if not board.has_kingside_castling_rights(colour):
        return False
    return all(board.piece_at(chess.square(f, rank)) is None for f in (5, 6))


def facts(path: Sequence[str], san: str) -> List[str]:
    """Short plain-English facts about playing ``san`` after the moves ``path`` (most important first)."""
    board = board_after(path)
    move = board.parse_san(san)
    me = board.turn
    piece = board.piece_at(move.from_square)
    out: List[str] = []
    if board.is_castling(move):
        out.append("castles: the king goes to safety and the rook joins the game")
    captured = board.piece_at(move.to_square) or (chess.Piece(chess.PAWN, not me) if board.is_en_passant(move) else None)
    if captured is not None:
        last = board.move_stack[-1] if board.move_stack else None
        recapture = False
        if last is not None and last.to_square == move.to_square:
            prev = board.copy()
            prev.pop()
            recapture = prev.is_capture(last)
        if recapture:
            out.append(f"takes back on {_sq(move.to_square)}")
        else:
            out.append(f"takes the {NAMES[captured.piece_type]} on {_sq(move.to_square)}")
    home = 0 if me == chess.WHITE else 7
    if piece and piece.piece_type in (chess.KNIGHT, chess.BISHOP) and chess.square_rank(move.from_square) == home:
        out.append(f"develops the {NAMES[piece.piece_type]} to {_sq(move.to_square)}")
    before_bishops = _mobility(board, me, chess.BISHOP)
    before_castle = _castle_ready(board, me)

    after = board.copy()
    after.push(move)
    if after.is_check():
        out.append("gives check")
    centre_hits = [s for s in CENTRE if move.to_square in after.attackers(me, s) and not after.piece_at(s) == piece]
    if piece and piece.piece_type == chess.PAWN and (centre_hits or move.to_square in CENTRE):
        squares = sorted({_sq(s) for s in centre_hits} | ({_sq(move.to_square)} if move.to_square in CENTRE else set()))
        out.append("fights for the centre (" + ", ".join(squares) + ")")
    elif piece and piece.piece_type != chess.PAWN and len(centre_hits) >= 2:
        out.append("aims at the centre (" + ", ".join(_sq(s) for s in centre_hits) + ")")
    # new attacks (by the moved piece or uncovered behind it) on pieces worth attacking
    pressure = ""
    for sq, target in after.piece_map().items():
        if target.color == me or target.piece_type == chess.KING:
            continue
        new = [a for a in after.attackers(me, sq) if a not in board.attackers(me, sq)]
        if not new:
            continue
        weakest = min(VALUES[after.piece_at(a).piece_type] or 1 for a in new)
        defended = bool(after.attackers(not me, sq))
        if not defended or VALUES[target.piece_type] > weakest:
            out.append(f"attacks the {NAMES[target.piece_type]} on {_sq(sq)}")
            pressure = ""
            break
        if not pressure and target.piece_type != chess.PAWN and move.to_square in new:
            pressure = f"puts pressure on the {NAMES[target.piece_type]} on {_sq(sq)}"
    else:
        if pressure:
            out.append(pressure)
    if piece and piece.piece_type == chess.PAWN and _mobility(after, me, chess.BISHOP) - before_bishops >= 2:
        out.append("opens a diagonal for a bishop")
    if not before_castle and _castle_ready(after, me) and not after.is_castling(move):
        out.append("clears the way to castle")
    if not out:
        out.append("keeps the position solid and flexible")
    return out


def sentence(san: str, items: List[str], limit: int = 3) -> str:
    items = items[:limit]
    if len(items) == 1:
        body = items[0]
    else:
        body = ", ".join(items[:-1]) + " and " + items[-1]
    return f"{san} {body}."


def _material(board: chess.Board, colour: bool) -> int:
    return sum(VALUES[p] * (len(board.pieces(p, colour)) - len(board.pieces(p, not colour))) for p in VALUES)


def refutation(fen: str, old: str, analyse: Analyse, plies: int = 3) -> Tuple[List[str], str]:
    """Engine line after the player's old move and what it costs, e.g. (['exd4', 'Qxd4', 'Nc6'], 'you lose a pawn')."""
    board = chess.Board(fen)
    me = board.turn
    start = _material(board, me)          # before the old move, so its own capture counts
    try:
        board.push_san(old)
    except ValueError:
        return [], ""
    line: List[str] = []
    for _ in range(plies):
        if board.is_game_over():
            break
        _, uci = analyse(board.fen())
        if not uci:
            break
        mv = chess.Move.from_uci(uci)
        if mv not in board.legal_moves:
            break
        line.append(board.san(mv))
        board.push(mv)
    lost = start - _material(board, me)   # at the end of the line (odd plies: after the opponent's move)
    if lost >= 3:
        cost = "you lose a piece"
    elif lost >= 1:
        cost = "you lose a pawn" if lost == 1 else f"you lose {lost} pawns' worth of material"
    else:
        cost = "your opponent gets the easier position"
    return line, cost


def line_text(first_move_number: int, white_to_move: bool, sans: List[str]) -> str:
    out, n, white = [], first_move_number, white_to_move
    for i, san in enumerate(sans):
        if white:
            out.append(f"{n}.{san}")
        elif i == 0:
            out.append(f"{n}...{san}")
        else:
            out.append(san)
        if not white:
            n += 1
        white = not white
    return " ".join(out)


# ------------------------------------------------------------------ optional AI coach, verified
def ai_prompt(fen: str, move: str, move_facts: List[str], old: str = "", refute: str = "", cost: str = "",
              reply: str = "") -> str:
    lines = [f"Position (FEN): {fen}", f"Move to learn: {move}", "Checked facts about it: " + "; ".join(move_facts)]
    if old:
        lines.append(f"The player used to play {old}; the engine answers it with {refute} and {cost}.")
    if reply:
        lines.append(f"The usual reply after {move} is {reply}.")
    lines.append("Explain to a 600-1800 rated player, in at most 2 short sentences, why this move is good. "
                 "Use ONLY the facts above and mention no move that is not written above.")
    return "\n".join(lines)


def verified(answer: str, allowed: Sequence[str]) -> bool:
    """True when every move the AI wrote is one we gave it (move numbers and check signs ignored)."""
    allowed_clean = {a.rstrip("+#") for a in allowed if a}
    for token in SAN_TOKEN.findall(answer or ""):
        if token.rstrip("+#") not in allowed_clean:
            return False
    return bool(answer and answer.strip())
