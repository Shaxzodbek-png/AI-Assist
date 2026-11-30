# Userbot ma'lumotlari (SQLite): kontaktlar, namunalar, hisobotlar, yuborish navbati.
# Telegram bot va userbot alohida jarayonlar, shu baza orqali bog'lanadi.
import json
import os
import re
import sqlite3
import time

from config import DB_PATH

STATUSES = ("yangi", "aniqlanmoqda", "yetkazildi", "javob kutilmoqda")
URGENCY = ("past", "o'rta", "yuqori")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS contacts (
    id INTEGER PRIMARY KEY, name TEXT, username TEXT, purpose TEXT,
    urgency TEXT DEFAULT 'past', status TEXT DEFAULT 'yangi',
    updated_at REAL, asked INTEGER DEFAULT 0, history TEXT DEFAULT '[]');
CREATE TABLE IF NOT EXISTS examples (
    id INTEGER PRIMARY KEY AUTOINCREMENT, situation TEXT, reply TEXT,
    source TEXT, created_at REAL);
CREATE TABLE IF NOT EXISTS reports (
    msg_id INTEGER PRIMARY KEY, contact_id INTEGER, variants TEXT, situation TEXT);
CREATE TABLE IF NOT EXISTS outbox (
    id INTEGER PRIMARY KEY AUTOINCREMENT, contact_id INTEGER, text TEXT,
    sent INTEGER DEFAULT 0, created_at REAL);
-- Begona bilan har bir xabar (muddatli saqlash: core/retention.py)
CREATE TABLE IF NOT EXISTS guest_messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT, contact_id INTEGER, role TEXT, text TEXT,
    ts REAL, month TEXT, important INTEGER DEFAULT 0, maybe INTEGER DEFAULT 0,
    rated INTEGER DEFAULT 1, review_after TEXT);
CREATE INDEX IF NOT EXISTS gm_month ON guest_messages (month);
-- Egasi saqlagan xabarlar: hech qachon avto-o'chmaydi
CREATE TABLE IF NOT EXISTS important_messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT, source TEXT, orig_id INTEGER, contact_id INTEGER,
    contact_name TEXT, role TEXT, text TEXT, ts REAL, saved_at REAL, reason TEXT);
-- Fon vazifalar holati (oxirgi tozalash kuni, ko'rik oyi ...)
CREATE TABLE IF NOT EXISTS kv (key TEXT PRIMARY KEY, value TEXT);
-- Va'dalar va vazifalar daftari (core/commitments.py): hech qachon avto-o'chmaydi
CREATE TABLE IF NOT EXISTS commitments (
    id INTEGER PRIMARY KEY AUTOINCREMENT, contact_id INTEGER, contact_name TEXT, text TEXT,
    due TEXT, due_time TEXT, accuracy TEXT DEFAULT 'aniq', status TEXT DEFAULT 'kutilmoqda',
    source_ref TEXT, source_text TEXT, created_at REAL,
    reminded_before INTEGER DEFAULT 0, reminded_day INTEGER DEFAULT 0);
-- Hujjatlar (modules/documents): 3 oy saqlanadi, keep=1 bo'lsa doimiy (/hujjat-saqla)
CREATE TABLE IF NOT EXISTS documents (
    id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT, kind TEXT, pages INTEGER, chars INTEGER,
    summary TEXT, created_at REAL, keep INTEGER DEFAULT 0, scanned_pages TEXT DEFAULT '[]',
    pages_read INTEGER DEFAULT 0, pending_path TEXT);
CREATE TABLE IF NOT EXISTS doc_chunks (
    id INTEGER PRIMARY KEY AUTOINCREMENT, doc_id INTEGER, idx INTEGER, loc TEXT, text TEXT);
CREATE INDEX IF NOT EXISTS dc_doc ON doc_chunks (doc_id);
-- Yakshanba kuzatuvlari: tasdiqlansa facts ga, aks holda yozilmaydi (7 kunda eskiradi)
CREATE TABLE IF NOT EXISTS observations (
    id INTEGER PRIMARY KEY AUTOINCREMENT, text TEXT, evidence TEXT, created_at REAL);
-- Tasdiq kutayotgan takliflar: "Yo'q" yoki 3 kun javobsiz - o'chadi
CREATE TABLE IF NOT EXISTS commitment_candidates (
    id INTEGER PRIMARY KEY AUTOINCREMENT, contact_id INTEGER, contact_name TEXT, text TEXT,
    due TEXT, due_time TEXT, accuracy TEXT, phrase TEXT, source_ref TEXT, source_text TEXT,
    created_at REAL);
"""
HISTORY_LIMIT = 30
RELATIONS = ("oila", "hamkasb", "do'st", "begona", "boshqa")
# Keyin qo'shilgan ustunlar: eski bazaga avtomatik qo'shiladi
_EXTRA_COLUMNS = {
    "relation": "TEXT",                       # oila/hamkasb/do'st/begona/boshqa
    "turns": "INTEGER DEFAULT 0",             # odamdan kelgan xabarlar (almashinuvlar) soni
    "reported": "INTEGER DEFAULT 0",          # shu suhbat bo'yicha hisobot yuborilganmi
    "relation_asked": "INTEGER DEFAULT 0",    # egasidan "bu kim?" so'ralganmi
    "note": "TEXT",                           # egasining shu odam haqidagi ko'rsatmasi
    "topics": "TEXT DEFAULT '[]'",            # shu suhbatda egasiga yuborilgan qaror mavzulari
    "clarify": "INTEGER DEFAULT 0",           # pul/uchrashuv maqsadini aniqlash savollari soni
    "holds": "INTEGER DEFAULT 0",             # shu suhbatda ishlatilgan kutish javoblari soni
    "last_hold": "TEXT",                      # oxirgi kutish javobi (ketma-ket takrorlanmasin)
    "decision": "TEXT",                       # aniqlanayotgan qaror turi: pul | uchrashuv (savol berilgan)
}
_EXTRA_REPORT_COLUMNS = {
    "kind": "TEXT DEFAULT 'report'",          # report | relation
    "created_at": "REAL",                     # muddat bilan tozalash uchun
    "guest_text": "TEXT",                     # hisobot paytidagi odam xabari (namuna uchun)
    "level": "TEXT",                          # green | yellow | red
    "topic": "TEXT",
}
# Namunalar (tuzatishlardan o'rganish). source: tanlandi | tahrirlandi | o'zim
_EXTRA_EXAMPLE_COLUMNS = {
    "guest_text": "TEXT",                     # odamning xabari (300 belgigacha)
    "contact_id": "INTEGER",
    "relation": "TEXT",
    "pronoun": "TEXT",                        # sen | siz
    "level": "TEXT",
    "topic": "TEXT",
    "proposed": "TEXT DEFAULT '[]'",          # Radiuz taklif qilgan variantlar
}


def _conn():
    os.makedirs(os.path.dirname(DB_PATH) or ".", exist_ok=True)
    c = sqlite3.connect(DB_PATH, timeout=10)
    c.row_factory = sqlite3.Row
    c.executescript(_SCHEMA)
    for table, extra in (("contacts", _EXTRA_COLUMNS), ("reports", _EXTRA_REPORT_COLUMNS),
                         ("examples", _EXTRA_EXAMPLE_COLUMNS)):
        have = {r["name"] for r in c.execute(f"PRAGMA table_info({table})")}
        for col, typ in extra.items():
            if col not in have:
                c.execute(f"ALTER TABLE {table} ADD COLUMN {col} {typ}")
                if (table, col) == ("reports", "created_at"):  # eski hisobotlar: hozirdan sanaladi
                    c.execute("UPDATE reports SET created_at = ? WHERE created_at IS NULL", (time.time(),))
                c.commit()
    return c


def _run(sql, args=(), fetch=None):
    c = _conn()
    try:
        cur = c.execute(sql, args)
        c.commit()
        if fetch == "one":
            return cur.fetchone()
        if fetch == "all":
            return cur.fetchall()
        return cur.lastrowid
    finally:
        c.close()


# --- kontaktlar ---

def get_contact(cid):
    row = _run("SELECT * FROM contacts WHERE id = ?", (cid,), "one")
    if not row:
        return None
    d = dict(row)
    d["history"] = json.loads(d["history"] or "[]")
    d["topics"] = json.loads(d.get("topics") or "[]")
    return d


def ensure_contact(cid, name, username):
    _run("INSERT OR IGNORE INTO contacts (id, name, username, updated_at) VALUES (?, ?, ?, ?)",
         (cid, name, username, time.time()))
    _run("UPDATE contacts SET name = ?, username = ? WHERE id = ?", (name, username, cid))
    return get_contact(cid)


def update_contact(cid, **fields):
    if "status" in fields and fields["status"] not in STATUSES:
        raise ValueError(fields["status"])
    if "urgency" in fields and fields["urgency"] not in URGENCY:
        fields["urgency"] = "o'rta"
    if "relation" in fields and fields["relation"] not in RELATIONS:
        raise ValueError(fields["relation"])
    if "history" in fields:
        fields["history"] = json.dumps(fields["history"][-HISTORY_LIMIT:], ensure_ascii=False)
    if "topics" in fields:
        fields["topics"] = json.dumps(fields["topics"][-50:], ensure_ascii=False)
    fields["updated_at"] = time.time()
    cols = ", ".join(f"{k} = ?" for k in fields)
    _run(f"UPDATE contacts SET {cols} WHERE id = ?", (*fields.values(), cid))


def reset_contact(cid):
    """Yangi suhbat: munosabat (relation) saqlanib qoladi."""
    update_contact(cid, status="yangi", purpose=None, urgency="past", asked=0,
                   turns=0, reported=0, history=[], topics=[], clarify=0, holds=0, last_hold=None, decision=None)


def add_history(cid, role, text):
    c = get_contact(cid)
    update_contact(cid, history=c["history"] + [{"role": role, "content": text}])


# --- hisobotlar (bot xabari -> kontakt + variantlar) ---

def add_report(msg_id, cid, variants, situation, kind="report", guest_text=None, level=None, topic=None):
    _run("INSERT OR REPLACE INTO reports (msg_id, contact_id, variants, situation, kind, created_at, "
         "guest_text, level, topic) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
         (msg_id, cid, json.dumps(variants, ensure_ascii=False), situation, kind, time.time(),
          guest_text, level, topic))


def get_report(msg_id):
    row = _run("SELECT * FROM reports WHERE msg_id = ?", (msg_id,), "one")
    if not row:
        return None
    d = dict(row)
    d["variants"] = json.loads(d["variants"] or "[]")
    return d


# --- namunalar ---

EXAMPLE_KINDS = ("tanlandi", "tahrirlandi", "o'zim")


def pronoun(c):
    """Oila/do'st - 'sen', qolganlar - 'siz'. Egasining ko'rsatmasidagi 'sen'/'siz' ustun."""
    note = re.sub(r"[‘’ʻʼ`´]", "'", (c or {}).get("note") or "").lower()
    if re.search(r"\bsiz\b", note):
        return "siz"
    if re.search(r"\bsen\b", note):
        return "sen"
    return "sen" if (c or {}).get("relation") in ("oila", "do'st") else "siz"


def _words(text):
    return {w for w in re.findall(r"[\w']+", re.sub(r"[‘’ʻʼ`´]", "'", (text or "").lower())) if len(w) > 2}


def jaccard(a, b):
    wa, wb = _words(a), _words(b)
    return len(wa & wb) / len(wa | wb) if wa and wb else 0.0


def add_example(situation, reply, source, guest_text=None, contact_id=None, relation=None,
                pronoun_=None, level=None, topic=None, proposed=None):
    """Egasining javobini namuna sifatida saqlaydi. Takror (bir xil javob + o'xshash xabar) - None."""
    guest_text = (guest_text or "")[:300] or None
    for r in _run("SELECT reply, guest_text, situation FROM examples WHERE reply = ?", (reply,), "all"):
        if jaccard(r["guest_text"] or r["situation"], guest_text or situation) >= 0.6:
            return None
    return _run("INSERT INTO examples (situation, reply, source, created_at, guest_text, contact_id, "
                "relation, pronoun, level, topic, proposed) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (situation, reply, source, time.time(), guest_text, contact_id, relation, pronoun_,
                 level, topic, json.dumps(proposed or [], ensure_ascii=False)))


def similar_examples(text, relation=None, pronoun_=None, k=5):
    """Hozirgi xabarga eng o'xshash namunalar (3-5 ta). Shu munosabat/murojaat va egasi
    o'zi yozgan/tahrirlagan javoblar ustun turadi."""
    if not _words(text):
        return []
    rows = _run("SELECT * FROM examples ORDER BY id DESC LIMIT 500", fetch="all")
    scored = []
    for r in map(dict, rows):
        sim = jaccard(text, r.get("guest_text") or r["situation"])
        if sim <= 0.1:
            continue
        score = sim
        if relation and r.get("relation") == relation:
            score += 0.15
        elif pronoun_ and r.get("pronoun") == pronoun_:
            score += 0.08
        if r.get("source") in ("tahrirlandi", "o'zim"):
            score += 0.1
        elif r.get("source") == "kuzatuv":   # egasi o'zi yozgan haqiqiy javob
            score += 0.08
        r["proposed"] = json.loads(r.get("proposed") or "[]")
        scored.append((score, r))
    scored.sort(key=lambda x: x[0], reverse=True)
    return [r for _, r in scored[:k]]


def list_examples(limit=10):
    return [dict(r) for r in _run("SELECT * FROM examples ORDER BY id DESC LIMIT ?", (limit,), "all")]


def delete_example(eid):
    if not _run("SELECT 1 FROM examples WHERE id = ?", (eid,), "one"):
        return False
    _run("DELETE FROM examples WHERE id = ?", (eid,))
    return True


# --- xabarlar jurnali (muddatli saqlash) ---

def log_message(cid, role, text, rating):
    """rating: 1 | 0 | 'maybe'. Xabar id sini qaytaradi (g<id> ko'rinishida ko'rsatiladi)."""
    important = 1 if rating == 1 else 0
    maybe = 1 if rating == "maybe" else 0
    return _run("INSERT INTO guest_messages (contact_id, role, text, ts, month, important, maybe) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (cid, role, text, time.time(), time.strftime("%Y-%m"), important, maybe))


def last_rating(cid):
    """Kontaktning oxirgi kiruvchi xabari bahosi (javoblar shuni meros qiladi)."""
    row = _run("SELECT important, maybe FROM guest_messages WHERE contact_id = ? AND role = 'user' "
               "ORDER BY id DESC LIMIT 1", (cid,), "one")
    if not row:
        return 0
    return 1 if row["important"] else ("maybe" if row["maybe"] else 0)


def recent_guest_messages(limit=10):
    return [dict(r) for r in _run(
        "SELECT g.id, g.role, g.text, g.ts, g.important, g.maybe, c.name FROM guest_messages g "
        "LEFT JOIN contacts c ON c.id = g.contact_id ORDER BY g.id DESC LIMIT ?", (limit,), fetch="all")]


def kv_get(key):
    row = _run("SELECT value FROM kv WHERE key = ?", (key,), "one")
    return row["value"] if row else None


def kv_set(key, value):
    _run("INSERT OR REPLACE INTO kv (key, value) VALUES (?, ?)", (key, str(value)))


def kv_del(key):
    _run("DELETE FROM kv WHERE key = ?", (key,))


# --- oxirgi bildirishnoma (bot chatidagi "unga yoz" kimga ketishini bilish uchun) ---

def set_last_notice(cid, name, msg_id=None):
    kv_set("last_notice", json.dumps({"contact_id": cid, "name": name, "msg_id": msg_id, "ts": time.time()},
                                     ensure_ascii=False))


def last_notice(window, now=None):
    """Oxirgi `window` soniya ichidagi bildirishnoma {contact_id, name, msg_id, ts} yoki None."""
    try:
        d = json.loads(kv_get("last_notice") or "null")
    except ValueError:
        return None
    if not d or (now or time.time()) - float(d.get("ts") or 0) > window:
        return None
    return d


# --- yuborish navbati ---

def outbox_add(cid, text):
    _run("INSERT INTO outbox (contact_id, text, created_at) VALUES (?, ?, ?)",
         (cid, text, time.time()))


def outbox_pending():
    return [dict(r) for r in _run("SELECT * FROM outbox WHERE sent = 0 ORDER BY id", fetch="all")]


def outbox_done(oid):
    _run("UPDATE outbox SET sent = 1 WHERE id = ?", (oid,))
