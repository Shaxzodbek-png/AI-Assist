import os
import re
import sqlite3
import time
from config import DB_PATH

# Muddatli saqlash uchun ustunlar (core/retention.py): month=YYYY-MM, important 0/1,
# maybe=1 - shubhali (egasi oy oxirida hal qiladi), rated=0 - hali baholanmagan (o'chirilmaydi)
_RETENTION_COLUMNS = {
    "month": "TEXT",
    "important": "INTEGER DEFAULT 0",
    "maybe": "INTEGER DEFAULT 0",
    "rated": "INTEGER DEFAULT 0",
    "review_after": "TEXT",
}

# Parol, token, karta raqami kabi narsalar xotiraga yozilmaydi
SECRET_PATTERNS = [
    re.compile(r"\b\d{13,19}\b"),
    re.compile(r"(parol|password|token|api[_ ]?key|cvv)", re.I),
]


def _conn():
    os.makedirs(os.path.dirname(DB_PATH) or ".", exist_ok=True)
    c = sqlite3.connect(DB_PATH)
    c.execute(
        "CREATE TABLE IF NOT EXISTS messages ("
        "id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT DEFAULT CURRENT_TIMESTAMP, "
        "role TEXT, content TEXT)"
    )
    c.execute(
        "CREATE TABLE IF NOT EXISTS facts ("
        "id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT DEFAULT CURRENT_TIMESTAMP, "
        "text TEXT UNIQUE)"
    )
    have = {r[1] for r in c.execute("PRAGMA table_info(messages)")}
    added = False
    for col, typ in _RETENTION_COLUMNS.items():
        if col not in have:
            c.execute(f"ALTER TABLE messages ADD COLUMN {col} {typ}")
            added = True
    if added:  # eski yozuvlar: oyni ts dan olamiz (ts UTC, oy chegarasida farq sezilarsiz)
        c.execute("UPDATE messages SET month = substr(ts, 1, 7) WHERE month IS NULL")
        c.commit()
    return c


def is_secret(text):
    return any(p.search(text) for p in SECRET_PATTERNS)


def save_message(role, content):
    if is_secret(content):
        return False
    c = _conn()
    try:
        cur = c.execute("INSERT INTO messages (role, content, month) VALUES (?, ?, ?)",
                        (role, content, time.strftime("%Y-%m")))
        c.commit()
        return cur.lastrowid  # b<id> sifatida ko'rsatiladi
    finally:
        c.close()


def recent_messages(limit=20):
    c = _conn()
    try:
        rows = c.execute(
            "SELECT role, content FROM messages ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
    finally:
        c.close()
    return [{"role": r, "content": t} for r, t in reversed(rows)]


def recent_rows(limit=5):
    """Oxirgi xabarlar id va baholari bilan (/muhim ro'yxati uchun)."""
    c = _conn()
    c.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in c.execute(
            "SELECT id, role, content, important, maybe FROM messages ORDER BY id DESC LIMIT ?", (limit,))]
    finally:
        c.close()


def add_fact(text):
    if is_secret(text):
        return False
    c = _conn()
    try:
        c.execute("INSERT INTO facts (text) VALUES (?)", (text,))
        c.commit()
        return True
    except sqlite3.IntegrityError:
        return False
    finally:
        c.close()


def list_facts():
    c = _conn()
    try:
        return c.execute("SELECT id, text FROM facts ORDER BY id").fetchall()
    finally:
        c.close()


def delete_fact(fact_id):
    c = _conn()
    try:
        c.execute("DELETE FROM facts WHERE id = ?", (fact_id,))
        c.commit()
    finally:
        c.close()