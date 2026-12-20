"""KLIMATE Openings: your personal opening repertoire, built from your own games.

One flow: enter a username -> games load -> Stockfish reads your openings in the background -> three tabs:
the repertoire (what to fix), training (spaced repetition) and your latest games checked against it.
"""
from __future__ import annotations

import pandas as pd
import streamlit as st

import background
import engine
import views_drill
import views_repertoire
from data_engine import ChessComAPIError, fetch_games
from ga import flush_ga_events, inject_ga, queue_event
from theme import CYAN, GREEN, MUTED

PLATFORMS = {"Chess.com": "chesscom", "Lichess": "lichess"}
MONTHS, MAX_GAMES = 12, 1000            # a repertoire needs many games per opening
QUICK_MONTHS, QUICK_MAX = 1, 200        # first screen fast, the rest loads in the background
MAX_ENGINE_JOBS = 2                     # free hosting has little CPU
SESSION_KEYS = ("games_df", "username", "platform", "history_job", "rep_job", "repertoire", "drill_state",
                "drill_session", "drill_restored", "tab")

CSS = f"""
<style>
.block-container {{ max-width: 1040px; padding-top: 2.2rem; }}
.k-head {{ text-align:center; color:#F8FAFC; font-size:2.1rem; font-weight:800; line-height:1.15; margin: 0.2rem 0 0.5rem; }}
.k-head span {{ background: linear-gradient(90deg, {CYAN}, {GREEN}); -webkit-background-clip: text; color: transparent; }}
.k-sub {{ text-align:center; color:{MUTED}; font-size:1.05rem; margin-bottom: 1.6rem; }}
.k-step {{ background:#1E293B; border:1px solid rgba(255,255,255,0.06); border-radius:14px; padding:1.1rem 1.2rem; height:100%; }}
.k-step .n {{ color:{CYAN}; font-weight:800; font-size:0.8rem; letter-spacing:0.14em; }}
.k-step .t {{ color:#F8FAFC; font-weight:700; margin:0.35rem 0 0.3rem; }}
.k-step .x {{ color:#CBD5E1; font-size:0.92rem; line-height:1.45; }}
.k-hero {{ background:linear-gradient(135deg, rgba(6,182,212,0.14), rgba(16,185,129,0.10)); border:1px solid rgba(6,182,212,0.35);
          border-radius:14px; padding:1rem 1.2rem; margin:0.6rem 0 1.2rem; }}
.k-kicker {{ color:{CYAN}; font-size:0.75rem; font-weight:800; letter-spacing:0.14em; }}
.k-hero-text {{ color:#F8FAFC; margin-top:0.35rem; line-height:1.5; }}
.k-bar {{ display:flex; justify-content:space-between; align-items:center; border-bottom:1px solid rgba(255,255,255,0.06);
         padding-bottom:0.6rem; margin-bottom:0.8rem; }}
.k-bar .who {{ color:#F8FAFC; font-weight:700; letter-spacing:0.08em; }}
.k-bar .who span {{ color:{CYAN}; }}
.k-bar .meta {{ color:{MUTED}; font-size:0.85rem; }}
</style>
"""

STEPS = [
    ("STEP 1", "Read your games", "Up to a year of your public Chess.com or Lichess games, move by move."),
    ("STEP 2", "Find the leaks", "Stockfish checks the first moves of your three main openings per colour and finds the one move that costs you points."),
    ("STEP 3", "Train and check", "A few minutes a day of spaced repetition, and every new game checked against your repertoire."),
]


def _reset() -> None:
    for key in SESSION_KEYS:
        st.session_state.pop(key, None)


# ------------------------------------------------------------------ landing
def _landing() -> None:
    _, mid, _ = st.columns([1, 1.4, 1])
    with mid:
        st.image("logo.png", width="stretch")
    st.markdown("<div class='k-head'>Your opening repertoire,<br><span>built from your own games</span></div>"
                "<div class='k-sub'>Three openings as White, three as Black. The leaks, the fixes, and daily training. Free.</div>",
                unsafe_allow_html=True)
    _, col, _ = st.columns([1, 1.6, 1])
    with col:
        plat_label = st.radio("Platform", list(PLATFORMS), horizontal=True, label_visibility="collapsed",
                              index=1 if st.query_params.get("platform") == "lichess" else 0)
        platform = PLATFORMS[plat_label]
        with st.form("load", border=False):
            user = st.text_input(f"{plat_label} username", value=st.query_params.get("user", ""), placeholder="your username")
            go = st.form_submit_button("Build my repertoire", type="primary", width="stretch")
        st.caption("Public games only, nothing is stored. Not affiliated with Chess.com or Lichess.")
    st.write("")
    for c, (n, t, x) in zip(st.columns(3), STEPS):
        c.markdown(f"<div class='k-step'><div class='n'>{n}</div><div class='t'>{t}</div><div class='x'>{x}</div></div>",
                   unsafe_allow_html=True)
    if go and user.strip():
        _load(user.strip(), platform)
    elif go:
        st.warning("Enter a username first.")


def _load(username: str, platform: str) -> None:
    queue_event("analyze_clicked", platform=platform)
    bar = st.progress(0.0, text="Reading your games…")
    tick = lambda done, total: bar.progress(done / max(total, 1), text="Reading your games…")  # noqa: E731
    try:
        games = fetch_games(username, max_games=QUICK_MAX, months=QUICK_MONTHS, progress=tick, platform=platform)
        quick = True
        if games.empty:
            games = fetch_games(username, max_games=MAX_GAMES, months=MONTHS, progress=tick, platform=platform)
            quick = False
    except ChessComAPIError as exc:
        bar.empty()
        st.error(f"Could not read the games of {username}: {exc}")
        queue_event("analysis_failed", reason="api_error")
        return
    bar.empty()
    if games.empty:
        st.warning(f"No public games found for {username} in the last {MONTHS} months.")
        queue_event("analysis_failed", reason="no_games")
        return
    _reset()
    st.session_state.update(games_df=games, username=username, platform=platform)
    st.query_params.update(user=username, platform=platform)
    if quick:
        key = f"history:{platform}:{username.lower()}"
        background.start(key, lambda progress, u=username, p=platform:
                         fetch_games(u, max_games=MAX_GAMES, months=MONTHS, progress=progress, platform=p))
        st.session_state["history_job"] = {"key": key}
    queue_event("analysis_loaded", games_count=int(len(games)))
    st.rerun()


# ------------------------------------------------------------------ background work
def _poll() -> None:
    """Swap in the full history, start the repertoire, and pick up the result when it is ready."""
    username = st.session_state["username"]
    info = st.session_state.get("history_job")
    if info:
        job = background.get(info["key"])
        if job is not None and job.status != "running":
            st.session_state.pop("history_job")
            if job.status == "done" and job.result is not None and not job.result.empty:
                st.session_state["games_df"] = job.result
        elif job is not None:
            return
    if st.session_state.get("repertoire") is None and not st.session_state.get("rep_job"):
        path = engine.find_stockfish()
        if path and background.running("rep:") < MAX_ENGINE_JOBS:
            games = st.session_state["games_df"]
            key = views_repertoire.job_key(username, games)
            background.start(key, lambda progress, g=games, u=username, p=path: views_repertoire.run_report(g, u, p, progress))
            st.session_state["rep_job"] = {"key": key, "games": len(games)}
    info = st.session_state.get("rep_job")
    if info:
        job = background.get(info["key"])
        if job is not None and job.status != "running":
            st.session_state.pop("rep_job")
            if job.status == "done" and job.result is not None:
                st.session_state["repertoire"] = {"user": username, "games": info["games"], "report": job.result}
                n_fix = sum(len(s.fixes) for sits in job.result.values() for s in sits)
                queue_event("repertoire_ready", games=info["games"], fixes=n_fix)
            else:
                st.session_state["repertoire_error"] = True


def _building() -> None:
    """Progress screen until the repertoire is ready (it is the whole product, so nothing to show before)."""
    _, mid, _ = st.columns([1, 1, 1])
    with mid:
        st.image("logo.png", width="stretch")

    @st.fragment(run_every=2)
    def tick() -> None:
        _poll()
        if st.session_state.get("repertoire") is not None or st.session_state.get("repertoire_error"):
            st.rerun(scope="app")
        games = st.session_state["games_df"]
        hist, rep = st.session_state.get("history_job"), st.session_state.get("rep_job")
        st.markdown("### ⏳ Building your repertoire")
        if hist:
            job = background.get(hist["key"])
            done = f" ({job.done}/{job.total} months)" if job is not None and job.total else ""
            st.progress(0.25, text=f"Step 1 of 2 · reading up to a year of games{done}")
        elif rep:
            job = background.get(rep["key"])
            frac = (job.done / job.total) if job is not None and job.total else 0.0
            st.progress(0.5 + 0.5 * frac, text=f"Step 2 of 2 · Stockfish is reading your openings in {len(games)} games")
        elif not engine.find_stockfish():
            st.error("The chess engine (Stockfish) is not available here. Set STOCKFISH_PATH to run locally.")
        else:
            st.progress(0.5, text="Waiting for a free engine (the server is busy), starting in a moment…")
        st.caption("This takes 20-60 seconds the first time. Keep this tab open. Meanwhile: KLIMATE keeps your own "
                   "moves wherever they are sound, and changes only the moves that really cost you points.")
    tick()


# ------------------------------------------------------------------ the tool
def _refresh_latest() -> None:
    """Pull the newest games (cheap) and merge them in; the repertoire itself is kept."""
    u, p = st.session_state["username"], st.session_state["platform"]
    fresh = fetch_games(u, max_games=QUICK_MAX, months=QUICK_MONTHS, platform=p)
    if fresh.empty:
        return
    merged = pd.concat([fresh, st.session_state["games_df"]], ignore_index=True)
    key = "url" if "url" in merged.columns else None
    merged = merged.drop_duplicates(subset=[key] if key else None, keep="first")
    st.session_state["games_df"] = merged


def _tool() -> None:
    username, games = st.session_state["username"], st.session_state["games_df"]
    report = st.session_state["repertoire"]["report"]
    left, right = st.columns([3, 1])
    left.markdown(f"<div class='k-bar'><div class='who'>KLIMATE <span>| {username.upper()}</span></div>"
                  f"<div class='meta'>{len(games)} games · {st.session_state['platform'].replace('chesscom', 'Chess.com').replace('lichess', 'Lichess')}</div></div>",
                  unsafe_allow_html=True)
    if right.button("↺ Another player", width="stretch"):
        _reset()
        st.query_params.clear()
        st.rerun()
    tab = st.segmented_control("Section", ["📚 Repertoire", "🎯 Train", "🔁 Latest games"], default="📚 Repertoire",
                               key="tab", label_visibility="collapsed") or "📚 Repertoire"
    if st.session_state.get("_last_tab") != tab:
        st.session_state["_last_tab"] = tab
        queue_event("page_selected", page_name=tab)
    if tab == "📚 Repertoire":
        views_repertoire.render_repertoire(report)
    elif tab == "🎯 Train":
        views_drill.render_drill(username)
    else:
        if st.button("⟳ Check my newest games", help="Loads your games of the last month and checks them again"):
            with st.spinner("Loading your newest games…"):
                _refresh_latest()
            queue_event("latest_refreshed")
        views_repertoire.render_recent(st.session_state["games_df"], username, report)


def main() -> None:
    st.set_page_config(page_title="KLIMATE · Your Opening Repertoire", page_icon="icon.png", layout="wide",
                       menu_items={"About": "KLIMATE builds your personal opening repertoire from your own public "
                                            "Chess.com or Lichess games, finds where it leaks points and trains it. Free."})
    inject_ga()
    flush_ga_events()
    st.markdown(CSS, unsafe_allow_html=True)
    if "games_df" not in st.session_state:
        _landing()
    elif st.session_state.pop("repertoire_error", False):
        st.error("Something went wrong while reading your openings. Please try again.")
        if st.button("Try again"):
            st.session_state.pop("repertoire", None)
            st.rerun()
    elif st.session_state.get("repertoire") is None:
        _building()
    else:
        _tool()
    flush_ga_events()


if __name__ == "__main__":
    main()
