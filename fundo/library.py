"""Materials library: syllabuses, past papers, marking schemes, textbooks, notes. Starts empty; students upload, the owner approves.

Free students get FREE_DAILY downloads a day; paid plans are unlimited. Every 3rd approved upload earns a bonus (plans.reward_upload).
"""
import hashlib
import json
import re
import shutil
from pathlib import Path

from settings import DATA_DIR

from . import plans, store

DIR = DATA_DIR / "library"
CATEGORIES = {"syllabus": "Syllabuses", "paper": "Past exam papers", "marking": "Marking schemes", "textbook": "Textbooks", "notes": "Study notes"}
FREE_DAILY = 5
MAX_BYTES = 25 * 1024 * 1024


def search(q: str = "", category: str | None = None, limit: int = 10) -> list[dict]:
    return store.materials("approved", category=category, q=q or None, limit=limit)


def can_download(phone: str) -> tuple[bool, str]:
    if plans.is_owner(phone) or plans.unlimited_for_all():
        return True, ""
    u = plans.refresh(phone)
    if u["plan"] != "FREE":
        return True, ""
    used = int(u["usage"].get("d", {}).get("lib", 0))
    if used >= FREE_DAILY:
        return False, f"📚 Free plan: {FREE_DAILY} library downloads a day. Upgrade (send *plans*) or invite friends for unlimited use tomorrow."
    return True, ""


def count_download(phone: str, mid: int) -> None:
    store.bump_download(mid)
    if plans.is_owner(phone):
        return
    u = plans.refresh(phone)
    if u["plan"] == "FREE":
        usage = u["usage"]
        usage.setdefault("d", {})["lib"] = int(usage["d"].get("lib", 0)) + 1
        store.update(phone, usage=usage)


def path_of(m: dict) -> Path:
    return DIR / m["file"]


def guess_meta(filename: str, caption: str = "", ai: str = "") -> dict:
    """Best-effort metadata from the AI's JSON reply, the caption and the file name."""
    meta = {}
    try:
        t = ai[ai.find("{"):ai.rfind("}") + 1]
        meta = json.loads(t) if t else {}
    except ValueError:
        pass
    text = f"{filename} {caption}".lower()
    cat = str(meta.get("category", "")).lower()
    if cat not in CATEGORIES:
        cat = next((k for k, rx in (("marking", r"mark(ing)?[ _-]?scheme|\bms\b"), ("syllabus", r"syllabus"), ("textbook", r"textbook|book"), ("paper", r"paper|exam|p[1-6]\b|20\d\d")) if re.search(rx, text)), "notes")
    year = str(meta.get("year") or (re.search(r"(19|20)\d\d", text) or [""])[0] or "")
    board = str(meta.get("board") or ("Cambridge" if re.search(r"cambridge|igcse|caie", text) else "ZIMSEC"))
    return {"category": cat, "board": board, "level": str(meta.get("level") or ""), "subject": str(meta.get("subject") or "").strip()[:60],
            "year": year, "paper": str(meta.get("paper") or "")[:30], "title": str(meta.get("title") or Path(filename).stem)[:90]}


def add_upload(phone: str, src: Path, filename: str, meta: dict, owner_upload: bool = False) -> tuple[int | None, str]:
    """-> (material id or None if duplicate/too big, message). Owner uploads are approved at once."""
    if src.stat().st_size > MAX_BYTES:
        return None, "That file is too big (25 MB max)."
    sha = hashlib.sha256(src.read_bytes()).hexdigest()
    DIR.mkdir(parents=True, exist_ok=True)
    name = f"{sha[:16]}{Path(filename).suffix.lower() or '.pdf'}"
    shutil.copyfile(src, DIR / name)
    mid = store.add_material(**meta, file=name, sha256=sha, uploader=phone, status="approved" if owner_upload else "pending")
    if mid is None:
        return None, "That file is already in the library. Thank you!"
    return mid, "ok"


def approve(mid: int) -> dict | None:
    m = store.material(mid)
    if not m:
        return None
    store.set_material_status(mid, "approved")
    return m


def reject(mid: int) -> dict | None:
    m = store.material(mid)
    if m:
        store.set_material_status(mid, "rejected")
    return m


def label(m: dict) -> str:
    return " · ".join(x for x in (m["subject"] or m["title"], m["year"], m["paper"]) if x)[:24]
