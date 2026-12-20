"""Keep training progress in the visitor's own browser (localStorage), so it survives without a bookmark.

The progress code is the same one carried in the ``rp`` URL parameter (see drill.encode). Nothing leaves the
browser. A tiny two-way component (components/storage) reads the value back into Python.
"""
from __future__ import annotations

from pathlib import Path
from typing import Optional

import streamlit.components.v1 as components

PREFIX = "klimate_rp:"
_storage = components.declare_component("klimate_storage", path=str(Path(__file__).parent / "components" / "storage"))


def _key(username: str) -> str:
    return PREFIX + username.strip().lower()


def save(username: str, code: str) -> None:
    """Store the current progress code for this player in the browser."""
    if username and code:
        _storage(op="set", name=_key(username), value=code, key="persist_set", default=None)


def load(username: str) -> Optional[str]:
    """The progress code saved in this browser, or None (also None on the very first run, before the browser answers)."""
    if not username:
        return None
    value = _storage(op="get", name=_key(username), key="persist_get", default=None)
    return value or None
