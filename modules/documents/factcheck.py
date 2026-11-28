# Xulosadagi raqam, summa, sana va ismlar hujjat matnida haqiqatan bormi - KODDA tekshirish.
import re

MONTHS = {"yanvar": 1, "fevral": 2, "mart": 3, "aprel": 4, "may": 5, "iyun": 6, "iyul": 7, "avgust": 8,
          "sentabr": 9, "sentyabr": 9, "oktabr": 10, "oktyabr": 10, "noyabr": 11, "dekabr": 12,
          "января": 1, "февраля": 2, "марта": 3, "апреля": 4, "мая": 5, "июня": 6, "июля": 7,
          "августа": 8, "сентября": 9, "октября": 10, "ноября": 11, "декабря": 12,
          "january": 1, "february": 2, "march": 3, "april": 4, "june": 6, "july": 7, "august": 8,
          "september": 9, "october": 10, "november": 11, "december": 12}
_MON = "|".join(sorted(MONTHS, key=len, reverse=True))
NUM_RE = re.compile(r"(?<![\w])\d{1,3}(?:[   ,.]\d{3})+(?:[.,]\d+)?(?!\d)|(?<![\w])\d+(?:[.,]\d+)?(?!\d)")
DATE_NUM_RE = re.compile(r"\b(\d{1,2})[./-](\d{1,2})[./-](\d{4})\b|\b(\d{4})-(\d{2})-(\d{2})\b")
DATE_WORD_RE = re.compile(rf"\b(\d{{1,2}})\s*-?\s*({_MON})(?:\w*)?(?:\s+(\d{{4}}))?|\b({_MON})\w*\s+(\d{{1,2}})(?:,?\s+(\d{{4}}))?", re.I)
NAME_RE = re.compile(r"(?<![\w'’ʻ])[A-ZА-ЯЁʻ][a-zа-яёʻ'’]{2,}(?:\s+[A-ZА-ЯЁ][a-zа-яё'’ʻ]{2,})*")
LOC_RE = re.compile(r"\[[^\]]*\]|\((?:sahifa|slayd|varaq|qator|paragraf)[^)]*\)", re.I)
NAME_SKIP = {"qisqa", "asosiy", "muhim", "takliflarim", "takliflar", "mazmun", "xavfli", "fikrlar", "raqamlar",
             "hujjat", "hujjatda", "shartnoma", "shartnomada", "sahifa", "band", "bandda", "slayd", "varaq",
             "jadval", "xulosa", "ushbu", "bu", "agar", "tomonlar", "tomon", "buyurtmachi", "ijrochi", "pdf",
             "eslatma", "diqqat", "manba", "manbalar", "quyidagi", "shuningdek", "lekin", "ammo", "chunki"}
WARN = " (⚠️ hujjatda topilmadi)"


def _digits(s):
    return re.sub(r"\D", "", s)


def numbers(text):
    """{normallashgan: asl}. Bitta raqamli sonlar (ro'yxat raqamlari) e'tiborga olinmaydi."""
    out = {}
    for m in NUM_RE.finditer(text):
        d = _digits(m.group(0))
        if len(d) >= 2:
            out.setdefault(d.lstrip("0") or "0", m.group(0))
    return out


def dates(text):
    out = {}
    for m in DATE_NUM_RE.finditer(text):
        if m.group(1):
            key = (int(m.group(3)), int(m.group(2)), int(m.group(1)))
        else:
            key = (int(m.group(4)), int(m.group(5)), int(m.group(6)))
        out.setdefault(key, m.group(0))
    for m in DATE_WORD_RE.finditer(text):
        if m.group(1):
            d, mon, y = m.group(1), m.group(2), m.group(3)
        else:
            mon, d, y = m.group(4), m.group(5), m.group(6)
        out.setdefault((int(y) if y else None, MONTHS[mon.lower()], int(d)), m.group(0))
    return out


def _date_found(key, doc_dates):
    y, mo, d = key
    return any(mo == m2 and d == d2 and (y is None or y2 is None or y == y2) for (y2, m2, d2) in doc_dates)


def names(text):
    out = []
    for m in NAME_RE.finditer(text):
        start = m.start()
        before = text[:start].rstrip()
        w = m.group(0)
        if not before or before[-1] in ".!?\n•-*)":  # gap boshi - shunchaki katta harf
            continue
        if before[-1] == ":" and len(w.split()) < 2:  # "Muddat: Ikki oy" - gap boshi; "Imzo: Sardor Aliyev" - ism
            continue
        if w.split()[0].lower() in NAME_SKIP:
            continue
        out.append(w)
    return list(dict.fromkeys(out))


def _name_found(name, doc_lower):
    for part in name.split():
        p = part.lower().replace("’", "'").replace("ʻ", "'")
        stem = p[:max(4, len(p) - 3)]  # "Anvarga" -> "anva", qo'shimchalar uchun
        if stem not in doc_lower:
            return False
    return True


def check(summary, doc_text):
    """Xulosada bo'lib, hujjatda yo'q narsalar: [(tur, asl matn)]."""
    s = LOC_RE.sub(" ", summary)
    doc_lower = doc_text.lower().replace("’", "'").replace("ʻ", "'")
    missing = []
    doc_dates = dates(doc_text)
    sdates = dates(s)
    date_parts = set()  # sanalarning raqam qismlari (05, 12, 2026) - raqam sifatida qayta tekshirilmaydi
    for key, orig in sdates.items():
        date_parts.update(x.lstrip("0") or "0" for x in re.findall(r"\d+", orig))
        if not _date_found(key, doc_dates):
            missing.append(("sana", orig))
    doc_nums = set(numbers(doc_text))
    for d, orig in numbers(s).items():
        if d in date_parts or _digits(orig) in {_digits(x) for x in sdates.values()}:
            continue  # sananing qismi - yuqorida tekshirildi
        if d not in doc_nums:
            missing.append(("raqam", orig))
    for n in names(s):
        if not _name_found(n, doc_lower):
            missing.append(("ism", n))
    return missing


def mark(summary, missing):
    """Har topilmagan narsaning birinchi uchrashuvidan keyin belgi qo'yadi."""
    for _, orig in missing:
        i = summary.find(orig)
        if i >= 0 and not summary[i + len(orig):].startswith(WARN):
            summary = summary[:i + len(orig)] + WARN + summary[i + len(orig):]
    return summary
