# Hujjat va rasm tahlili (hammasi mahalliy: Ollama + mahalliy kutubxonalar).
# Fayl -> matn (+ skaner sahifalar OCR, 20 tadan) -> bo'laklar (doc_chunks) -> map-reduce xulosa ->
# kodda fakt tekshiruvi (raqam/sana/ism/summa hujjatda bormi) -> model tanqidchisi -> 4 bo'limli javob.
# Savollar: TF-IDF bilan mos bo'laklar -> javob [sahifa/band] bilan.
import base64
import io
import json
import os
import re
import time
import uuid

from config import DATA_DIR, MODEL_MAIN, MODEL_FAST, MODEL_VISION
from core import llm, verifier
from core.prompts import (DOC_MAP_PROMPT, DOC_REDUCE_PROMPT, DOC_FINAL_PROMPT, DOC_FIX_PROMPT,
                          DOC_QA_PROMPT, OCR_PROMPT, IMAGE_PROMPT)
from modules.documents import extract as ex, chunker, tfidf, factcheck
from userbot import store

INBOX = os.path.join(DATA_DIR, "inbox")
MAX_BYTES = 20 * 1024 * 1024        # Telegram Bot API ham 20 MB dan kattasini bermaydi
OCR_BATCH = 20                      # bir martada OCR qilinadigan sahifalar
GROUP_CHARS = 2500                  # map bosqichida bitta so'rovga beriladigan matn (NUM_CTX=4096)
REDUCE_LIMIT = 6000
ACTIVE_TTL = 2 * 3600               # oxirgi hujjat shuncha vaqt "faol" (savollar unga)
PENDING_TTL = 24 * 3600             # OCR davomini kutayotgan fayl shuncha saqlanadi
QA_MIN_SCORE = 0.10                 # faol hujjatga savol deb hisoblash uchun eng past TF-IDF bali
DOC_WORDS_RE = re.compile(r"(hujjat|faylda|shartnoma|bandda|band\b|sahifa|slayd|jadvalda|varaq|xulosa)", re.I)


class DocError(Exception):
    """Foydalanuvchiga ko'rsatiladigan tushunarli xato."""


# ---------- inbox ----------

def inbox_path(filename):
    os.makedirs(INBOX, exist_ok=True)
    return os.path.join(INBOX, uuid.uuid4().hex + os.path.splitext(filename or "")[1].lower())


def remove_file(path):
    try:
        if path and os.path.exists(path):
            os.remove(path)
    except OSError:
        pass


def cleanup_inbox(max_age=PENDING_TTL):
    """Eskirgan fayllarni o'chiradi (OCR davomini kutayotganlar ham 24 soatdan keyin)."""
    if os.path.isdir(INBOX):
        for f in os.listdir(INBOX):
            p = os.path.join(INBOX, f)
            if time.time() - os.path.getmtime(p) > max_age:
                remove_file(p)
    for d in store._run("SELECT id, pending_path FROM documents WHERE pending_path IS NOT NULL", fetch="all"):
        if not os.path.exists(d["pending_path"]):
            store._run("UPDATE documents SET pending_path = NULL WHERE id = ?", (d["id"],))


# ---------- model ----------

def _llm(system, user, model=MODEL_MAIN, images=None):
    msg = {"role": "user", "content": user}
    if images:
        msg["images"] = images
    models = (model, model) if images else (model, MODEL_FAST)  # rasm faqat vision modelda
    err = None
    for m in models:
        try:
            out = "".join(llm.chat([{"role": "system", "content": system}, msg], model=m)).strip()
            if out:
                return out
        except Exception as e:
            err = e
    raise DocError(f"Model ishlamadi: {err}")


def _png_b64(pil_image):
    buf = io.BytesIO()
    pil_image.save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode()


# ---------- baza ----------

def get_doc(doc_id):
    row = store._run("SELECT * FROM documents WHERE id = ?", (doc_id,), "one")
    if not row:
        return None
    d = dict(row)
    d["scanned_pages"] = json.loads(d.get("scanned_pages") or "[]")
    return d


def doc_chunks(doc_id):
    return [dict(r) for r in store._run("SELECT idx, loc, text FROM doc_chunks WHERE doc_id = ? ORDER BY idx",
                                        (doc_id,), "all")]


def _add_chunks(doc_id, chunks, start=0):
    for i, c in enumerate(chunks):
        store._run("INSERT INTO doc_chunks (doc_id, idx, loc, text) VALUES (?, ?, ?, ?)",
                   (doc_id, start + i, c["loc"], c["text"]))


def list_docs(limit=15):
    return [dict(r) for r in store._run("SELECT id, name, kind, pages, created_at, keep FROM documents "
                                        "ORDER BY id DESC LIMIT ?", (limit,), "all")]


def delete_doc(doc_id):
    d = get_doc(doc_id)
    if not d:
        return False
    remove_file(d.get("pending_path"))
    store._run("DELETE FROM doc_chunks WHERE doc_id = ?", (doc_id,))
    store._run("DELETE FROM documents WHERE id = ?", (doc_id,))
    return True


def keep_doc(doc_id):
    if not get_doc(doc_id):
        return False
    store._run("UPDATE documents SET keep = 1 WHERE id = ?", (doc_id,))
    return True


def set_active(doc_id):
    store.kv_set("active_doc", json.dumps({"id": doc_id, "ts": time.time()}))


def active_doc():
    try:
        a = json.loads(store.kv_get("active_doc") or "null")
    except ValueError:
        return None
    if a and time.time() - a["ts"] < ACTIVE_TTL and get_doc(a["id"]):
        return a["id"]
    return None


def close_active():
    store.kv_set("active_doc", "null")


# ---------- OCR (skaner PDF) ----------

def ocr_pages(path, pages, progress=lambda s: None):
    """pypdfium2 bilan sahifani rasmga aylantirib gemma3 (vision) bilan o'qiydi."""
    import pypdfium2 as pdfium
    segments = []
    pdf = pdfium.PdfDocument(path)
    try:
        for k, p in enumerate(pages, 1):
            img = pdf[p - 1].render(scale=2).to_pil()
            text = _llm(OCR_PROMPT, f"Sahifa {p}", MODEL_VISION, images=[_png_b64(img)])
            text = re.sub(r"\s*\[matn yo['’]q\]\s*", "\n", text).strip()  # model matn bor sahifaga ham qo'shadi
            if text:
                segments.append({"text": text, "loc": f"sahifa {p} (OCR)"})
            progress(f"🔎 {k}/{len(pages)} sahifa o'qildi")
    finally:
        pdf.close()
    return segments


def _page_of(loc):
    m = re.match(r"sahifa (\d+)", loc)
    return int(m.group(1)) if m else 0


# ---------- xulosa ----------

def _groups(chunks, limit=GROUP_CHARS):
    groups, cur = [], ""
    for c in chunks:
        piece = f"[{c['loc']}]\n{c['text']}\n"
        if cur and len(cur) + len(piece) > limit:
            groups.append(cur)
            cur = ""
        cur += piece
    if cur:
        groups.append(cur)
    return groups


def _reduce(notes, progress):
    rnd = 0
    while len("\n\n".join(notes)) > REDUCE_LIMIT and len(notes) > 1:
        rnd += 1
        batches, cur = [], []
        for n in notes:
            if cur and len("\n\n".join(cur + [n])) > REDUCE_LIMIT:
                batches.append(cur)
                cur = []
            cur.append(n)
        batches.append(cur)
        if len(batches) == len(notes):  # birlashtirib bo'lmaydi - har biri juda uzun
            batches = [notes[i:i + 2] for i in range(0, len(notes), 2)]
        progress(f"📝 birlashtirish ({rnd}-bosqich): {len(batches)} qism")
        notes = [_llm(DOC_REDUCE_PROMPT, "\n\n".join(b)) for b in batches]
    return notes


NOTE_MARKS = ("🔁", "✏️", "⚠️", "ℹ️")


def split_notes(text):
    """Tanqidchi oxiriga qo'shgan izohlarni (🔁 ✏️ ⚠️ ℹ️ qatorlari) asosiy matndan ajratadi."""
    lines = text.split("\n")
    i = len(lines)
    while i > 0 and lines[i - 1].startswith(NOTE_MARKS):
        i -= 1
    if i < len(lines) and i > 0 and lines[i - 1] == "":
        return "\n".join(lines[:i - 1]), "\n\n" + "\n".join(lines[i:])
    return text, ""


def verify_text(text, doc_id, question, sources, regen, log=print):
    """Kodda fakt tekshiruvi -> tuzatish -> model tanqidchisi -> qolgan topilmaganlarni belgilash."""
    chunks = doc_chunks(doc_id)
    full = "\n".join(c["text"] for c in chunks)
    missing = factcheck.check(text, full)
    if missing:
        query = " ".join(o for _, o in missing)
        excerpts = "\n\n".join(f"[{chunks[i]['loc']}]\n{chunks[i]['text']}"
                               for _, i in tfidf.top([c["text"] for c in chunks], query, k=4))
        try:
            fixed = _llm("Sen aniq muharrirsan.", DOC_FIX_PROMPT.format(
                missing="\n".join(f"- {t}: {o}" for t, o in missing), excerpts=excerpts[:6000], summary=text))
            if fixed:
                text = fixed
        except DocError as e:
            log(f"[hujjat] fakt tuzatish ishlamadi: {e}")
    text, _ = verifier.review(question, text, sources[:3000], regen=regen, log=log)
    body, notes = split_notes(text)
    still = factcheck.check(body, full)  # qayta yozilgan bo'lsa ham - yakuniy matn tekshiriladi
    text = factcheck.mark(body, still) + notes
    if still:
        text += f"\n⚠️ {len(still)} ta raqam/sana/ism hujjat matnida topilmadi va belgilandi - asl hujjatdan tekshiring."
    return text, still


def summarize(doc_id, progress=lambda s: None, log=print):
    chunks = doc_chunks(doc_id)
    groups = _groups(chunks)
    notes = []
    for i, g in enumerate(groups, 1):
        progress(f"📝 xulosa {i}/{len(groups)}")
        notes.append(_llm(DOC_MAP_PROMPT, g))
    notes = _reduce(notes, progress)
    notes_text = "\n\n".join(notes)
    progress("📝 yakuniy xulosa va tekshiruv...")
    summary = _llm(DOC_FINAL_PROMPT, notes_text)
    summary, _ = verify_text(
        summary, doc_id, "Hujjat xulosasi: 1) qisqa mazmun 2) asosiy fikrlar va raqamlar 3) muhim/xavfli "
        "joylar 4) takliflar", notes_text, log=log,
        regen=lambda fb: _llm(DOC_FINAL_PROMPT, notes_text + "\n\nTANQIDCHI ESLATMASI:\n" + fb))
    store._run("UPDATE documents SET summary = ? WHERE id = ?", (summary, doc_id))
    return summary


# ---------- asosiy oqim ----------

def analyze_file(path, filename, progress=lambda s: None, log=print):
    """{"doc_id", "summary", "more": qolgan skaner sahifalar soni}. Xato - DocError."""
    if os.path.getsize(path) > MAX_BYTES:
        raise DocError(f"Fayl juda katta ({os.path.getsize(path) / 1048576:.1f} MB, chegara 20 MB).")
    kind = ex.kind_of(filename)
    if kind in (None, "image"):
        raise DocError("Bu turdagi faylni hujjat sifatida o'qiy olmayman (PDF, DOCX, PPTX, XLSX, CSV, TXT).")
    try:
        data = ex.extract(path, kind)
    except Exception as e:
        raise DocError(f"Faylni o'qib bo'lmadi (buzilgan yoki parolli bo'lishi mumkin): {e}") from e
    segments, scanned = data["segments"], data["scanned_pages"]
    now, rest = scanned[:OCR_BATCH], scanned[OCR_BATCH:]
    if now:
        progress(f"🔎 {len(scanned)} ta skaner sahifa topildi. gemma3 bilan o'qiyapman ({len(now)} tasi)...")
        segments = sorted(segments + ocr_pages(path, now, progress), key=lambda s: _page_of(s["loc"]))
    if not segments:
        raise DocError("Hujjatda o'qiladigan matn topilmadi.")
    chunks = chunker.chunk(segments)
    doc_id = store._run(
        "INSERT INTO documents (name, kind, pages, chars, created_at, scanned_pages, pages_read, pending_path) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (filename, kind, data["pages"], sum(len(c["text"]) for c in chunks), time.time(), json.dumps(rest),
         (data["pages"] or 0) - len(rest), path if rest else None))
    _add_chunks(doc_id, chunks)
    progress(f"📄 {len(chunks)} bo'lak. Xulosa qilyapman...")
    summary = summarize(doc_id, progress, log)
    set_active(doc_id)
    return {"doc_id": doc_id, "summary": summary, "more": len(rest)}


def continue_ocr(doc_id, progress=lambda s: None, log=print):
    d = get_doc(doc_id)
    if not d or not d.get("pending_path") or not os.path.exists(d["pending_path"]):
        raise DocError("Davom ettirib bo'lmaydi: fayl saqlanmagan (24 soatdan o'tgan bo'lishi mumkin).")
    now, rest = d["scanned_pages"][:OCR_BATCH], d["scanned_pages"][OCR_BATCH:]
    segments = ocr_pages(d["pending_path"], now, progress)
    _add_chunks(doc_id, chunker.chunk(segments), start=len(doc_chunks(doc_id)))
    store._run("UPDATE documents SET scanned_pages = ?, pages_read = pages_read + ?, pending_path = ? WHERE id = ?",
               (json.dumps(rest), len(now), d["pending_path"] if rest else None, doc_id))
    if not rest:
        remove_file(d["pending_path"])
    summary = summarize(doc_id, progress, log)
    set_active(doc_id)
    return {"doc_id": doc_id, "summary": summary, "more": len(rest)}


def stop_ocr(doc_id):
    d = get_doc(doc_id)
    if d:
        remove_file(d.get("pending_path"))
        store._run("UPDATE documents SET pending_path = NULL WHERE id = ?", (doc_id,))


# ---------- savol-javob ----------

_INDEX = {}  # doc_id -> (bo'laklar soni, indeks): har savolda qayta qurilmasin


def _index(doc_id, chunks):
    cached = _INDEX.get(doc_id)
    if not cached or cached[0] != len(chunks):
        _INDEX.clear()
        _INDEX[doc_id] = (len(chunks), tfidf.index([c["text"] for c in chunks]))
    return _INDEX[doc_id][1]


def _top(doc_id, chunks, question, k):
    if not chunks:
        return []
    s = _index(doc_id, chunks).scores(question)
    return sorted(((sc, i) for i, sc in enumerate(s)), reverse=True)[:k]


def relevance(doc_id, question):
    best = _top(doc_id, doc_chunks(doc_id), question, 1)
    return best[0][0] if best else 0.0


def is_doc_question(doc_id, question):
    return bool(DOC_WORDS_RE.search(question)) or relevance(doc_id, question) >= QA_MIN_SCORE


def answer(doc_id, question, log=print):
    chunks = doc_chunks(doc_id)
    hits = [(s, i) for s, i in _top(doc_id, chunks, question, 4) if s > 0]
    if not hits:
        return "Hujjatda topilmadi."
    ctx = "\n\n".join(f"[{chunks[i]['loc']}]\n{chunks[i]['text']}" for _, i in hits)
    user = f"BO'LAKLAR:\n{ctx}\n\nSAVOL: {question}"
    ans = _llm(DOC_QA_PROMPT, user)
    ans, _ = verify_text(ans, doc_id, question, ctx, log=log,
                         regen=lambda fb: _llm(DOC_QA_PROMPT, user + "\n\nTANQIDCHI ESLATMASI:\n" + fb))
    if re.match(r"\s*hujjatda topilmadi", ans, re.I):
        return ans  # topilmagan bo'lsa manba ko'rsatilmaydi
    locs = list(dict.fromkeys(chunks[i]["loc"] for _, i in hits))
    d = get_doc(doc_id)
    return ans + f"\n\n📎 {d['name']}: " + "; ".join(locs)


# ---------- rasm ----------

def image_b64(path):
    """Rasm -> PNG base64 (2048 px gacha kichraytirilgan). Grafik tekshiruvi ham shuni ishlatadi."""
    if os.path.getsize(path) > MAX_BYTES:
        raise DocError("Rasm juda katta (chegara 20 MB).")
    from PIL import Image
    with Image.open(path) as im:
        im = im.convert("RGB")
        im.thumbnail((2048, 2048))  # vision model uchun yetarli, xotirani tejaydi
        return _png_b64(im)


def analyze_image(path, caption="", b64=None):
    b64 = b64 or image_b64(path)
    q = caption.strip() or "Rasmni tahlil qil."
    out = _llm(IMAGE_PROMPT, q, MODEL_VISION, images=[b64])
    if "matn yo'q" not in out.lower().replace("’", "'"):
        out += "\n\nℹ️ Rasmdagi matnni model o'qidi - muhim joylarini asl rasm bilan solishtiring."
    return out
