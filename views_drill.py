"""Train My Repertoire: spaced-repetition drill of the player's own repertoire positions."""
from __future__ import annotations

import datetime as dt

import chess
import chess.svg as chess_svg  # bound directly (see views_repertoire)
import streamlit as st

import drill
import llm
import move_explain
import persist
import repertoire
from ga import queue_event

EPOCH = dt.date(2026, 1, 1)


def _today() -> int:
    return (dt.date.today() - EPOCH).days


def _state(username: str = "") -> drill.State:
    state = st.session_state.get("drill_state")
    if state is None:
        state = st.session_state["drill_state"] = drill.decode(st.query_params.get("rp", ""))
    if not state and username and not st.session_state.get("drill_restored"):
        saved = persist.load(username)          # None on the first run; the browser's answer reruns the page
        if saved:
            st.session_state["drill_restored"] = True
            state = drill.decode(saved)
            _save(state)
    return state


def _save(state: drill.State) -> None:
    st.session_state["drill_state"] = state
    st.query_params["rp"] = drill.encode(state)


def save_state(state: drill.State) -> None:
    _save(state)


def drill_flag(ids, username: str = "") -> drill.State:
    """Today's state with ``ids`` moved to the front of the queue (positions missed in real games)."""
    return drill.flag_due(_state(username), ids, _today())


def preload(username: str) -> None:
    """Restore saved progress early (the repertoire page calls this so a flag never overwrites it)."""
    _state(username)


def _board(card: drill.Card, arrows=()) -> None:
    board = chess.Board(card.fen)
    last = None
    if card.path:
        prev = chess.Board()
        for san in card.path[:-1]:
            prev.push_san(san)
        last = prev.parse_san(card.path[-1])
    svg = chess_svg.board(board=board, arrows=list(arrows), lastmove=last, size=340,
                          orientation=chess.WHITE if card.colour == "white" else chess.BLACK)
    st.markdown(f"<div style='display:flex;justify-content:center'>{svg}</div>", unsafe_allow_html=True)


def _ai_coach(card: drill.Card) -> None:
    """Optional AI rephrasing of the checked facts; hidden when it mentions a move we did not give it."""
    key = f"drill_ai_{card.id}"
    if key not in st.session_state:
        if st.button("🤖 Explain it like a coach", key=f"{key}_btn"):
            prompt, allowed = drill.ai_request(card)
            with st.spinner("Asking the coach…"):
                answer = llm.safe_generate(prompt, 200)
            if answer in (llm.UNAVAILABLE_MESSAGE, llm.LIMIT_MESSAGE):
                st.toast(answer)       # not stored: the button stays, so the player can try again
                return
            if move_explain.verified(answer, allowed):
                st.session_state[key] = ("ok", answer)
            else:
                st.session_state[key] = ("info", "The coach mentioned a move we could not verify, so its answer is hidden. "
                                                 "The checked explanation above is complete.")
            queue_event("drill_ai", ok=st.session_state[key][0] == "ok")
            st.rerun()
        return
    kind, text = st.session_state[key]
    if kind == "ok":
        st.info("🤖 " + text)
        st.caption("Written by AI from the checked facts above; every move it names was verified.")
    else:
        st.caption(text)


def render_drill(username: str) -> None:
    st.markdown("### 🎯 Train My Repertoire")
    st.caption("A few minutes a day: positions from YOUR repertoire, the moves that cost you points first. "
               "Right answers come back later (1, 3, 7, 16, 35 days), wrong ones come back today.")
    store = st.session_state.get("repertoire")
    if not store or store["user"] != username:
        if st.session_state.get("rep_job") or st.session_state.get("history_job"):
            st.info("⏳ Your repertoire is still being built. The drill starts as soon as it is ready.")
        else:
            st.info("Open 📚 My Repertoire first: the drill is made from it.")
        return
    cards = drill.build_cards(store["report"])
    if not cards:
        st.warning("No positions to train yet: play a few more games in your openings.")
        return

    state, today = _state(username), _today()
    if state:
        persist.save(username, drill.encode(state))   # survives without a bookmark, in this browser
    sess = st.session_state.setdefault("drill_session", {"reviews": 0, "new": 0, "right": 0, "checked": None})
    openings = sorted({c.opening for c in cards}, key=lambda o: -max(c.priority for c in cards if c.opening == o))
    pick = st.selectbox("Opening", ["All my openings"] + openings, key="drill_opening")
    only = "" if pick == "All my openings" else pick
    scope = [c for c in cards if not only or c.opening == only]

    learned, started, total = drill.mastery(scope, state)
    due_now = sum(1 for c in scope if drill.is_due(state.get(c.id), today))
    m1, m2, m3 = st.columns(3)
    m1.metric("Learned", f"{learned}/{total}", help="Remembered a week or more later")
    m2.metric("Started", f"{started}/{total}")
    m3.metric("Due today", due_now)

    checked = sess["checked"]
    if checked:
        card = next((c for c in cards if c.id == checked["id"]), None)
    else:
        queue = drill.todays_queue(cards, state, today, sess["reviews"], sess["new"], only)
        card = queue[0] if queue else None
    if card is None:
        st.success(f"Done for today: {sess['right']} right of {sess['reviews'] + sess['new']} answered. "
                   "Come back tomorrow: short daily sessions are what make lines stick.")
        st.caption("Your progress is saved in this browser (and in this page's address, if you want it on another device).")
        return

    side = "White" if card.colour == "white" else "Black"
    c1, c2 = st.columns([1.1, 1])
    with c2:
        st.markdown(f"**{card.opening}**")
        st.caption(f"After {repertoire.move_text(card.path)}" + ("  ·  🩹 a fix" if card.kind == "fix" else ""))
        st.markdown(f"**You are {side}. Which move is in your repertoire?**")
        options = drill.choices(card)
        if not checked:
            cols = st.columns(2)
            for i, san in enumerate(options):
                if cols[i % 2].button(san, key=f"drill_{card.id}_{san}", width="stretch"):
                    seen = card.id in state
                    correct = san == card.answer
                    _save(drill.grade(state, card, correct, today))
                    sess["reviews" if seen else "new"] += 1
                    sess["right"] += int(correct)
                    sess["checked"] = {"id": card.id, "pick": san}
                    queue_event("drill_answer", correct=correct, kind=card.kind)
                    st.rerun()
        else:
            picked = checked["pick"]
            if picked == card.answer:
                st.success(f"✅ Right: {card.answer}.")
            elif picked == card.old_move:
                st.error(f"❌ {picked} is the move you used to play here, the one that cost points. Your repertoire move is {card.answer}.")
            else:
                st.error(f"❌ Your repertoire move here is {card.answer}.")
            st.write(card.why)
            _ai_coach(card)
            if st.button("Next position ▶", type="primary", key=f"drill_next_{card.id}"):
                sess["checked"] = None
                st.rerun()
    with c1:
        arrows = []
        if checked:
            board = chess.Board(card.fen)
            mv = board.parse_san(card.answer)
            arrows.append(chess_svg.Arrow(mv.from_square, mv.to_square, color="#22C55Ecc"))
            if checked["pick"] != card.answer:
                bad = board.parse_san(checked["pick"])
                arrows.append(chess_svg.Arrow(bad.from_square, bad.to_square, color="#EF4444cc"))
        _board(card, arrows)
    st.caption(f"Today: {sess['reviews'] + sess['new']} answered, {sess['right']} right · daily budget "
               f"{drill.DAILY_REVIEWS} reviews + {drill.DAILY_NEW} new positions, so it never piles up.")
