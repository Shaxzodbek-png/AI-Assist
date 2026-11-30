# Userbot javoblari uchun kod qoidalari (model emas). Telegram'siz test qilinadi (tests/test_fixes.py).
#  - oddiy gap ("Aloo", "salom", "nma qlyabsz", "qayerdasiz?") - kutish javobi YO'Q, tabiiy javob;
#  - qaror kerakmi (pul, uchrashuv/vaqt, ha/yo'q, va'da) - faqat kod aniqlaydi;
#  - Shahzodbekning joyi/holati/bandligi haqida da'vo va va'da ("uydaman", "bandman", "keyn yozaman") -
#    javobdan olib tashlanadi, o'rniga neytral savol;
#  - bir xil gap ketma-ket takrorlanmaydi.
import difflib
import random
import re

APOS_RE = re.compile(r"[‘’ʻʼ`´']")


def norm_keep(text):
    """Kichik harf, apostrofsiz, takror unlilar bitta. Belgilar ($, :) qoladi."""
    t = APOS_RE.sub("", (text or "").lower())
    t = re.sub(r"([aeiouy])\1+", r"\1", t)
    return re.sub(r"\s+", " ", t).strip()


def norm(text):
    """norm_keep + tinish belgisiz ("Alooo!" -> "alo")."""
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s]", " ", norm_keep(text))).strip()


# ---------- oddiy gap ----------

GREET_TOKEN_RE = re.compile(
    r"^(al+o|salom\w*|as+alom\w*|\w*alaykum\w*|\w*aleykum\w*|slm|xayrli|hayrli|tong|kun|kech|kechqurun|"
    r"qalay\w*|qale|yaxshimi\w*|yaxshimsz|yaxshimsan|yaxshi|zor|tinch\w*|nima|nma|nim|gap|gaplar|ishlar|ishla|"
    r"qandaysiz|qandaysan|qandey\w*|charchamang\w*|rahmat|raxmat|ok|okey|xop|ha|mayli|aka|uka|opa|singlim|"
    r"brat|bro|dost|jon|akajon|ukajon|hormang|xormang|eshitaman|qanaqa|qanday|bormi|yangilik\w*)$")
DOING_RE = re.compile(r"\b(nima|nma|nim|ne)\s*(qil|qiv|qlya|qlyab|qilayot|qilyap|qivos|qilvos|bilan band|ish)\w*")
WHERE_RE = re.compile(r"\b(qayer|qayd|qaer|qatt|qatta)\w*(san|siz|sz|siz)\b|\b(uy|ish|yol|kocha)damis\w*")
MAX_SMALLTALK_WORDS = 7


def smalltalk_kind(text):
    """'where' | 'doing' | 'greet' | None. Qaror so'zlari bo'lsa - None."""
    t = norm(text)
    if not t or decision_kind(text):
        return None
    words = t.split()
    if len(words) > MAX_SMALLTALK_WORDS:
        return None
    if WHERE_RE.search(t):
        return "where"
    if DOING_RE.search(t):
        return "doing"
    unknown = [w for w in words if not GREET_TOKEN_RE.match(w)]
    if len(unknown) <= (1 if len(words) >= 2 else 0):  # bitta noma'lum so'z (ism) mumkin
        return "greet"
    return None


# ---------- qaror kerak bo'lgan masala ----------

MONEY_RE = re.compile(
    r"(\bpul|qarz|dollar|\$|\bsom\b|\bsum\b|rubl|\busd\b|\d+\s?(ming|mln|million|k)\b|berib tur|"
    r"otkazib ber|tashlab ber|tolov|oylik|maosh|nasiya)")
MEETING_RE = re.compile(
    r"(uchrash|korishamiz|korishsak|korishaylik|korishamizmi|soat nech|soat \d|\d{1,2}[:. ]\d{2}\b|"
    r"qachon (kel|korish|uchrash|bosh|bor)|bosh bolsang|bosh bolsangiz|bosh vaqt|kelib ket|"
    r"ertaga (kel|bor|korish)|kelasanmi|kelasizmi|borasanmi|borasizmi)")
YESNO_RE = re.compile(
    r"(rozimisiz|rozimisan|rozi bol|qila olas\w*|bera olas\w*|kela olas\w*|berasanmi|berasizmi|"
    r"yordam ber\w*mi|mumkinmi|boladimi|bolarkanmi|kelishdikmi|kelishamizmi|maylimi)")
PROMISE_ASK_RE = re.compile(r"(vada ber|vada qil|kafolat|aniq qilasanmi|aniq qilasizmi|sozing\w* ber)")


def decision_kind(text):
    """'pul' | 'uchrashuv' | 'ha-yoq' | 'vada' | None."""
    t = norm_keep(text)
    if MONEY_RE.search(t):
        return "pul"
    if MEETING_RE.search(t):
        return "uchrashuv"
    if PROMISE_ASK_RE.search(t):
        return "vada"
    if YESNO_RE.search(t):
        return "ha-yoq"
    return None


TOPIC_BY_KIND = {"pul": "pul so'rash", "uchrashuv": "uchrashuv/vaqt", "ha-yoq": "ha/yo'q javob", "vada": "va'da"}
CLARIFY_KINDS = ("pul", "uchrashuv")
MAX_CLARIFY = 2
MAX_HOLDS = 2

CLARIFY = {
    "pul": {"sen": ["tinchlikmi, nimaga kerak edi?", "nima uchun kerak edi?", "qancha kerak edi?"],
            "siz": ["tinchlikmi, nimaga kerak edi?", "nima uchun kerak edi?", "qancha kerak edi?"]},
    "uchrashuv": {"sen": ["qanday masalada edi?", "nima haqida gaplashmoqchi eding?"],
                  "siz": ["qanday masalada edi?", "nima haqida gaplashmoqchi edingiz?"]},
}


# ---------- da'vo va va'da filtri ----------

CLAIM_RE = re.compile(
    r"\b(yoqman|uydaman|ishdaman|ishxonadaman|yoldaman|tashqaridaman|kochadaman|safardaman|darsdaman|"
    r"bandman|band edim|bandroqman|bandmiz|ishlarim bor|ishlar bor|ishim bor|ishim kop|ish kop|"
    r"uxlayapman|uxlab qolibman|dam olyapman|ovqatlanyapman|charchadim|kasalman|"
    r"\w{2,}daman|\w{3,}(yapman|yotibman|yotganman|moqdaman|vomman|voman))\b")
CLAIM_OK = {"tushunyapman", "eshityapman", "kutyapman", "yozyapman", "sorayapman", "soryapman",
            "oylayapman", "korib turibman"}
PROMISE_RE = re.compile(
    r"\b(\w*yozaman|\w*aytaman|kelaman|boraman|beraman|qilaman|telefon qilaman|qongiroq qilaman|"
    r"aloqaga chiqaman|yozvoraman|aytvoraman|keyi?n gaplashamiz|uchrashamiz|hal qilamiz)\b")


def claims(reply, promises=True):
    """Javobdagi Shahzodbek holati haqidagi da'volar (va va'dalar) ro'yxati."""
    t = norm(reply)
    found = [m.group(0) for m in CLAIM_RE.finditer(t) if m.group(0) not in CLAIM_OK]
    if promises:
        found += [m.group(0) for m in PROMISE_RE.finditer(t)]
    return found


NEUTRAL = {
    "where": {"sen": ["o'zing qayerdasan?", "tinchlikmi, nma gap edi?"],
              "siz": ["o'zingiz qayerdasiz?", "tinchlikmi, nima gap edi?"]},
    "doing": {"sen": ["o'zing nima qilyapsan?", "o'zingda nma gap?"],
              "siz": ["o'zingiz nima qilyapsiz?", "o'zingizda nima gap?"]},
    "greet": {"sen": ["salom, nma gap?", "salom, tinchlikmi?", "o'zingda nma gap?"],
              "siz": ["assalomu alaykum, tinchlikmi?", "salom, nima gap edi?", "o'zingizda nima gap?"]},
    None: {"sen": ["nma gap edi?", "tinchlikmi, nma gap?", "nima kerak edi?"],
           "siz": ["nima kerak edi?", "tinchlikmi, nima gap edi?", "qanday masalada edi?"]},
}


# ---------- takrorlanish ----------

def similar(a, b):
    na, nb = norm(a), norm(b)
    if not na or not nb:
        return False
    if na == nb or difflib.SequenceMatcher(None, na, nb).ratio() >= 0.8:
        return True
    wa, wb = set(na.split()), set(nb.split())
    return len(wa) >= 3 and len(wa & wb) / len(wa | wb) >= 0.7


def recent_replies(history, n=4):
    return [h["content"] for h in history if h.get("role") == "assistant"][-n:]


def pick_fresh(options, recent, rnd=random):
    """Oxirgi javoblarga o'xshamagan variant (tasodifiy tartibda). Hammasi takror bo'lsa - None."""
    opts = list(options)
    rnd.shuffle(opts)
    return next((o for o in opts if not any(similar(o, r) for r in recent)), None)


def neutral(kind, pronoun, recent, rnd=random):
    return pick_fresh(NEUTRAL.get(kind, NEUTRAL[None])[pronoun], recent, rnd)


def clarify_question(kind, pronoun, model_reply, recent, has_amount=False, rnd=random):
    """Pul/uchrashuv maqsadini aniqlash savoli. Model savoli toza bo'lsa - o'shani, aks holda koddagi."""
    r = (model_reply or "").strip()
    if r.endswith("?") and not claims(r) and not any(similar(r, x) for x in recent) and len(r) <= 120:
        return r
    opts = [o for o in CLARIFY[kind][pronoun] if not (has_amount and o.startswith("qancha"))]
    return pick_fresh(opts, recent, rnd)


def sanitize(reply, kind, pronoun, recent, rnd=random, allow_promise=False):
    """(javob yoki None, sabab). Da'vo/va'da bo'lsa - neytral savol; takror bo'lsa - boshqa variant.
    allow_promise - egasining ko'rsatmasi bo'yicha javob ("pul so'rasa ha de"): faqat holat da'volari tekshiriladi."""
    reply = (reply or "").strip()
    if not reply:
        return neutral(kind, pronoun, recent, rnd), "bo'sh javob"
    found = claims(reply, promises=not allow_promise)
    if found:
        return neutral(kind, pronoun, recent, rnd), "da'vo/va'da olib tashlandi: " + ", ".join(found[:3])
    if any(similar(reply, r) for r in recent):
        return neutral(kind, pronoun, recent, rnd), "takror"
    return reply, ""


def pick_hold(options, last_hold, holds_used, recent, rnd=random):
    """Kutish javobi: suhbatda ko'pi bilan MAX_HOLDS ta, oxirgisi va oxirgi javoblarga o'xshamagan.
    Limit tugasa None (odamga yozilmaydi, egasiga xabar)."""
    if holds_used >= MAX_HOLDS:
        return None
    opts = [h for h in options if h != last_hold and not similar(h, last_hold or "")]
    return pick_fresh(opts, recent, rnd) or (opts[0] if opts else None)


# ---------- o'ta shaxsiy / nozik mavzular: odamga yozilmaydi, egasiga darhol ----------
SENSITIVE_RE = re.compile(
    r"\b(kasal\w*|doktor\w*|vrach\w*|shifokor\w*|bolnitsa\w*|bemor\w*|dori\w*|kasalxona\w*|shifoxona\w*|operatsiya\w*|reanimatsiya|vafot\w*|janoza\w*|"
    r"taziya\w*|avariya\w*|baxtsiz hodisa|ajrash\w*|ajrim|taloq|xiyonat\w*|sevaman|sevgi\w*|"
    r"homilador\w*|sud(ga|da|dan|ning|ya)?|prokuratura\w*|militsiya\w*|politsiya\w*|qamal\w*|jinoyat\w*|"
    r"tahdid\w*|shantaj\w*|qorqit\w*|ozimni oldir\w*|sir aytaman|hech kimga aytma\w*)\b")


def sensitive_word(text):
    """Nozik mavzu so'zi (sog'liq, vafot, ajralish, sud, tahdid ...) yoki None."""
    m = SENSITIVE_RE.search(norm(text))
    return m.group(0) if m else None


def feedback(why):
    """sanitize sababi -> modelga qayta yozish uchun izoh."""
    if why.startswith("da'vo"):
        return ("Shahzodbekning joyi, holati, bandligi haqida da'vo yoki va'da yozding (" + why.split(":", 1)[-1].strip()
                + "). Bularni bilmaysan: yumshoq burib, savol bilan javob ber")
    if why == "takror":
        return "oldingi gapingni takrorlading, boshqacha va suhbatni davom ettiradigan gap yoz"
    return why
