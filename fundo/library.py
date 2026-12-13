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
    """Local file for a material; CDN-hosted ones (url only) are downloaded on first use and cached."""
    if m.get("file") and (DIR / m["file"]).is_file():
        return DIR / m["file"]
    if not m.get("url"):
        raise FileNotFoundError("material has no file")
    import requests
    DIR.mkdir(parents=True, exist_ok=True)
    ext = Path(m["url"].split("?")[0]).suffix.lower()
    ext = ext if ext in (".pdf", ".docx", ".pptx", ".jpg", ".jpeg", ".png", ".epub", ".zip") else ".pdf"
    dest = DIR / f"cdn_{m['id']}{ext}"
    if dest.is_file() and dest.stat().st_size:
        return dest
    with requests.get(m["url"], stream=True, timeout=60) as r:
        r.raise_for_status()
        tmp, size = dest.with_suffix(dest.suffix + ".part"), 0
        with open(tmp, "wb") as f:
            for chunk in r.iter_content(1 << 16):
                size += len(chunk)
                if size > MAX_BYTES * 2:
                    tmp.unlink(missing_ok=True)
                    raise ValueError("file too big")
                f.write(chunk)
    tmp.replace(dest)
    return dest


def add_url(meta: dict, url: str, status: str = "approved") -> int | None:
    """Register a CDN/Mongo-hosted file (no download until someone asks for it)."""
    return store.add_material(**meta, url=url, status=status, uploader=meta.get("uploader", "owner"))


def import_json(rows: list[dict]) -> int:
    """Bulk import: [{category, board, level, grade, subject, year, paper, title, url}] -> approved library entries."""
    n = 0
    for r in rows:
        if not r.get("url") or not r.get("title"):
            continue
        meta = {k: str(r.get(k, "")) for k in ("category", "board", "level", "grade", "subject", "year", "paper", "title")}
        meta["category"] = meta["category"] if meta["category"] in CATEGORIES else "notes"
        meta["board"] = meta["board"] or "ZIMSEC"
        if add_url(meta, r["url"]):
            n += 1
    return n


_STOP = {"the", "a", "an", "of", "for", "me", "i", "want", "need", "please", "send", "get", "give", "book", "textbook", "pdf", "paper", "past", "and", "on", "in", "to", "my"}


def smart_search(q: str, limit: int = 10) -> list[dict]:
    """Forgiving search: every meaningful word must hit title/subject/year/board/level, falling back to ANY word, best matches first."""
    words = [w for w in re.findall(r"[a-z0-9]+", q.lower()) if w not in _STOP and len(w) > 1]
    if not words:
        return store.materials("approved", limit=limit)
    rows = store.materials("approved", limit=500)
    scored = []
    for r in rows:
        hay = " ".join(str(r.get(k, "")) for k in ("title", "subject", "year", "board", "level", "grade", "paper", "category")).lower()
        hits = sum(w in hay for w in words)
        if hits:
            scored.append((hits, r["downloads"], r))
    scored.sort(key=lambda t: (-t[0], -t[1]))
    best = scored[0][0] if scored else 0
    return [r for h, _, r in scored if h >= max(1, best - (1 if best > 2 else 0))][:limit]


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
