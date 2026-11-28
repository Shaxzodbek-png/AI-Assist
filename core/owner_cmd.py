# Bot chatida egasining "odamga yubor" buyrug'ini aniqlash (kod, model emas).
#   "unga habar yubor bugun soat 20 00 da korishamiz" -> "bugun soat 20 00 da korishamiz"
#   "ertaga boraman deb ayt"                          -> "ertaga boraman"
#   "onasiga yoz: salom"                              -> "salom"
#   "menga ayt dollar kursi qancha", "kod yoz"        -> None (buyruq emas)
# Yuboriladigan matn AYNAN qoladi (uslub qatlami, tanqidchi, qidiruv tegmaydi).
import re

APOS_RE = re.compile(r"[‘’ʻʼ`´]")
_IMP = r"(ing|inglar|gin|ib\s+qo'y\w*|ib\s+qoy\w*)?"
SEND_VERB = rf"(yubor{_IMP}|jo'nat{_IMP}|jonat{_IMP})"
SAY_VERB = rf"(yoz{_IMP}|ayt{_IMP}|javob\s+ber{_IMP}|xabar\s+ber{_IMP}|habar\s+ber{_IMP})"
VERB_RE = re.compile(rf"(?<!\w)((xabar|habar)\s+)?(?P<v>{SEND_VERB}|{SAY_VERB})(?!\w)", re.I)
DEB_RE = re.compile(rf"^(?P<msg>.+?)\s+deb\s+({SEND_VERB}|{SAY_VERB})(?!\w)", re.I | re.S)
QUOTE_RE = re.compile(r"[\"«“](?P<msg>[^\"»”]+)[\"»”]")
ADDR_WORDS = {"unga", "shunga", "bunga", "ularga", "o'shanga", "oshanga", "uga"}
NOT_ADDR = {"menga", "bizga", "senga", "sizga", "nimaga", "qayerga", "kimga", "ertaga", "indinga",
            "kechga", "tushga", "soatga", "hozirga", "keyinga", "oyga", "yilga", "nega"}
SELF_WORDS = {"menga", "bizga"}
QUESTION_WORDS_RE = re.compile(
    r"(\?|\bnima\b|\bnma\b|\bqanday\b|\bqanaqa\b|\bqachon\b|\bkim\b|\bkimga\b|\bqayer\w*|\bnega\b|"
    r"\bnimaga\b|\bqancha\b|\bnecha\b|\bqaysi\b|\b\w+(mi|mikan|misan|misiz)\b)", re.I)


def _norm(t):
    return APOS_RE.sub("'", t or "").strip()


def _tok(t):
    return t.lower().strip(":,.!;\"'«»“”")


def is_addressee(tok):
    w = _tok(tok)
    return w in ADDR_WORDS or (w.endswith("ga") and len(w) >= 5 and w not in NOT_ADDR)


def _clean(msg):
    """Boshidagi "unga", "xabar", ":" va qo'shtirnoqlar olib tashlanadi."""
    toks = msg.strip().split()
    while toks and (is_addressee(toks[0]) or _tok(toks[0]) in ("xabar", "habar", "-", ":", "—", "")):
        toks.pop(0)
    out = " ".join(toks).strip()
    out = re.sub(r"^[:\-–—,]\s*", "", out)
    return out.strip(" \"'«»“”")


def is_question(text):
    return bool(QUESTION_WORDS_RE.search(_norm(text)))


def parse_send(text):
    """Aniq buyruq bo'lsa yuboriladigan matn, aks holda None."""
    t = _norm(text)
    if not t or t.startswith("/"):
        return None
    m = DEB_RE.match(t)
    if m:  # "... deb ayt"
        return _clean(m.group("msg")) or None
    v = VERB_RE.search(t)
    if not v:
        return None
    before, after = t[:v.start()].split(), t[v.end():].split()
    near = [before[-1] if before else "", after[0] if after else "", before[0] if before else ""]
    addressed = any(is_addressee(x) for x in near if x)
    send_like = bool(re.fullmatch(SEND_VERB, v.group("v"), re.I))
    if not addressed and any(_tok(x) in SELF_WORDS for x in before):
        return None  # "menga fayl yubor"
    if not (send_like or addressed):
        return None  # "kod yoz", "ayt-chi"
    q = QUOTE_RE.search(t)
    if q:
        return _clean(q.group("msg")) or None
    return _clean(t[v.end():]) or _clean(t[:v.start()]) or None
