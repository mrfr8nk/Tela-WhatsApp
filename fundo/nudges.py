"""Gentle prompts: share/upload resources and join the Fundo AI WhatsApp channel.

State lives in store flags (JSON) so it survives restarts and is shared by the bot and the website.
"""
from __future__ import annotations

import json
import time

from . import store, theme

DAY = 86400
SHARE_EVERY_CHATS = 12
SHARE_GAP = 3 * DAY
CHANNEL_GAP = 7 * DAY


def _get(key: str) -> dict:
    try:
        v = json.loads(store.flag(key, "") or "{}")
        return v if isinstance(v, dict) else {}
    except Exception:  # noqa: BLE001
        return {}


def _put(key: str, d: dict) -> None:
    store.set_flag(key, json.dumps(d))


def channel_state(phone: str) -> dict:
    return _get(f"chan:{phone}")


def channel_joined(phone: str) -> bool:
    return bool(channel_state(phone).get("joined"))


def mark_channel(phone: str, joined: bool) -> None:
    d = channel_state(phone)
    d["last"] = int(time.time())
    if joined:
        d["joined"] = 1
    _put(f"chan:{phone}", d)


def channel_due(phone: str, now: float | None = None) -> bool:
    d = channel_state(phone)
    return not d.get("joined") and (now or time.time()) - d.get("last", 0) >= CHANNEL_GAP


def share_due(phone: str, bump: bool = True, now: float | None = None) -> bool:
    """Count a chat; True every SHARE_EVERY_CHATS chats (and not more than once per SHARE_GAP)."""
    now = now or time.time()
    d = _get(f"share:{phone}")
    d["n"] = d.get("n", 0) + 1
    due = d["n"] >= SHARE_EVERY_CHATS and now - d.get("last", 0) >= SHARE_GAP
    if due:
        d["n"] = 0
        d["last"] = int(now)
    if bump:
        _put(f"share:{phone}", d)
    return due


SHARE_TEXT = ("📤 *Got notes, past papers or a textbook?* Share them and help other students. "
              "Send *upload* and then as many files as you like, then type *done*. The admin approves them, and every 3 approved uploads earns you bonus chats.")
CHANNEL_TEXT = f"📢 *Follow the Fundo AI channel on WhatsApp* for study tips, new papers and updates:\n{theme.CHANNEL_URL}"
