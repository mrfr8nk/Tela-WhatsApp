"""SQLite store for everything Fundo remembers about students: profile, plan, usage, referrals, payments, library, gift codes.

Replaces the original MongoDB (one file, no external service, nothing to pay for or leak). One process owns the file; every
read-modify-write runs under one re-entrant lock.
"""
import json
import secrets
import sqlite3
import threading
import time

from settings import DATA_DIR

DB = DATA_DIR / "fundo.db"
_lock = threading.RLock()
_ready = False

USER_DEFAULTS = {
    "plan": "FREE", "credits": 0, "name": "", "email": "", "age": "", "school": "", "level_type": "", "level_label": "", "grade": "",
    "welcomed": 0, "referral_code": "", "referred_by": "", "referral_count": 0, "referred_users": "[]", "pending_referral": "",
    "extra_messages": 0, "extra_images": 0, "extra_projects": 0, "plan_activated_at": 0.0, "plan_expires_at": 0.0, "next_reset": 0.0,
    "last_active": 0.0, "last_reengage": 0.0, "blocked": 0, "uploads_approved": 0, "uploads_rewarded": 0, "joined_at": 0.0, "usage": "{}",
}
_JSON = {"referred_users", "usage"}


def _db() -> sqlite3.Connection:
    global _ready
    db = sqlite3.connect(DB, timeout=10)
    db.row_factory = sqlite3.Row
    if not _ready:
        with _lock:
            cols = ", ".join(f"{k} {'REAL' if isinstance(v, float) else 'INTEGER' if isinstance(v, int) else 'TEXT'} DEFAULT {json.dumps(v) if isinstance(v, str) else v}"
                             for k, v in USER_DEFAULTS.items())
            db.executescript(f"""
                CREATE TABLE IF NOT EXISTS users (phone TEXT PRIMARY KEY, {cols});
                CREATE TABLE IF NOT EXISTS payments (id INTEGER PRIMARY KEY AUTOINCREMENT, phone TEXT, reference TEXT, plan TEXT, amount REAL,
                    method TEXT, poll_url TEXT, status TEXT DEFAULT 'pending', created REAL);
                CREATE TABLE IF NOT EXISTS materials (id INTEGER PRIMARY KEY AUTOINCREMENT, category TEXT, board TEXT, level TEXT, grade TEXT,
                    subject TEXT, year TEXT, paper TEXT, title TEXT, file TEXT, sha256 TEXT UNIQUE, uploader TEXT, status TEXT DEFAULT 'pending',
                    created REAL, downloads INTEGER DEFAULT 0);
                CREATE TABLE IF NOT EXISTS gifts (code TEXT PRIMARY KEY, plan TEXT, max_uses INTEGER, used_by TEXT DEFAULT '[]', created REAL);
                CREATE TABLE IF NOT EXISTS flags (key TEXT PRIMARY KEY, value TEXT);
                CREATE TABLE IF NOT EXISTS reports (id INTEGER PRIMARY KEY AUTOINCREMENT, phone TEXT, text TEXT, ts REAL);
                CREATE INDEX IF NOT EXISTS idx_users_ref ON users(referral_code);
            """)
            try:
                DB.chmod(0o600)
            except OSError:
                pass
            _ready = True
    return db


def _row(r) -> dict | None:
    if r is None:
        return None
    d = dict(r)
    for k in _JSON:
        if k in d:
            try:
                d[k] = json.loads(d[k] or ("[]" if k == "referred_users" else "{}"))
            except ValueError:
                d[k] = [] if k == "referred_users" else {}
    return d


# ---- users ---------------------------------------------------------------------------------------------------------
def user(phone: str) -> dict:
    """The student's row (created on first sight)."""
    phone = str(phone)
    with _lock, _db() as db:
        db.execute("INSERT OR IGNORE INTO users (phone, joined_at) VALUES (?, ?)", (phone, time.time()))
        return _row(db.execute("SELECT * FROM users WHERE phone=?", (phone,)).fetchone())


def find(phone: str) -> dict | None:
    with _lock, _db() as db:
        return _row(db.execute("SELECT * FROM users WHERE phone=?", (str(phone),)).fetchone())


def update(phone: str, **fields) -> None:
    if not fields:
        return
    bad = set(fields) - set(USER_DEFAULTS)
    if bad:
        raise KeyError(f"unknown user fields: {bad}")
    vals = [json.dumps(v) if k in _JSON else v for k, v in fields.items()]
    with _lock, _db() as db:
        db.execute("INSERT OR IGNORE INTO users (phone, joined_at) VALUES (?, ?)", (str(phone), time.time()))
        db.execute(f"UPDATE users SET {', '.join(f'{k}=?' for k in fields)} WHERE phone=?", (*vals, str(phone)))


def add(phone: str, **deltas) -> None:
    """Atomic numeric increments, e.g. add(p, extra_messages=5, referral_count=1)."""
    with _lock, _db() as db:
        db.execute("INSERT OR IGNORE INTO users (phone, joined_at) VALUES (?, ?)", (str(phone), time.time()))
        db.execute(f"UPDATE users SET {', '.join(f'{k}={k}+?' for k in deltas)} WHERE phone=?", (*deltas.values(), str(phone)))


def users(limit: int = 0) -> list[dict]:
    with _lock, _db() as db:
        rows = db.execute("SELECT * FROM users ORDER BY joined_at DESC" + (f" LIMIT {int(limit)}" if limit else "")).fetchall()
    return [_row(r) for r in rows]


def by_referral_code(code: str) -> dict | None:
    with _lock, _db() as db:
        return _row(db.execute("SELECT * FROM users WHERE referral_code=?", (code.upper(),)).fetchone())


def new_referral_code(phone: str) -> str:
    u = user(phone)
    if u["referral_code"]:
        return u["referral_code"]
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    while True:
        code = "FUN" + "".join(secrets.choice(alphabet) for _ in range(5))
        if not by_referral_code(code):
            update(phone, referral_code=code)
            return code


# ---- payments ------------------------------------------------------------------------------------------------------
def add_payment(phone, reference, plan, amount, method, poll_url) -> int:
    with _lock, _db() as db:
        return db.execute("INSERT INTO payments (phone, reference, plan, amount, method, poll_url, created) VALUES (?,?,?,?,?,?,?)",
                          (phone, reference, plan, amount, method, poll_url, time.time())).lastrowid


def set_payment(pid: int, status: str) -> None:
    with _lock, _db() as db:
        db.execute("UPDATE payments SET status=? WHERE id=?", (status, pid))


def payments(status: str | None = None) -> list[dict]:
    with _lock, _db() as db:
        q, a = ("SELECT * FROM payments WHERE status=? ORDER BY id", (status,)) if status else ("SELECT * FROM payments ORDER BY id", ())
        return [dict(r) for r in db.execute(q, a).fetchall()]


# ---- gift codes ----------------------------------------------------------------------------------------------------
def make_gift(plan: str, max_uses: int = 1, code: str | None = None) -> str:
    code = (code or "".join(secrets.choice("ABCDEFGHJKLMNPQRSTUVWXYZ23456789") for _ in range(8))).upper()
    with _lock, _db() as db:
        db.execute("INSERT OR REPLACE INTO gifts (code, plan, max_uses, used_by, created) VALUES (?,?,?,?,?)", (code, plan, max(1, max_uses), "[]", time.time()))
    return code


def redeem_gift(code: str, phone: str) -> tuple[str | None, str]:
    """-> (plan or None, message)"""
    with _lock, _db() as db:
        r = db.execute("SELECT * FROM gifts WHERE code=?", (code.strip().upper(),)).fetchone()
        if not r:
            return None, "That gift code isn't valid. Check it and try again."
        used = json.loads(r["used_by"])
        if phone in used:
            return None, "You have already redeemed this gift code."
        if len(used) >= r["max_uses"]:
            return None, "This gift code has already been fully redeemed."
        db.execute("UPDATE gifts SET used_by=? WHERE code=?", (json.dumps(used + [phone]), r["code"]))
        return r["plan"], "ok"


# ---- flags / reports -----------------------------------------------------------------------------------------------
def flag(key: str, default=None):
    with _lock, _db() as db:
        r = db.execute("SELECT value FROM flags WHERE key=?", (key,)).fetchone()
    return json.loads(r["value"]) if r else default


def set_flag(key: str, value) -> None:
    with _lock, _db() as db:
        db.execute("INSERT OR REPLACE INTO flags (key, value) VALUES (?,?)", (key, json.dumps(value)))


def add_report(phone: str, text: str) -> int:
    with _lock, _db() as db:
        return db.execute("INSERT INTO reports (phone, text, ts) VALUES (?,?,?)", (phone, text[:2000], time.time())).lastrowid


# ---- materials library ---------------------------------------------------------------------------------------------
def add_material(**f) -> int | None:
    """None if a file with the same hash is already in the library."""
    cols = ("category", "board", "level", "grade", "subject", "year", "paper", "title", "file", "sha256", "uploader", "status")
    with _lock, _db() as db:
        try:
            return db.execute(f"INSERT INTO materials ({', '.join(cols)}, created) VALUES ({', '.join('?' * len(cols))}, ?)",
                              (*[f.get(c, "") for c in cols], time.time())).lastrowid
        except sqlite3.IntegrityError:
            return None


def material(mid: int) -> dict | None:
    with _lock, _db() as db:
        r = db.execute("SELECT * FROM materials WHERE id=?", (int(mid),)).fetchone()
    return dict(r) if r else None


def materials(status: str = "approved", category: str | None = None, board: str | None = None, level: str | None = None,
              subject: str | None = None, year: str | None = None, q: str | None = None, limit: int = 50, offset: int = 0) -> list[dict]:
    where, args = ["status=?"], [status]
    for col, val in (("category", category), ("board", board), ("level", level), ("year", year)):
        if val:
            where.append(f"LOWER({col})=LOWER(?)")
            args.append(val)
    if subject:
        where.append("LOWER(subject) LIKE ?")
        args.append(f"%{subject.lower()}%")
    if q:
        for word in q.lower().split()[:5]:
            where.append("(LOWER(title) LIKE ? OR LOWER(subject) LIKE ?)")
            args += [f"%{word}%", f"%{word}%"]
    with _lock, _db() as db:
        rows = db.execute(f"SELECT * FROM materials WHERE {' AND '.join(where)} ORDER BY year DESC, id DESC LIMIT ? OFFSET ?", (*args, limit, offset)).fetchall()
    return [dict(r) for r in rows]


def set_material_status(mid: int, status: str) -> None:
    with _lock, _db() as db:
        db.execute("UPDATE materials SET status=? WHERE id=?", (status, int(mid)))


def bump_download(mid: int) -> None:
    with _lock, _db() as db:
        db.execute("UPDATE materials SET downloads=downloads+1 WHERE id=?", (int(mid),))


def count_materials() -> dict:
    with _lock, _db() as db:
        return {r["status"]: r["n"] for r in db.execute("SELECT status, COUNT(*) n FROM materials GROUP BY status")}
