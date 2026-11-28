# Va'dalar va vazifalar daftari.
# Shahzodbekning o'z xabarlaridan (userbot'da qo'lda yozgan, Radiuz uning nomidan yuborgan, botga yozgan)
# model va'da/vazifa/vaqtni topadi, SANA KODDA hisoblanadi (core/dates.py), egasi tasdiqlasa saqlanadi.
# Eslatma: sanadan 1 kun oldin va o'sha kuni (bot jarayonidagi fon vazifa, soatiga bir marta).
import datetime
import json
import re
import time

from config import MODEL_MAIN, MODEL_FAST
from core import dates
from core.guest import normalize
from core.prompts import COMMIT_PROMPT
from userbot import store

CANDIDATE_TTL = 3 * 24 * 3600      # tasdiqlanmagan taklif 3 kundan keyin o'chadi
DEDUP_WINDOW = 3 * 24 * 3600       # shu vaqt ichida o'xshash va'da qayta so'ralmaydi
REMIND_HOUR = 9                    # eslatmalar soat 09:00 dan
STATUSES = ("kutilmoqda", "bajarildi", "o'chirildi")

_MONTHS = "|".join(dates.MONTHS)
_DAYS = "|".join(dates.WEEKDAYS)
# Kod filtri: faqat shu belgilar bo'lsa model chaqiriladi ("ok", "salom" modelga bormaydi)
HINT_RE = re.compile(
    r"(\w{2,}(aman|ayman|amiz|aymiz)\b|kerak|va'da|unutma|eslat|bugun|ertaga|\berta\b|\berte\b|indin|"
    rf"{_DAYS}|hafta|oy oxir|oy bosh|soat\s*\d|\d{{1,2}}:\d{{2}}|kundan|ertalab|kechqurun|tushda|"
    rf"{_MONTHS}|\d{{1,2}}[./]\d{{1,2}})", re.I)


def has_hint(text):
    return bool(HINT_RE.search(normalize(text or "").lower()))


def _words(t):
    return {w for w in re.findall(r"\w+", normalize(t or "").lower()) if len(w) > 2}


def _similar(a, b):
    wa, wb = _words(a), _words(b)
    return bool(wa and wb) and len(wa & wb) / len(wa | wb) >= 0.6


# ---------- aniqlash ----------

def detect(text, now=None):
    """Xabardan va'da topadi: {"text", "due", "due_time", "accuracy", "phrase"} yoki None."""
    text = (text or "").strip()
    if not text or text.startswith("/") or not has_hint(text):
        return None
    from core.llm import chat
    now = now or datetime.datetime.now()
    system = COMMIT_PROMPT + f"\n\nBugungi sana: {dates.today_line(now)}."
    d = None
    for model in (MODEL_MAIN, MODEL_FAST):
        try:
            raw = "".join(chat([{"role": "system", "content": system},
                                {"role": "user", "content": text[:2000]}], model=model, fmt="json"))
            m = re.search(r"\{.*\}", raw, re.S)
            d = json.loads(m.group(0) if m else raw)
            break
        except Exception:
            continue
    if not d or not d.get("bor") or not str(d.get("matn") or "").strip():
        return None
    phrase = str(d.get("vaqt_ifodasi") or "").strip()
    r = (dates.parse(phrase, now) if phrase else None) or dates.parse(text, now)
    cand = {"text": str(d["matn"]).strip(), "due": None, "due_time": None,
            "accuracy": "taxminiy", "phrase": phrase}
    if r:
        cand.update(due=r["date"].isoformat(), due_time=r["time"],
                    accuracy="aniq" if r["exact"] else "taxminiy", phrase=phrase or r["phrase"])
    else:  # kod tushunmadi: modelning sanasi faqat taxminiy sifatida
        try:
            guess = datetime.date.fromisoformat(str(d.get("sana") or ""))
            if guess >= now.date():
                cand.update(due=guess.isoformat(), phrase=(phrase or "") + " (model taxmini)")
        except ValueError:
            pass
    return cand


def _same_slot(r, cand):
    """Bir xil sana va aniq vaqt (masalan 2026-11-26 20:00) - bitta uchrashuv/va'da."""
    return bool(cand.get("due") and cand.get("due_time")) and \
        r["due"] == cand["due"] and r["due_time"] == cand["due_time"]


def find_duplicate(cand, contact_id):
    """O'xshash taklif yoki va'da: (jadval, qator) yoki None.
    Bir xil kontakt (yoki biri kontaktsiz) + (bir xil sana/vaqt yoki matn o'xshash)."""
    since = time.time() - DEDUP_WINDOW
    rows = store._run(
        "SELECT 'commitment_candidates' AS tbl, id, contact_id, contact_name, text, due, due_time "
        "FROM commitment_candidates WHERE created_at > ? "
        "UNION ALL SELECT 'commitments' AS tbl, id, contact_id, contact_name, text, due, due_time "
        "FROM commitments WHERE status = 'kutilmoqda' AND (created_at > ? OR due >= date('now', 'localtime'))",
        (since, since), "all")
    for r in rows:
        same_person = r["contact_id"] == contact_id or r["contact_id"] is None or contact_id is None
        if same_person and (_same_slot(r, cand) or _similar(r["text"], cand["text"])):
            return r
    return None


def propose(cand, contact_id, contact_name, source_ref, source_text, send):
    """Taklifni saqlaydi va egasidan tasdiq so'raydi. send(text, buttons). Takror bo'lsa None.
    Takror kontaktsiz bo'lsa, unga kontakt qo'shiladi (ikki yozuv o'rniga bitta)."""
    dup = find_duplicate(cand, contact_id)
    if dup:
        if dup["contact_id"] is None and contact_id is not None:
            store._run(f"UPDATE {dup['tbl']} SET contact_id = ?, contact_name = ? WHERE id = ?",
                       (contact_id, contact_name, dup["id"]))
        return None
    cid = store._run(
        "INSERT INTO commitment_candidates (contact_id, contact_name, text, due, due_time, accuracy, "
        "phrase, source_ref, source_text, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (contact_id, contact_name, cand["text"], cand["due"], cand["due_time"], cand["accuracy"],
         cand["phrase"], source_ref, (source_text or "")[:500], time.time()))
    send(candidate_text(cid) + CONFIRM_QUESTION, confirm_buttons(cid))
    return cid


def _candidate(cid):
    row = store._run("SELECT * FROM commitment_candidates WHERE id = ?", (cid,), "one")
    return dict(row) if row else None


def candidate_text(cid):
    c = _candidate(cid)
    if not c:
        return "Taklif topilmadi (muddati o'tgan bo'lishi mumkin)."
    when = dates.fmt(c["due"], c["due_time"], c["accuracy"] == "aniq")
    phrase = f" (\"{c['phrase']}\")" if c.get("phrase") else ""
    return (f"📝 Eslab qoldim: {c['text']} - {when}{phrase}\n"
            f"Kim bilan: {c['contact_name'] or '-'}\n"
            f"Manba ({c['source_ref'] or '-'}): {(c['source_text'] or '')[:200]}")


# ---------- tasdiq ----------

def confirm(cid):
    """Taklif -> commitments. Yangi va'da id sini qaytaradi (topilmasa None)."""
    c = _candidate(cid)
    if not c:
        return None
    nid = store._run(
        "INSERT INTO commitments (contact_id, contact_name, text, due, due_time, accuracy, status, "
        "source_ref, source_text, created_at) VALUES (?, ?, ?, ?, ?, ?, 'kutilmoqda', ?, ?, ?)",
        (c["contact_id"], c["contact_name"], c["text"], c["due"], c["due_time"], c["accuracy"],
         c["source_ref"], c["source_text"], time.time()))
    store._run("DELETE FROM commitment_candidates WHERE id = ?", (cid,))
    return nid


def reject(cid):
    store._run("DELETE FROM commitment_candidates WHERE id = ?", (cid,))


CONFIRM_QUESTION = "\n\nTo'g'rimi?"


def confirm_buttons(cid):
    return [("✅ Ha", f"cm:yes:{cid}"), ("❌ Yo'q", f"cm:no:{cid}"), ("📅 Sanani o'zgartir", f"cm:date:{cid}")]


def set_candidate_date(cid, text, now=None):
    """'Sanani o'zgartir' javobi: kodda parse qilinadi, taklif yangilanadi, lekin SAQLANMAYDI -
    egasi yana "✅ Ha" tugmasini bosishi kerak. (ok, xabar)"""
    r = dates.parse(text, now)
    if not r:
        return False, "Sanani tushunmadim. Masalan: 5-dekabr, ertaga, dushanba soat 15, oy oxiri"
    if not _candidate(cid):
        return False, "Taklif topilmadi (muddati o'tgan bo'lishi mumkin)."
    store._run("UPDATE commitment_candidates SET due = ?, due_time = ?, accuracy = ?, phrase = ? WHERE id = ?",
               (r["date"].isoformat(), r["time"], "aniq" if r["exact"] else "taxminiy", text, cid))
    return True, candidate_text(cid) + CONFIRM_QUESTION


def merge_duplicates():
    """Bazadagi takror va'dalar: bir xil sana+vaqt, biri kontaktsiz -> kontaktsizi kontaktliga qo'shiladi.
    O'chirilgan (birlashtirilgan) yozuvlar soni."""
    rows = [dict(r) for r in store._run(
        "SELECT * FROM commitments WHERE status = 'kutilmoqda' AND due IS NOT NULL AND due_time IS NOT NULL "
        "ORDER BY id", fetch="all")]
    merged = 0
    for a in rows:
        if a["contact_id"] is not None:
            continue
        twin = next((b for b in rows if b["id"] != a["id"] and b["contact_id"] is not None
                     and b["due"] == a["due"] and b["due_time"] == a["due_time"]), None)
        if twin:
            store._run("UPDATE commitments SET status = 'o''chirildi' WHERE id = ?", (a["id"],))
            merged += 1
    return merged


def expire_candidates():
    store._run("DELETE FROM commitment_candidates WHERE created_at < ?", (time.time() - CANDIDATE_TTL,))


# ---------- daftar ----------

def get(n):
    row = store._run("SELECT * FROM commitments WHERE id = ?", (n,), "one")
    return dict(row) if row else None


def line(c):
    when = dates.fmt(c["due"], c["due_time"], c["accuracy"] == "aniq")
    who = f" ({c['contact_name']})" if c.get("contact_name") else ""
    return f"{c['id']}. {c['text']}{who} - {when}"


def pending_text():
    rows = store._run("SELECT * FROM commitments WHERE status = 'kutilmoqda' "
                      "ORDER BY due IS NULL, due, due_time", fetch="all")
    if not rows:
        return "Kutilayotgan reja yo'q."
    return "📋 Rejalar:\n" + "\n".join(line(dict(r)) for r in rows) + \
        "\n\n/bajarildi n, /kechiktir n <sana>, /ochir n"


def set_status(n, status):
    if status not in STATUSES:
        raise ValueError(status)
    c = get(n)
    if not c:
        return None
    store._run("UPDATE commitments SET status = ? WHERE id = ?", (status, n))
    return c


def postpone(n, text, now=None):
    r = dates.parse(text, now)
    if not r:
        return False, "Sanani tushunmadim. Masalan: /kechiktir 3 5-dekabr"
    if not get(n):
        return False, f"#{n} topilmadi."
    store._run("UPDATE commitments SET due = ?, due_time = ?, accuracy = ?, status = 'kutilmoqda', "
               "reminded_before = 0, reminded_day = 0 WHERE id = ?",
               (r["date"].isoformat(), r["time"], "aniq" if r["exact"] else "taxminiy", n))
    return True, f"#{n} ko'chirildi: " + dates.fmt(r["date"], r["time"], r["exact"])


# ---------- eslatmalar ----------

def due_reminders(now=None):
    """Yuboriladigan eslatmalar matnlari (bayroqlar belgilanadi). 1 kun oldin va o'sha kuni."""
    now = now or datetime.datetime.now()
    today = now.date()
    out = []
    rows = store._run("SELECT * FROM commitments WHERE status = 'kutilmoqda' AND due IS NOT NULL "
                      "AND reminded_day = 0", fetch="all")
    for r in map(dict, rows):
        due = datetime.date.fromisoformat(r["due"])
        src = f"\nManba: {(r['source_text'] or '')[:150]}" if r.get("source_text") else ""
        who = f" ({r['contact_name']} bilan)" if r.get("contact_name") else ""
        cmd = f"\n/bajarildi {r['id']} | /kechiktir {r['id']} <sana>"
        if due < today:
            out.append(f"⌛ Muddati o'tdi ({dates.fmt(due, r['due_time'])}): {r['text']}{who}{src}{cmd}")
            store._run("UPDATE commitments SET reminded_before = 1, reminded_day = 1 WHERE id = ?", (r["id"],))
        elif due == today:
            if r["due_time"]:
                at = datetime.datetime.combine(due, datetime.time.fromisoformat(r["due_time"])) \
                    - datetime.timedelta(hours=2)
            else:
                at = datetime.datetime.combine(due, datetime.time(REMIND_HOUR))
            if now >= at:
                t = f" soat {r['due_time']}" if r["due_time"] else ""
                out.append(f"⏰ Bugun{t}: {r['text']}{who}{src}{cmd}")
                store._run("UPDATE commitments SET reminded_before = 1, reminded_day = 1 WHERE id = ?", (r["id"],))
        elif due == today + datetime.timedelta(days=1) and not r["reminded_before"] and now.hour >= REMIND_HOUR:
            t = f" soat {r['due_time']}" if r["due_time"] else ""
            out.append(f"🔔 Ertaga{t}: {r['text']}{who}{src}{cmd}")
            store._run("UPDATE commitments SET reminded_before = 1 WHERE id = ?", (r["id"],))
    return out
