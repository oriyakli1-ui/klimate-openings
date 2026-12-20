"""My Repertoire page: three openings per colour, where they leak points, and the fixed line to learn."""
from __future__ import annotations

import html

import chess
import chess.svg as chess_svg  # bound directly: on Streamlit Cloud the package attribute can be missing
import pandas as pd
import streamlit as st

import engine
import adherence
import move_explain
import repertoire
from ga import queue_event
from uci import UciEngine
from theme import CYAN, GREEN, RED

DEPTH = 14
_ICON = {"error": "❌", "plan": "🧭", "inconsistent": "🔁"}
_TITLE = {"error": "Move to fix", "plan": "Plan problem", "inconsistent": "Pick one move"}
_VERDICT = {"leak": ("Leaking points", RED), "strong": ("A strength", GREEN), "normal": ("Normal for you", CYAN),
            "watch": ("Below your average (not enough games to be sure)", "#F59E0B")}


def _engine_fn(engine: UciEngine):
    def analyse(fen: str):
        cp, best = engine.analyse(fen, DEPTH)
        return (None if cp is None else cp / 100.0), best
    return repertoire.cached(analyse)


def _board(fen: str, colour: str, arrows=(), lastmove=None, size: int = 300) -> None:
    board = chess.Board(fen)
    svg = chess_svg.board(board=board, arrows=list(arrows), lastmove=lastmove, size=size,
                          orientation=chess.WHITE if colour == "white" else chess.BLACK)
    st.markdown(f"<div style='display:flex;justify-content:center'>{svg}</div>", unsafe_allow_html=True)


def _move(fen: str, san: str):
    try:
        return chess.Board(fen).parse_san(san)
    except Exception:  # noqa: BLE001
        return None


def _fix(fix: repertoire.Fix, colour: str, key: str) -> None:
    c1, c2 = st.columns([1, 1.3])
    with c1:
        arrows = []
        mine = _move(fix.fen, fix.your_move) if fix.your_move else None
        best = _move(fix.fen, fix.best_move) if fix.best_move else None
        if mine and fix.kind == "error":
            arrows.append(chess_svg.Arrow(mine.from_square, mine.to_square, color="#EF4444cc"))
        if best:
            arrows.append(chess_svg.Arrow(best.from_square, best.to_square, color="#22C55Ecc"))
        _board(fix.fen, colour, arrows, size=260)
    with c2:
        st.markdown(f"**{_ICON[fix.kind]} {_TITLE[fix.kind]}**")
        st.write(fix.text)
        if fix.kind == "error":
            st.caption("Red arrow: your usual move. Green arrow: the move to learn.")


def _line_player(sit: repertoire.Situation, key: str) -> None:
    moves = sit.recommended
    labels = [repertoire.move_text(moves[: i + 1]).split(" ")[-1] if i % 2 else f"{i // 2 + 1}.{moves[i]}"
              for i in range(len(moves))]
    idx = st.select_slider("Step through the line", options=list(range(len(moves))), value=len(moves) - 1,
                           format_func=lambda i: labels[i], key=f"rep_line_{key}")
    board = chess.Board()
    last = None
    for san in moves[: idx + 1]:
        last = board.parse_san(san)
        board.push(last)
    _board(board.fen(), sit.colour, lastmove=last, size=320)
    if idx >= len(sit.path):
        mine = (idx % 2 == 0) == (sit.colour == "white")
        why = move_explain.sentence(moves[idx], move_explain.facts(moves[:idx], moves[idx]))
        st.caption(("Your move: " if mine else "Opponent's move: ") + why)


def _situation(sit: repertoire.Situation, key: str) -> None:
    label, colour_hex = _VERDICT[sit.verdict]
    base_label = "White" if sit.colour == "white" else "Black"
    st.markdown(
        f"<div style='background:#1E293B;border-left:4px solid {colour_hex};border-radius:10px;padding:0.9rem 1.1rem;margin:0.8rem 0 0.4rem'>"
        f"<div style='font-weight:700;color:#F8FAFC;font-size:1.05rem'>{html.escape(repertoire.move_text(sit.path))}"
        f" &nbsp;·&nbsp; {html.escape(sit.name)}</div>"
        f"<div style='color:#CBD5E1;margin-top:0.25rem'>{sit.games} games ({sit.share:.0%} of your {base_label} games) · "
        f"score {sit.score:.0%} (your {base_label} average {sit.baseline:.0%}) · "
        f"<span style='color:{colour_hex};font-weight:600'>{label}</span></div></div>",
        unsafe_allow_html=True,
    )
    if sit.games < repertoire.MIN_NODE:
        st.caption("Few games so far: treat this as a first look.")
    if sit.fixes:
        for i, fix in enumerate(sit.fixes):
            _fix(fix, sit.colour, f"{key}_{i}")
    else:
        st.success("Your usual moves here are sound: keep them. Nothing to fix in the first moves.")
    with st.expander("📖 Your repertoire line to learn", expanded=not sit.fixes):
        st.markdown(f"`{repertoire.move_text(sit.recommended)}`")
        st.caption("Your own moves where they are sound, the fixes where not, and your opponents' most common replies "
                   "(engine moves where your games run out).")
        _line_player(sit, key)


def top_fix_card(report) -> None:
    """The single most valuable fix, at the top of the repertoire page."""
    top = repertoire.top_fix(report)
    if top is None:
        return
    sit, fix = top
    side = "White" if sit.colour == "white" else "Black"
    st.markdown(
        f"<div class='k-hero'><div class='k-kicker'>YOUR #1 OPENING FIX · AS {side.upper()}</div>"
        f"<div class='k-hero-text'>{html.escape(fix.text)}</div></div>",
        unsafe_allow_html=True,
    )


_STATUS_ICON = {"followed": "✅", "left": "↪️", "old_mistake": "❌", "outside": "·"}


def render_recent(games_df: pd.DataFrame, username: str, report) -> None:
    """The closed loop: the latest games checked against the repertoire, deviations sent to training."""
    import views_drill  # local import: views_drill imports this module's helpers indirectly

    checks = adherence.check_games(games_df, username, report, last=20)
    s = adherence.summary(checks)
    st.markdown("### 🔁 Your last 20 games vs your repertoire")
    st.caption("Every new game is checked against your repertoire: where you stayed on your line, where you left it, "
               "and where you played a move the repertoire already flagged.")
    if not s["inside"]:
        st.caption("None of your last 20 games entered these openings.")
        return
    c1, c2, c3 = st.columns(3)
    c1.metric("Stayed on your line", f"{s['followed']}/{s['inside']}")
    c2.metric("Left the line", s["left"])
    c3.metric("Repeated an old mistake", s["old_mistake"])
    misses = [c for c in checks if c.status in ("left", "old_mistake")]
    for c in misses[:6]:
        when = pd.Timestamp(c.when).strftime("%d %b") if c.when is not None and not pd.isna(c.when) else ""
        link = f" · [game]({c.url})" if c.url.startswith("http") else ""
        side = "White" if c.colour == "white" else "Black"
        st.markdown(f"{_STATUS_ICON[c.status]} **{when}** · {side} · {html.escape(c.opening)}  \n"
                    f"{html.escape(adherence.sentence(c))}{link}")
    if misses:
        views_drill.preload(username)
        ids = adherence.card_ids(misses)
        if st.button(("🎯 Put this position first in today's training" if len(ids) == 1
                                 else f"🎯 Put these {len(ids)} positions first in today's training"), key="rep_flag"):
            views_drill.save_state(views_drill.drill_flag(ids, username))
            queue_event("repertoire_flag_due", n=len(ids))
            st.success("Done. Open the 🎯 Train tab: these positions come first today.")
    else:
        st.success("You stayed on your repertoire in every game that entered it. 👏")


def job_key(username: str, games_df: pd.DataFrame) -> str:
    return f"rep:{username.lower()}:{len(games_df)}"


def run_report(games_df: pd.DataFrame, username: str, path: str, progress=None):
    engine = UciEngine(path)
    try:
        return repertoire.build_report(games_df, username, _engine_fn(engine), progress=progress)
    finally:
        engine.close()


def render_repertoire(report) -> None:
    st.markdown("### 📚 My Repertoire")
    st.caption("Your three most played openings as White and as Black, read move by move from your games: where you "
               "lose points, the one move to fix, and the line to learn. Your own moves are kept wherever they are sound.")
    if not report["white"] and not report["black"]:
        st.warning("Not enough games in any opening yet. Play a few more games and load again.")
        return
    top_fix_card(report)
    tab_w, tab_b = st.tabs(["♔ As White", "♚ As Black"])
    for tab, colour in ((tab_w, "white"), (tab_b, "black")):
        with tab:
            sits = report[colour]
            if not sits:
                st.info(f"Not enough games as {colour} yet.")
                continue
            covered = sum(s.share for s in sits)
            st.caption(f"These {len(sits)} openings cover {covered:.0%} of your games as {colour}.")
            for i, sit in enumerate(sits):
                _situation(sit, f"{colour}_{i}")
    st.caption("Engine: Stockfish at a fixed depth. A move is flagged only when it gives away 0.7+ pawns; a position is "
               "flagged only when your score there is clearly below your average for that colour.")
