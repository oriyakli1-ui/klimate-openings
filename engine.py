"""Where the Stockfish binary lives (local override, PATH, or the Debian package on Streamlit Cloud)."""
from __future__ import annotations

import os
import shutil
from typing import Optional


def find_stockfish() -> Optional[str]:
    """Path of a local Stockfish binary, or None (set STOCKFISH_PATH to override)."""
    for cand in (os.environ.get("STOCKFISH_PATH"), shutil.which("stockfish"), "/usr/games/stockfish", "/usr/bin/stockfish"):
        if cand and os.path.exists(cand):
            return cand
    return None
