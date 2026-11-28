# O'zbekcha nisbiy vaqt ifodalarini KODDA sanaga aylantirish (model sanani hisoblamaydi).
# parse("oy oxirida", now) -> {"date": date, "time": "HH:MM"|None, "exact": bool, "phrase": "oy oxiri"}
import calendar
import datetime
import re

WEEKDAYS = {"dushanba": 0, "seshanba": 1, "chorshanba": 2, "payshanba": 3,
            "juma": 4, "shanba": 5, "yakshanba": 6}
MONTHS = {"yanvar": 1, "fevral": 2, "mart": 3, "aprel": 4, "may": 5, "iyun": 6, "iyul": 7,
          "avgust": 8, "sentabr": 9, "sentyabr": 9, "oktabr": 10, "oktyabr": 10,
          "noyabr": 11, "dekabr": 12}
MONTH_NAMES = ["", "yanvar", "fevral", "mart", "aprel", "may", "iyun", "iyul", "avgust",
               "sentabr", "oktabr", "noyabr", "dekabr"]
DAY_NAMES = ["dushanba", "seshanba", "chorshanba", "payshanba", "juma", "shanba", "yakshanba"]
PARTS_OF_DAY = [(r"ertalab|ertalabki", "09:00"), (r"tushda|tushlikda|tushdan keyin", "13:00"),
                (r"kechqurun|kechki|oqshom", "19:00"), (r"kechasi|tunda", "22:00")]
_NUM_WORDS = {"bir": 1, "ikki": 2, "uch": 3, "to'rt": 4, "tort": 4, "besh": 5, "olti": 6,
              "yetti": 7, "sakkiz": 8, "to'qqiz": 9, "toqqiz": 9, "o'n": 10, "on": 10}


def _norm(text):
    return re.sub(r"[‘’ʻʼ`´']", "'", (text or "").lower())


def _num(s):
    return int(s) if s.isdigit() else _NUM_WORDS.get(s)


def _next_weekday(today, wd, next_week=False):
    """Bugundan keyingi eng yaqin shu kun (bugun bo'lsa - keyingi hafta). next_week: kelasi haftadagisi."""
    if next_week:
        monday_next = today + datetime.timedelta(days=7 - today.weekday())
        return monday_next + datetime.timedelta(days=wd)
    delta = (wd - today.weekday()) % 7 or 7
    return today + datetime.timedelta(days=delta)


def _month_end(y, m):
    return datetime.date(y, m, calendar.monthrange(y, m)[1])


def _add_month(d, n=1):
    idx = d.year * 12 + d.month - 1 + n
    return datetime.date(idx // 12, idx % 12 + 1, 1)


def _parse_time(t):
    # 15:30 yoki "soat 15.30" (oddiy 05.12 - sana, soat emas)
    m = re.search(r"\b(\d{1,2}):(\d{2})\b", t) or re.search(r"\bsoat\s*(\d{1,2})\.(\d{2})\b", t)
    if m and int(m.group(1)) < 24 and int(m.group(2)) < 60:
        return f"{int(m.group(1)):02d}:{m.group(2)}"
    m = re.search(r"\bsoat\s*(\d{1,2})\b", t)
    if m:
        h = int(m.group(1))
        if 1 <= h <= 7:  # "soat 3 da" odatda kunduzi 15:00
            h += 12
        if h < 24:
            return f"{h:02d}:00"
    for pat, val in PARTS_OF_DAY:
        if re.search(rf"\b({pat})", t):
            return val
    return None


def parse(text, now=None):
    """Matndan sana topadi. Topilmasa None. exact=False - taxminiy (oy oxiri, keyingi hafta ...)."""
    now = now or datetime.datetime.now()
    today = now.date()
    t = _norm(text)
    tm = _parse_time(t)

    def res(d, exact, phrase):
        return {"date": d, "time": tm, "exact": exact, "phrase": phrase}

    # Aniq sana: 5-dekabr, 5 dekabr, dekabr 5
    m = re.search(r"\b(\d{1,2})\s*-?\s*(" + "|".join(MONTHS) + r")", t)
    m2 = None if m else re.search(r"\b(" + "|".join(MONTHS) + r")\s+(\d{1,2})\b", t)
    if m or m2:
        day, mon = (int(m.group(1)), m.group(2)) if m else (int(m2.group(2)), m2.group(1))
        m = m or m2
        d = _safe_date(today.year, MONTHS[mon], day)
        if d:
            if d < today:
                d = _safe_date(today.year + 1, d.month, d.day) or d
            return res(d, True, m.group(0))
    # 05.12, 5/12, 2026-12-05
    m = re.search(r"\b(\d{4})-(\d{2})-(\d{2})\b", t)
    if m:
        d = _safe_date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        if d:
            return res(d, True, m.group(0))
    m = re.search(r"\b(\d{1,2})[./](\d{1,2})(?:[./](\d{2,4}))?\b", t)
    if m and not re.search(r"soat\s*" + re.escape(m.group(0)), t):
        y = int(m.group(3)) if m.group(3) else today.year
        y = y + 2000 if y < 100 else y
        d = _safe_date(y, int(m.group(2)), int(m.group(1)))
        if d:
            if d < today and not m.group(3):
                d = _safe_date(y + 1, d.month, d.day) or d
            return res(d, True, m.group(0))

    if re.search(r"\bbugun", t):
        return res(today, True, "bugun")
    if re.search(r"\bindin", t):
        return res(today + datetime.timedelta(days=2), True, "indinga")
    if re.search(r"\b(ertaga|erta|erte|ertang)\b", t) or re.search(r"\bertaga", t):
        return res(today + datetime.timedelta(days=1), True, "ertaga")
    m = re.search(r"\b(\d+|" + "|".join(_NUM_WORDS) + r")\s*(kun|hafta|oy)(dan| o'tib| keyin)", t)
    if m and _num(m.group(1)):
        n = _num(m.group(1))
        unit = m.group(2)
        if unit == "kun":
            return res(today + datetime.timedelta(days=n), True, m.group(0))
        if unit == "hafta":
            return res(today + datetime.timedelta(days=7 * n), False, m.group(0))
        return res(_add_month(today, n), False, m.group(0))

    for name, wd in WEEKDAYS.items():
        m = re.search(rf"\b((kelasi|keyingi)\s+)?{name}", t)
        # "shanba" "yakshanba"/"seshanba" ichida ham bor: oldidagi harf bo'lmasin (\b) - yuqorida bor
        if m:
            return res(_next_weekday(today, wd, bool(m.group(1))), True, m.group(0))

    if re.search(r"\bhafta\s*oxir", t):
        return res(_next_weekday(today, 5) if today.weekday() != 5 else today, False, "hafta oxiri")
    if re.search(r"\b(keyingi|kelasi)\s+hafta", t):
        return res(_next_weekday(today, 0, True), False, "keyingi hafta")
    if re.search(r"\b(shu\s+)?hafta\s*(ichida|davomida)", t):
        return res(_next_weekday(today, 4) if today.weekday() < 4 else today, False, "hafta ichida")
    if re.search(r"\boy\s*oxir", t):
        return res(_month_end(today.year, today.month), False, "oy oxiri")
    if re.search(r"\b(keyingi|kelasi)\s+oy|\boy\s*bosh", t):
        return res(_add_month(today, 1), False, "keyingi oy")
    m = re.search(r"\b(" + "|".join(MONTHS) + r")(da|ning|gacha|ga)?\b", t)
    if m:
        mo = MONTHS[m.group(1)]
        y = today.year + (1 if mo < today.month else 0)
        if mo == today.month:
            return res(_month_end(y, mo), False, m.group(0))
        return res(datetime.date(y, mo, 1), False, m.group(0))
    if tm and re.search(r"\bsoat|\d[:.]\d", t):  # faqat soat: bugun (o'tgan bo'lsa ertaga)
        d = today
        if datetime.datetime.combine(today, datetime.time.fromisoformat(tm)) < now:
            d = today + datetime.timedelta(days=1)
        return res(d, True, "soat " + tm)
    return None


def _safe_date(y, m, d):
    try:
        return datetime.date(y, m, d)
    except ValueError:
        return None


def fmt(d, time=None, exact=True):
    """date -> "30-noyabr (yakshanba) 15:00, taxminiy" """
    if not d:
        return "sanasiz"
    if isinstance(d, str):
        d = datetime.date.fromisoformat(d)
    s = f"{d.day}-{MONTH_NAMES[d.month]} ({DAY_NAMES[d.weekday()]})"
    if time:
        s += f" {time}"
    if not exact:
        s += ", taxminiy"
    return s


def today_line(now=None):
    now = now or datetime.datetime.now()
    return f"{now.date().isoformat()}, {DAY_NAMES[now.weekday()]}"
