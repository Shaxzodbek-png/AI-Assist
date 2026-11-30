# Shahzodbekning yozish uslubi: model javobini kodda qayta ishlash va few-shot namunalar.
# Namunalar va qisqartmalar DATA_DIR/style_examples.json da (gitga kirmaydi, o'zingiz to'ldirasiz).
import json
import random
import re

from config import STYLE_FILE

DEFAULT = {
    "sen": [], "siz": [],
    # Va'dasiz kutish gaplari ("keyn yozaman", "aytaman" - va'da, ishlatilmaydi)
    "kutish": ["bir ko'ray-chi", "hozir aniq ayta olmayman", "keyn aniqlashtraman"],
    "qisqartmalar": {}, "qisqartma_ehtimoli": 0.4,
}
# Kutish gapida bo'lmasligi kerak: va'da (yozaman, aytaman, javob beraman, qilaman) va holat (bandman ...)
PROMISE_HOLD_RE = re.compile(
    r"(yozaman|yozvoraman|aytaman|aytvoraman|javob beraman|xabar beraman|qilaman|beraman|telefon qilaman|"
    r"qongiroq|bandman|band edim|yoqman|uydaman|ishdaman|yoldaman|ishlarim bor|ishlar bor)")

APOS_RE = re.compile(r"['‘’ʻʼ`´]")
SENT_SPLIT_RE = re.compile(r"(?<=[.!?])\s+|\n+")
EMOJI_RE = re.compile("[\U0001F300-\U0001FAFF\U00002600-\U000027BF\U0001F000-\U0001F2FF]")
SPLIT_MIN_LEN = 50      # bundan qisqa javob bo'linmaydi
MAX_PARTS = 3


def load():
    """Fayl har safar o'qiladi: tahrirlasangiz qayta ishga tushirish shart emas."""
    try:
        with open(STYLE_FILE, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return dict(DEFAULT)
    return {**DEFAULT, **data}


# Uslub qatlami tegmaydigan qismlar: havola, @username, email, raqam/vaqt/summa (20:00, 20 00, 100$, 1.5 mln),
# katta harfli qisqartma (USD, BTC, SMS)
PROTECT_RE = re.compile(
    r"(https?://\S+|www\.\S+|\S+@\S+\.\w+|@\w+|[$€£]?\d[\d\s.,:/\-]*\d[$€£%]?|[$€£]?\d[$€£%]?|\b[A-Z]{2,}\d*\b)")


def _outside(text, fn):
    """fn ni faqat himoyalanmagan bo'laklarga qo'llaydi."""
    pieces = PROTECT_RE.split(text)
    # split guruhli: juft indeks - oddiy matn, toq - himoyalangan
    return "".join(fn(p) if i % 2 == 0 else p for i, p in enumerate(pieces))


def strip_apos(text):
    return _outside(text, lambda p: APOS_RE.sub("", p))


def abbreviate(text, abbr):
    def sub_all(p):
        for full, short in abbr.items():
            p = re.sub(rf"\b{re.escape(APOS_RE.sub('', full))}\b",
                       lambda m: short if m.group(0)[0].islower() else short.capitalize(),
                       p, flags=re.I)
        return p
    return _outside(text, sub_all)


def limit_emoji(text):
    """Bittadan ortiq emoji bo'lsa, faqat birinchisi qoladi."""
    seen = []
    def keep_first(m):
        seen.append(1)
        return m.group(0) if len(seen) == 1 else ""
    return re.sub(r"\s{2,}", " ", EMOJI_RE.sub(keep_first, text)).strip()


def finish(text):
    """Birinchi harf kichik, oxirida nuqta yo'q (? va ! qoladi).
    Qisqartma (USD), havola, @username, raqam bilan boshlansa - tegilmaydi."""
    text = text.strip().rstrip(".").rstrip()
    first = text.split(" ", 1)[0] if text else ""
    if not first or PROTECT_RE.fullmatch(first.rstrip(",.!?:;")) or (len(first) > 1 and first[1].isupper()):
        return text
    return text[:1].lower() + text[1:]


def split_parts(text):
    text = text.strip()
    if len(text) < SPLIT_MIN_LEN:
        return [text]
    parts = [p.strip() for p in SENT_SPLIT_RE.split(text) if p and p.strip()]
    if len(parts) > MAX_PARTS:
        parts = parts[:MAX_PARTS - 1] + [" ".join(parts[MAX_PARTS - 1:])]
    return parts or [text]


# Kirill -> lotin (o'zbekcha). Shahzodbek suhbatdosh kirillda yozsa ham lotinda yozadi.
_CYR = {"а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e", "ё": "yo", "ж": "j", "з": "z", "и": "i",
        "й": "y", "к": "k", "л": "l", "м": "m", "н": "n", "о": "o", "п": "p", "р": "r", "с": "s", "т": "t",
        "у": "u", "ф": "f", "х": "x", "ц": "ts", "ч": "ch", "ш": "sh", "щ": "sh", "ъ": "'", "ы": "i", "ь": "",
        "э": "e", "ю": "yu", "я": "ya", "ў": "o'", "қ": "q", "ғ": "g'", "ҳ": "h"}
CYR_RE = re.compile("[а-яёўқғҳА-ЯЁЎҚҒҲ]")


def to_latin(text):
    """Kirillcha harflarni lotinga o'giradi (so'z boshidagi 'е' -> 'ye')."""
    if not CYR_RE.search(text or ""):
        return text
    out = []
    for i, ch in enumerate(text):
        low = ch.lower()
        if low not in _CYR:
            out.append(ch)
            continue
        lat = _CYR[low]
        if low == "е" and (i == 0 or not text[i - 1].isalpha()):
            lat = "ye"
        out.append(lat.capitalize() if ch.isupper() and lat else lat)
    return "".join(out)


def style_reply(text, rnd=random):
    """Model/kutish javobi -> 1-3 ta uslublangan xabar."""
    cfg = load()
    use_abbr = rnd.random() < float(cfg.get("qisqartma_ehtimoli", 0.4))
    out = []
    for p in split_parts(to_latin(text)):
        p = strip_apos(p)
        if use_abbr:
            p = abbreviate(p, cfg.get("qisqartmalar", {}))
        p = finish(limit_emoji(p))
        if p:
            out.append(p)
    return out


def style_template(text):
    """Halollik shablonlari: faqat formatlash, ma'nosi aniq qolishi uchun qisqartma va bo'lish yo'q."""
    return [finish(strip_apos(to_latin(text)))]


def is_promise_hold(text):
    """Va'da yoki holat da'vosi bor kutish gapi ("keyn yozaman", "hoz bandman") - ishlatilmaydi."""
    return bool(PROMISE_HOLD_RE.search(APOS_RE.sub("", (text or "").lower())))


def holds():
    """Ruxsat etilgan kutish javoblari: fayldagilardan va'dali/holatli bo'lganlari olib tashlanadi."""
    out = []
    for h in (load().get("kutish") or []) + DEFAULT["kutish"]:
        h = str(h).strip()
        if h and not is_promise_hold(h) and h not in out:
            out.append(h)
    return out


def _words(text):
    return {w for w in re.findall(r"\w+", strip_apos(text or "").lower()) if len(w) > 1}


def pick_examples(group, text, k=6, rnd=random):
    """Munosabatga mos guruhdan 4-6 ta namuna: avval o'xshashlari, qolgani tasodifiy."""
    pairs = [p for p in load().get(group, []) if isinstance(p, list) and len(p) == 2]
    if not pairs:
        return []
    q = _words(text)
    scored = sorted(pairs, key=lambda p: len(q & _words(p[0])), reverse=True)
    top = [p for p in scored if q & _words(p[0])][:k]
    rest = [p for p in pairs if p not in top]
    rnd.shuffle(rest)
    want = min(len(pairs), max(4, len(top)), k)
    return top + rest[:want - len(top)]
