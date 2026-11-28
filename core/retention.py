# Muddatli saqlash: xabarlarni baholash, eski oddiy xabarlarni o'chirish, "maybe" ko'rigi.
#
# Saqlanadi: joriy oy + (RETENTION_MONTHS-1) oldingi oy. Undan eski important=0 va maybe=0
# (va baholangan) xabarlar o'chiriladi. Hech qachon o'chmaydi: important_messages, facts, examples
# (kelajakdagi commitments ham). "maybe" xabarlar egasi hal qilmaguncha o'chmaydi.
# Xabar id lari: g<id> - begona bilan yozishma (guest_messages), b<id> - bot suhbati (messages).
import calendar
import datetime
import json
import os
import re
import shutil
import time

from config import DB_PATH, DATA_DIR, LOG_DIR, RETENTION_MONTHS, MODEL_FAST
from core.guest import needs_decision, classify, is_very_personal, normalize
from core.prompts import RATE_PROMPT
from memory import db as mdb
from userbot import store

DOC_RE = re.compile(r"(hujjat|shartnoma|kelishuv|kelishdik|kelishamiz|pasport|passport|guvohnoma|"
                    r"diplom|ishonchnoma|kafolat|va'da)", re.I)
TABLES = {"g": "guest_messages", "b": "messages"}
TEXT_COL = {"g": "text", "b": "content"}
NEVER_PURGED = ("important_messages", "facts", "examples", "commitments")


# ---------- baholash ----------

def hint_important(text):
    """Kod bo'yicha aniq muhim: pul, kelishuv, shartnoma, hujjat, uchrashuv, shaxsiy ma'lumot."""
    t = normalize(text or "")
    return (needs_decision(t) or is_very_personal(t) or classify(t) in ("shaxsiy", "muhim")
            or bool(DOC_RE.search(t)))


def combine(text, model_value):
    """Kod + model bahosi -> 1 | 0 | 'maybe'. Kod topsa har doim 1. Model aytmasa - 'maybe'."""
    if hint_important(text):
        return 1
    v = str(model_value).strip().lower() if model_value is not None else ""
    if v in ("1", "true", "ha"):
        return 1
    if v in ("0", "false", "yo'q", "yoq"):
        return 0
    return "maybe"


def rate_bot_pending(limit=5):
    """Bot suhbatidagi baholanmagan xabarlarni MODEL_FAST bilan baholaydi (fonda).
    Baholanmagan xabar hech qachon o'chirilmaydi. Nechta baholanganini qaytaradi."""
    from core.llm import chat  # testlarda almashtirish oson bo'lsin
    c = _db()
    try:
        rows = c.execute("SELECT id, content FROM messages WHERE rated = 0 ORDER BY id LIMIT ?",
                         (limit,)).fetchall()
    finally:
        c.close()
    done = 0
    for r in rows:
        text = r["content"] or ""
        if hint_important(text):
            rating = 1
        else:
            try:
                raw = "".join(chat([{"role": "system", "content": RATE_PROMPT},
                                    {"role": "user", "content": text[:2000]}],
                                   model=MODEL_FAST, fmt="json"))
                m = re.search(r"\{.*\}", raw, re.S)
                rating = combine(text, json.loads(m.group(0) if m else raw).get("muhimlik"))
            except Exception:
                break  # Ollama ishlamayapti: keyingi safar
        _set_rating("b", r["id"], rating)
        done += 1
    return done


def _set_rating(src, mid, rating):
    c = _db()
    try:
        c.execute(f"UPDATE {TABLES[src]} SET important = ?, maybe = ?, rated = 1 WHERE id = ?",
                  (1 if rating == 1 else 0, 1 if rating == "maybe" else 0, mid))
        c.commit()
    finally:
        c.close()


# ---------- oylar ----------

def current_month():
    return time.strftime("%Y-%m")


def month_add(month, delta):
    y, m = map(int, month.split("-"))
    idx = y * 12 + (m - 1) + delta
    return f"{idx // 12:04d}-{idx % 12 + 1:02d}"


def cutoff_month(now_month=None):
    """Shu oydan eski xabarlar muddati o'tgan (masalan 2026-11 da: 2026-09)."""
    return month_add(now_month or current_month(), -(RETENTION_MONTHS - 1))


def month_start_ts(month):
    y, m = map(int, month.split("-"))
    return time.mktime(datetime.datetime(y, m, 1).timetuple())


def is_last_day_of_month(now=None):
    now = now or datetime.datetime.now()
    return now.day == calendar.monthrange(now.year, now.month)[1]


# ---------- baza ----------

def _db():
    mdb._conn().close()      # messages jadvali va ustunlari bo'lsin
    return store._conn()     # guest_messages, important_messages, kv ... (row_factory bilan)


def purge(dry_run=False, now_month=None):
    """Muddati o'tgan oddiy xabarlarni o'chiradi. Har toifa bo'yicha sonlarni qaytaradi."""
    cut = cutoff_month(now_month)
    cut_ts = month_start_ts(cut)
    where = "month < ? AND important = 0 AND maybe = 0 AND rated = 1"
    counts = {}
    c = _db()
    try:
        c.execute("PRAGMA secure_delete = ON")  # o'chirilgan matn fayl ichida qolmasin
        q = {
            "begona_xabarlar": (f"FROM guest_messages WHERE {where}", (cut,)),
            "bot_xabarlar": (f"FROM messages WHERE {where}", (cut,)),
            "hisobotlar": ("FROM reports WHERE created_at < ?", (cut_ts,)),
            "outbox": ("FROM outbox WHERE sent = 1 AND created_at < ?", (cut_ts,)),
        }
        for name, (tail, args) in q.items():
            counts[name] = c.execute(f"SELECT COUNT(*) {tail}", args).fetchone()[0]
            if not dry_run and counts[name]:
                c.execute(f"DELETE {tail}", args)
        # Hujjatlar: 3 oydan eski, /hujjat-saqla qilinmagan (keep=0) - matni bilan birga o'chadi
        old_docs = c.execute("SELECT id, pending_path FROM documents WHERE created_at < ? AND keep = 0",
                             (cut_ts,)).fetchall()
        counts["hujjatlar"] = len(old_docs)
        if not dry_run:
            for d in old_docs:
                c.execute("DELETE FROM doc_chunks WHERE doc_id = ?", (d["id"],))
                c.execute("DELETE FROM documents WHERE id = ?", (d["id"],))
                if d["pending_path"] and os.path.exists(d["pending_path"]):
                    os.remove(d["pending_path"])
        hist = ("FROM contacts WHERE updated_at < ? AND (history != '[]' OR topics != '[]')", (cut_ts,))
        counts["kontakt_tarixi"] = c.execute(f"SELECT COUNT(*) {hist[0]}", hist[1]).fetchone()[0]
        if not dry_run and counts["kontakt_tarixi"]:
            c.execute(f"UPDATE contacts SET history = '[]', topics = '[]' "
                      f"WHERE updated_at < ? AND (history != '[]' OR topics != '[]')", hist[1])
        c.commit()
        if not dry_run and any(counts.values()):
            c.execute("VACUUM")
    finally:
        c.close()
    old_logs = _old_logs(cut)
    counts["loglar"] = len(old_logs)
    if not dry_run:
        for p in old_logs:
            os.remove(p)
    counts["_cutoff"] = cut
    return counts


def _old_logs(cut):
    if not os.path.isdir(LOG_DIR):
        return []
    out = []
    for f in os.listdir(LOG_DIR):
        m = re.search(r"-(\d{4}-\d{2})\.log$", f)
        if m and m.group(1) < cut:
            out.append(os.path.join(LOG_DIR, f))
    return out


# ---------- muhim xabarlar ----------

def parse_ref(ref):
    """'g123' / 'b45' -> ('g', 123). Noto'g'ri bo'lsa None."""
    m = re.fullmatch(r"\s*([gb])(\d+)\s*", (ref or "").lower())
    return (m.group(1), int(m.group(2))) if m else None


def _fetch(c, src, mid):
    if src == "g":
        row = c.execute("SELECT g.*, c.name AS cname, c.username FROM guest_messages g "
                        "LEFT JOIN contacts c ON c.id = g.contact_id WHERE g.id = ?", (mid,)).fetchone()
    else:
        row = c.execute("SELECT * FROM messages WHERE id = ?", (mid,)).fetchone()
    return dict(row) if row else None


def _ts(src, row):
    if src == "g":
        return row["ts"]
    try:
        return calendar.timegm(time.strptime(row["ts"], "%Y-%m-%d %H:%M:%S"))  # SQLite ts UTC
    except (TypeError, ValueError):
        return None


def save_important(src, mid, reason="qo'lda"):
    """Xabarni important_messages ga ko'chiradi (abadiy). Topilmasa False."""
    c = _db()
    try:
        row = _fetch(c, src, mid)
        if not row:
            return False
        exists = c.execute("SELECT 1 FROM important_messages WHERE source = ? AND orig_id = ?",
                           (src, mid)).fetchone()
        if not exists:
            c.execute("INSERT INTO important_messages (source, orig_id, contact_id, contact_name, role, "
                      "text, ts, saved_at, reason) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                      (src, mid, row.get("contact_id"), row.get("cname") or ("bot suhbati" if src == "b" else None),
                       row["role"], row[TEXT_COL[src]], _ts(src, row), time.time(), reason))
        c.execute(f"UPDATE {TABLES[src]} SET important = 1, maybe = 0, rated = 1 WHERE id = ?", (mid,))
        c.commit()
        return True
    finally:
        c.close()


# ---------- oy oxiri "maybe" ko'rigi ----------

def next_maybe(now_month=None):
    """Navbatdagi shubhali xabar ('g', id) yoki None. 'Keyinroq' bosilganlar kelasi oygacha chiqmaydi."""
    now_month = now_month or current_month()
    c = _db()
    try:
        for src in ("g", "b"):
            # Begona yozishmasida faqat odam xabari so'raladi; Radiuz javoblari qarorni meros oladi
            only_user = "AND role = 'user'" if src == "g" else ""
            row = c.execute(f"SELECT id FROM {TABLES[src]} WHERE maybe = 1 {only_user} AND "
                            f"(review_after IS NULL OR review_after <= ?) ORDER BY id LIMIT 1",
                            (now_month,)).fetchone()
            if row:
                return src, row["id"]
        return None
    finally:
        c.close()


def describe(src, mid):
    """Ko'rik uchun matn: kim, sana, kim yozgan, matn va biroz kontekst."""
    c = _db()
    try:
        row = _fetch(c, src, mid)
        if not row:
            return None
        ts = _ts(src, row)
        when = time.strftime("%Y-%m-%d %H:%M", time.localtime(ts)) if ts else "?"
        if src == "g":
            uname = f" @{row['username']}" if row.get("username") else ""
            who = f"{row.get('cname') or 'begona'}{uname} (id {row['contact_id']})"
            author = "odam" if row["role"] == "user" else "Radiuz (sizning nomingizdan)"
            ctx = c.execute("SELECT role, text FROM guest_messages WHERE contact_id = ? AND id < ? "
                            "ORDER BY id DESC LIMIT 2", (row["contact_id"], mid)).fetchall()
            ctx_lines = [f"  {'odam' if r['role'] == 'user' else 'Radiuz'}: {r['text'][:200]}"
                         for r in reversed(ctx)]
            text = row["text"]
        else:
            who = "Bot suhbati (siz va Radiuz)"
            author = "siz" if row["role"] == "user" else "Radiuz"
            ctx_lines = []
            text = row["content"]
        lines = [f"🤔 Shubhali xabar {src}{mid}", f"Kim: {who}", f"Sana: {when}", f"Yozgan: {author}"]
        if ctx_lines:
            lines += ["Oldingi xabarlar:"] + ctx_lines
        lines += ["", f"Matn: {text[:3000]}"]
        return "\n".join(lines)
    finally:
        c.close()


def _with_replies(c, src, mid):
    """Xabar id si + (begona uchun) Radiuzning shu xabardan keyingi javoblari (keyingi odam xabarigacha)."""
    ids = [mid]
    if src == "g":
        row = c.execute("SELECT contact_id FROM guest_messages WHERE id = ?", (mid,)).fetchone()
        if row:
            for r in c.execute("SELECT id, role FROM guest_messages WHERE contact_id = ? AND id > ? "
                               "ORDER BY id", (row["contact_id"], mid)):
                if r["role"] == "user":
                    break
                ids.append(r["id"])
    return ids


def decide(src, mid, action, now_month=None):
    """action: save | del | later. Natija matnini qaytaradi."""
    c = _db()
    try:
        ids = _with_replies(c, src, mid)
    finally:
        c.close()
    if action == "save":
        ok = save_important(src, mid, "oy ko'rigi")
        for rid in ids[1:]:
            save_important(src, rid, "oy ko'rigi (javob)")
        return "Saqlandi (muhim)" if ok else "Topilmadi"
    marks = ",".join("?" * len(ids))
    c = _db()
    try:
        if action == "del":
            c.execute("PRAGMA secure_delete = ON")
            c.execute(f"DELETE FROM {TABLES[src]} WHERE id IN ({marks})", ids)
            msg = "O'chirildi"
        else:
            nxt = month_add(now_month or current_month(), 1)
            c.execute(f"UPDATE {TABLES[src]} SET review_after = ? WHERE id IN ({marks})", (nxt, *ids))
            msg = f"Keyinroq ({nxt} da yana so'rayman)"
        c.commit()
        return msg + (f" (+{len(ids) - 1} ta javob)" if len(ids) > 1 else "")
    finally:
        c.close()


# ---------- statistika ----------

def _size(path):
    try:
        return os.path.getsize(path)
    except OSError:
        return 0


def _mb(n):
    return f"{n / 1024 / 1024:.1f} MB"


def stats():
    c = _db()
    try:
        def by_month(table):
            return c.execute(f"SELECT month, COUNT(*) n, SUM(important) imp, SUM(maybe) mb FROM {table} "
                             f"GROUP BY month ORDER BY month DESC").fetchall()
        g, b = by_month("guest_messages"), by_month("messages")
        imp = c.execute("SELECT COUNT(*) FROM important_messages").fetchone()[0]
        maybe = (c.execute("SELECT COUNT(*) FROM guest_messages WHERE maybe = 1 AND role = 'user'").fetchone()[0]
                 + c.execute("SELECT COUNT(*) FROM messages WHERE maybe = 1").fetchone()[0])
        unrated = c.execute("SELECT COUNT(*) FROM messages WHERE rated = 0").fetchone()[0]
        ndocs, nkeep = c.execute("SELECT COUNT(*), COALESCE(SUM(keep), 0) FROM documents").fetchone()
    finally:
        c.close()
    free = shutil.disk_usage(DATA_DIR).free if os.path.isdir(DATA_DIR) else 0
    logs = sum(_size(os.path.join(LOG_DIR, f)) for f in os.listdir(LOG_DIR)) if os.path.isdir(LOG_DIR) else 0
    lines = [f"📦 Xotira: {DATA_DIR}",
             f"Baza: {_mb(_size(DB_PATH))}, loglar: {_mb(logs)}, diskda bo'sh: {free / 1024**3:.1f} GB",
             f"Saqlanadi: {cutoff_month()} va undan keyingi oylar",
             f"Muhim (abadiy): {imp} | shubhali (ko'rik kutmoqda): {maybe} | baholanmagan: {unrated}",
             f"Hujjatlar: {ndocs} (doimiy: {nkeep})",
             "", "Begona yozishmalar (oy: jami / muhim / shubhali):"]
    lines += [f"  {r['month']}: {r['n']} / {r['imp'] or 0} / {r['mb'] or 0}" for r in g] or ["  yo'q"]
    lines += ["Bot suhbati:"]
    lines += [f"  {r['month']}: {r['n']} / {r['imp'] or 0} / {r['mb'] or 0}" for r in b] or ["  yo'q"]
    return "\n".join(lines)
