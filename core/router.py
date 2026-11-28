# Qidiruv kerakmi? Avval kod qoidalari, keyin katta model.
# decide(savol, context="owner"|"guest") -> {"search": bool, "query": str, "why": str}
#
# Maxfiylik qoidalari (sinov 1 dan keyin):
#  - "bugun", "hozir", "soat", yil kabi so'zlar o'zi qidiruvga sabab EMAS (shaxsiy reja ham shunday so'zlar bilan).
#  - Qidiruv faqat aniq ma'lumot savolida: FORCE_RE (narx, kurs, yangilik, versiya ...) yoki savol shaklidagi
#    gap (kim/qancha/qachon/nima ... yoki "?") va model "kerak" desa.
#  - Buyruq ("unga yoz", "yubor"), o'z rejasi ("korishamiz", "boraman") hech qachon qidirilmaydi.
#  - Qidiruv so'rovidan shaxsiy ma'lumot (ism, telefon, @username, email, uzun raqam) olib tashlanadi.
import json
import re

from config import MODEL_MAIN, MODEL_FAST
from core import dates
from core.prompts import ROUTER_PROMPT

# Aniq ma'lumot so'rovi: model nima desa ham qidiriladi (savol shaklida bo'lishi shart emas)
FORCE_RE = re.compile(
    r"(\bqidir|internetdan|internetda|googl|\bnarx|\bkurs\b|\bkursi\b|valyuta|ob-havo|ob havo|"
    r"eng so'nggi|eng songgi|eng yangi|yangi versiya|oxirgi versiya|versiyasi|latest|release|changelog|"
    r"yangilik|nima yangi|chiqdimi|chiqqanmi|qachon chiqadi|qachon chiqdi|nechpul|necha pul)", re.I)
# Savol belgilari: faqat shunda model so'raladi
INFO_RE = re.compile(
    r"(\?|\bkim\b|\bkimlar\b|\bqancha\b|\bnecha\b|\bqachon\b|\bqayerda\b|\bqaysi\b|\bnima\b|\bnimaga\b|"
    r"\bnega\b|\bqanday\b|\bqanaqa\b|\w+mi\b|\bwhat\b|\bwho\b|\bwhen\b|\bhow\b|\bwhich\b)", re.I)
# Qidiruv kerak bo'lmagan qisqa gaplar: modelga ham bermaymiz
SMALLTALK_RE = re.compile(
    r"^\s*(salom|assalomu|rahmat|raxmat|ok|okay|ha|yo'q|yoq|xo'p|xop|top|davay|yaxshi|zo'r|zor|"
    r"qalaysan|qalaysiz|yaxshimisan|yaxshimisiz|nima gap|nma gap|tinchmi|tinchmisiz)\b[\s!.?]*$", re.I)
# O'z rejasi/holati haqidagi gap (1-shaxs fe'li): "korishamiz", "boraman", "kelaman"
FIRST_PERSON_RE = re.compile(r"\b\w{2,}(aman|ayman|amiz|aymiz|yapman|yapmiz|ishamiz|ishaman)\b", re.I)

# Qidiruv so'rovidan olib tashlanadigan shaxsiy ma'lumot
PRIVATE_RES = [
    re.compile(r"\S+@\S+\.\w+"),                                  # email
    re.compile(r"@\w{3,}"),                                       # @username
    re.compile(r"\+?\d[\d\s\-()]{6,}\d"),                         # telefon / karta / uzun raqam
    re.compile(r"\b(?!19\d\d\b|20\d\d\b)\d{4,}\b"),               # 4+ xonali raqam (yil emas)
]


def _norm(t):
    return re.sub(r"[‘’ʻʼ`´]", "'", t or "")


def is_info_question(text):
    q = _norm(text)
    return bool(FORCE_RE.search(q) or INFO_RE.search(q))


def is_send_command(text):
    """Egasining buyrug'i (odamga yuborish) - hech qachon qidirilmaydi."""
    from core.owner_cmd import parse_send
    return parse_send(text) is not None


def scrub(query, names=()):
    """So'rovdan shaxsiy ma'lumotni olib tashlaydi. Ma'no qolmasa - bo'sh satr."""
    q = _norm(query)
    for rx in PRIVATE_RES:
        q = rx.sub(" ", q)
    for n in names:
        for part in str(n or "").split():
            if len(part) >= 3:
                q = re.sub(rf"\b{re.escape(part)}\w*", " ", q, flags=re.I)
    q = re.sub(r"\s{2,}", " ", q).strip(" ,.;:-")
    return q if len(re.findall(r"\w{2,}", q)) >= 1 and len(q) >= 3 else ""


def _known_names():
    """Kontaktlar ismlari (qidiruvga chiqmasin). Baza ishlamasa - bo'sh."""
    try:
        from userbot import store
        return [r["name"] for r in store._run("SELECT name FROM contacts WHERE name IS NOT NULL", fetch="all")]
    except Exception:
        return []


def _blocked(q):
    """Qidirib bo'lmaydigan gap: buyruq yoki savol bo'lmagan o'z rejasi."""
    if is_send_command(q):
        return "buyruq"
    if FIRST_PERSON_RE.search(q) and not FORCE_RE.search(q) and "?" not in q:
        return "shaxsiy gap"
    if not is_info_question(q):
        return "savol emas"
    return None


def _result(search, query, why):
    if search:
        query = scrub(query, _known_names())
        if not query:
            return {"search": False, "query": "", "why": "so'rovda faqat shaxsiy ma'lumot qoldi"}
    return {"search": search, "query": query if search else "", "why": why}


def decide(question, context="owner"):
    q = _norm(question).strip()
    if not q or SMALLTALK_RE.match(q):
        return {"search": False, "query": "", "why": "oddiy gap"}
    blocked = _blocked(q)
    if blocked:
        return {"search": False, "query": "", "why": blocked}
    forced = bool(FORCE_RE.search(q))
    from core.llm import chat
    system = ROUTER_PROMPT + f"\n\nBugungi sana: {dates.today_line()}."
    if context == "guest":
        system += ("\nBu savolni Shahzodbekka begona odam yozgan. Savol Shahzodbekning o'zi, uning hayoti, "
                   "rejalari yoki shaxsiy ishlari haqida bo'lsa - qidiruv=false. Faqat umumiy faktik savol "
                   "(texnologiya, narx, yangilik, ta'rif) uchun qidiruv=true.")
    for model in (MODEL_MAIN, MODEL_FAST):
        try:
            raw = "".join(chat([{"role": "system", "content": system},
                                {"role": "user", "content": q[:1500]}], model=model, fmt="json"))
            m = re.search(r"\{.*\}", raw, re.S)
            d = json.loads(m.group(0) if m else raw)
            if d.get("shaxsiy"):
                return {"search": False, "query": "", "why": "shaxsiy savol"}
            need = bool(d.get("qidiruv"))
            query = str(d.get("sorov") or "").strip() or q
            if forced and not need:
                return _result(True, query, "kalit so'z (model qidiruvsiz demoqchi edi)")
            return _result(need, query, str(d.get("sabab") or model))
        except Exception:
            continue
    return _result(forced, q, "model ishlamadi; kalit so'z bo'yicha")
