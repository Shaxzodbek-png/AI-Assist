# Yakshanba kuzatuvlari: Shahzodbekning o'tgan haftadagi O'Z gaplaridan odatlar va tez-tez ishlatadigan
# so'zlar. Avval kod sanaydi, keyin model 3-5 ta dalilli kuzatuv yozadi. Egasi tasdiqlasa - facts ga,
# aks holda yozilmaydi (7 kun javobsiz qolsa o'chadi).
import collections
import json
import re
import time

from config import MODEL_MAIN, MODEL_FAST
from core.prompts import OBSERVE_PROMPT
from memory import db as mdb
from userbot import store

MIN_MESSAGES = 15
OBS_TTL = 7 * 24 * 3600
EMOJI_RE = re.compile("[\U0001F300-\U0001FAFF\U00002600-\U000027BF]")
STOPWORDS = {"va", "bu", "men", "sen", "siz", "ham", "bilan", "uchun", "emas", "edi", "deb", "lekin",
             "ammo", "yoki", "endi", "shu", "bir", "nima", "nma", "qanday", "bor", "yo'q", "yoq", "u",
             "o'sha", "osha", "keyin", "keyn", "hozir", "hoz", "kerak", "kere", "mi", "ku", "da", "ga"}


def collect(days=7):
    """Faqat egasining o'z gaplari: botda yozgan/tahrirlagan javoblari va bot suhbatidagi xabarlari."""
    since = time.time() - days * 86400
    texts = [r["reply"] for r in store._run(
        "SELECT reply FROM examples WHERE created_at > ? AND source IN ('tahrirlandi', 'o''zim')",
        (since,), "all")]
    c = mdb._conn()
    try:
        texts += [r[0] for r in c.execute(
            "SELECT content FROM messages WHERE role = 'user' AND ts >= datetime('now', ?)",
            (f"-{days} days",)) if r[0] and not r[0].startswith("/")]
    finally:
        c.close()
    return texts


def _tokens(t):
    t = re.sub(r"[‘’ʻʼ`´']", "", t.lower())
    return re.findall(r"[a-zа-яё0-9]+", t)


def compute_stats(texts):
    words, bigrams, shorts = collections.Counter(), collections.Counter(), collections.Counter()
    for t in texts:
        toks = _tokens(t)
        words.update(w for w in toks if len(w) > 1 and w not in STOPWORDS)
        bigrams.update(f"{a} {b}" for a, b in zip(toks, toks[1:]))
        if 0 < len(toks) <= 2:
            shorts[" ".join(toks)] += 1
    n = len(texts) or 1
    return {
        "xabarlar_soni": len(texts),
        "ortacha_sozlar": round(sum(len(_tokens(t)) for t in texts) / n, 1),
        "eng_kop_sozlar": words.most_common(10),
        "eng_kop_iboralar": [b for b in bigrams.most_common(8) if b[1] > 1],
        "qisqa_javoblar": [s for s in shorts.most_common(6) if s[1] > 1],
        "emoji_ulushi": round(sum(bool(EMOJI_RE.search(t)) for t in texts) / n, 2),
        "nuqta_bilan_tugaydi": round(sum(t.rstrip().endswith(".") for t in texts) / n, 2),
        "katta_harf_bilan_boshlanadi": round(sum(t[:1].isupper() for t in texts if t) / n, 2),
        "savol_ulushi": round(sum("?" in t for t in texts) / n, 2),
    }


def generate():
    """(kuzatuvlar [(matn, dalil)], sabab). Ma'lumot kam yoki model ishlamasa - bo'sh ro'yxat."""
    from core.llm import chat
    texts = collect()
    if len(texts) < MIN_MESSAGES:
        return [], f"ma'lumot kam ({len(texts)} ta xabar, kamida {MIN_MESSAGES} kerak)"
    stats = compute_stats(texts)
    sample = "\n".join(f"- {t[:150]}" for t in texts[-30:])
    user = f"Hisob-kitob (kod):\n{json.dumps(stats, ensure_ascii=False)}\n\nNamuna xabarlar:\n{sample}"
    for model in (MODEL_MAIN, MODEL_FAST):
        try:
            raw = "".join(chat([{"role": "system", "content": OBSERVE_PROMPT},
                                {"role": "user", "content": user}], model=model, fmt="json"))
            m = re.search(r"\{.*\}", raw, re.S)
            items = json.loads(m.group(0) if m else raw).get("kuzatuvlar") or []
            obs = [(str(i.get("matn") or "").strip(), str(i.get("dalil") or "").strip())
                   for i in items if isinstance(i, dict)]
            obs = [o for o in obs if o[0]][:5]
            return obs, f"{len(texts)} ta xabardan"
        except Exception as e:
            err = str(e)
    return [], f"model ishlamadi: {err}"


def save_pending(obs):
    return [store._run("INSERT INTO observations (text, evidence, created_at) VALUES (?, ?, ?)",
                       (t, e, time.time())) for t, e in obs]


def get(oid):
    row = store._run("SELECT * FROM observations WHERE id = ?", (oid,), "one")
    return dict(row) if row else None


def accept(oid):
    """Tasdiq: facts ga yoziladi. (ok, xabar)"""
    o = get(oid)
    if not o:
        return False, "Topilmadi (muddati o'tgan)."
    store._run("DELETE FROM observations WHERE id = ?", (oid,))
    if mdb.add_fact(o["text"]):
        return True, "Faktlarga qo'shildi."
    return False, "Qo'shilmadi (takror yoki maxfiy ma'lumot)."


def reject(oid):
    store._run("DELETE FROM observations WHERE id = ?", (oid,))


def expire():
    store._run("DELETE FROM observations WHERE created_at < ?", (time.time() - OBS_TTL,))
