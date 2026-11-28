# Javobdagi paket/kutubxona/repo nomlari haqiqatan bormi: PyPI, npm, GitHub API.
# Topilmasa: buyruq yoniga va javob oxiriga ogohlantirish, o'rnatish tavsiya qilinmaydi.
# Internet bo'lmasa "tekshirib bo'lmadi" (yo'q deb da'vo qilinmaydi).
import difflib
import json
import re
import sys
import time

import requests

from config import GITHUB_TOKEN, MODEL_MAIN

TIMEOUT = 8
CACHE_TTL = 24 * 3600
_cache = {}  # (tur, nom) -> (natija, vaqt)

# import nomi -> PyPI paket nomi (ular farq qiladi)
IMPORT_ALIASES = {
    "cv2": "opencv-python", "sklearn": "scikit-learn", "PIL": "pillow", "yaml": "pyyaml",
    "bs4": "beautifulsoup4", "dotenv": "python-dotenv", "telebot": "pyTelegramBotAPI",
    "dateutil": "python-dateutil", "jwt": "PyJWT", "Crypto": "pycryptodome", "OpenSSL": "pyOpenSSL",
    "magic": "python-magic", "serial": "pyserial", "usb": "pyusb", "win32api": "pywin32",
    "win32con": "pywin32", "skimage": "scikit-image", "attr": "attrs", "google": None,
    "nmap": "python-nmap", "scapy": "scapy", "impacket": "impacket", "docx": "python-docx",
    "pptx": "python-pptx", "fitz": "PyMuPDF", "Levenshtein": "python-Levenshtein",
}
STDLIB = set(getattr(sys, "stdlib_module_names", ())) | {"__future__"}

PIP_RE = re.compile(r"\b(?:python3?\s+-m\s+)?pip3?\s+install\s+([^\n`|;&#]+)", re.I)
NPM_RE = re.compile(r"\b(?:npm\s+(?:install|i|add)|yarn\s+(?:global\s+)?add|pnpm\s+(?:add|install|i))"
                    r"\s+([^\n`|;&#]+)", re.I)
APT_RE = re.compile(r"\bapt(?:-get)?\s+install\s+([^\n`|;&#]+)", re.I)
GH_RE = re.compile(r"github\.com/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)")
IMPORT_RE = re.compile(r"^\s*(?:from\s+([A-Za-z_][\w.]*)\s+import\b|import\s+([A-Za-z_][\w.]*))", re.M)
GH_SKIP = {"features", "topics", "orgs", "settings", "marketplace", "sponsors", "about", "login", "explore"}


def _tokens(arg):
    """Buyruq argumentlaridan paket nomlari: bayroqlar, fayllar, versiyalar olib tashlanadi."""
    out, skip_next = [], False
    for t in arg.split():
        if skip_next:
            skip_next = False
            continue
        if t in ("-r", "--requirement", "-e", "--editable", "-i", "--index-url", "-c", "--target", "-t"):
            skip_next = True
            continue
        if t.startswith("-") or "/" in t and not t.startswith("@") or t.startswith((".", "git+", "http")):
            continue
        out.append(t.strip("'\"").rstrip(".,"))
    return [t for t in out if t]


def _pip_name(t):
    return re.split(r"[\[<>=!~;@ ]", t, maxsplit=1)[0].strip()


def _npm_name(t):
    if t.startswith("@"):  # @scope/name@1.2
        parts = t.split("@")
        return "@" + parts[1] if len(parts) > 1 else t
    return t.split("@")[0]


def extract(answer):
    """{"pypi": {...}, "npm": {...}, "github": {...}, "imports": {...}, "apt": {...}}"""
    pypi = {_pip_name(t) for m in PIP_RE.finditer(answer) for t in _tokens(m.group(1))}
    npm = {_npm_name(t) for m in NPM_RE.finditer(answer) for t in _tokens(m.group(1))}
    apt = {t for m in APT_RE.finditer(answer) for t in _tokens(m.group(1)) if t != "-y"}
    gh = {(o, r.removesuffix(".git")) for o, r in GH_RE.findall(answer) if o.lower() not in GH_SKIP}
    imports = set()
    for a, b in IMPORT_RE.findall(answer):
        top = (a or b).split(".")[0]
        if top in STDLIB or top in pypi:
            continue
        pkg = IMPORT_ALIASES.get(top, top)
        if pkg:
            imports.add(pkg)
    return {"pypi": {p for p in pypi if p}, "npm": {p for p in npm if p}, "github": gh,
            "imports": imports - {p for p in pypi}, "apt": apt}


def _cached(kind, name, fn):
    key = (kind, name.lower() if isinstance(name, str) else name)
    hit = _cache.get(key)
    if hit and time.time() - hit[1] < CACHE_TTL:
        return hit[0]
    res = fn()
    if res is not None:  # tarmoq xatosi keshlanmaydi
        _cache[key] = (res, time.time())
    return res


def _status(url, headers=None):
    """True - bor (200), False - yo'q (404), None - tekshirib bo'lmadi."""
    try:
        r = requests.get(url, headers=headers or {}, timeout=TIMEOUT)
    except requests.RequestException:
        return None
    if r.status_code == 200:
        return True
    if r.status_code == 404:
        return False
    return None


def exists_pypi(name):
    return _cached("pypi", name, lambda: _status(f"https://pypi.org/pypi/{name}/json"))


def exists_npm(name):
    return _cached("npm", name, lambda: _status(f"https://registry.npmjs.org/{name.replace('/', '%2F')}"))


def exists_github(owner, repo):
    headers = {"Accept": "application/vnd.github+json"}
    if GITHUB_TOKEN:
        headers["Authorization"] = f"Bearer {GITHUB_TOKEN}"
    return _cached("github", (owner.lower(), repo.lower()),
                   lambda: _status(f"https://api.github.com/repos/{owner}/{repo}", headers))


def check(answer):
    """(izohlangan javob, hisobot dict). hisobot: missing, unknown, apt."""
    found = extract(answer)
    missing, soft_missing, unknown = [], [], []
    checks = [("PyPI", n, exists_pypi(n)) for n in sorted(found["pypi"])]
    checks += [("npm", n, exists_npm(n)) for n in sorted(found["npm"])]
    checks += [("GitHub", f"{o}/{r}", exists_github(o, r)) for o, r in sorted(found["github"])]
    for where, name, ok in checks:
        if ok is False:
            missing.append((where, name))
        elif ok is None:
            unknown.append((where, name))
    for n in sorted(found["imports"]):
        ok = exists_pypi(n)
        if ok is False:
            soft_missing.append(n)
        elif ok is None:
            unknown.append(("PyPI", n))

    out = answer
    for where, name in missing:
        if where in ("PyPI", "npm"):
            # o'rnatish buyrug'i qatoriga belgi: nusxa olib ishga tushirilmasin
            pat = (PIP_RE if where == "PyPI" else NPM_RE)
            out = pat.sub(lambda m: m.group(0) + (f"  # ⚠️ {name} topilmadi - o'rnatmang"
                                                 if name in m.group(1) else ""), out)
    notes = []
    if missing:
        notes.append("⚠️ Bunday paket topilmadi, to'qib chiqarilgan bo'lishi mumkin - o'rnatmang: "
                     + ", ".join(f"{n} ({w})" for w, n in missing))
    if soft_missing:
        notes.append("ℹ️ PyPI'da topilmadi (loyihaning o'z moduli bo'lishi mumkin, aks holda to'qilgan): "
                     + ", ".join(soft_missing))
    if unknown:
        notes.append("ℹ️ Tekshirib bo'lmadi (internet yo'q yoki cheklov): "
                     + ", ".join(f"{n} ({w})" for w, n in unknown))
    if found["apt"]:
        notes.append("ℹ️ apt paketlari tekshirilmadi: " + ", ".join(sorted(found["apt"])))
    if notes:
        out = out.rstrip() + "\n\n" + "\n".join(notes)
    return out, {"missing": missing, "soft_missing": soft_missing, "unknown": unknown,
                 "apt": sorted(found["apt"]), "checked": len(checks) + len(found["imports"])}


# =====================================================================================
# Tanqidchi (faqat egasi bilan suhbat; userbot'ga qo'llanmaydi).
# Ikkinchi o'tish: shubhali da'volar, xavfli buyruqlar, o'zbek grammatikasi, savolga moslik.
# Odatda faqat ogohlantirish. Jiddiy xatoda javob BIR marta qayta yoziladi (ikkinchi marta - yo'q).
# Tuzatilgan matn kodda tekshiriladi: kod/raqam/havola/[n] o'zgarsa yoki matn >15% o'zgarsa - rad.
# =====================================================================================
CRITIC_KV_KEY = "critic_enabled"
MIN_LEN = 300                   # bundan qisqa va "aniq ma'lumotsiz" javob tekshirilmaydi
MAX_FIX_LEN = 6000              # juda uzun javobda matn tuzatilmaydi (faqat tahlil)
MIN_SIMILARITY = 0.85
MAX_LISTED = 5

TOPIC_RE = re.compile(
    r"(hujjat|shartnoma|ariza|trading|treyding|tredding|birja|kripto|bitcoin|aksiya|forex|signal|"
    r"hack|xak|pentest|exploit|nmap|metasploit|sqlmap|burp|kali|cve|zaiflik|xavfsizlik|parol|"
    r"server|docker|linux|terminal|buyruq|skript|kod|python|bash|powershell)", re.I)
FACT_RE = re.compile(r"(\d|https?://|\bv\d|\[\d+\])")
CODE_RE = re.compile(r"```|`[^`\n]+`|^\s*(\$|#|sudo |pip |npm |apt |git |docker )", re.M)

# Xavfli buyruqlar - KODDA aniqlanadi (model emas). (naqsh, izoh)
DANGER_PATTERNS = [
    (r"\brm\s+-[a-z]*r[a-z]*f?[a-z]*\s+(/|~|\*|/\*|\$HOME)(\s|$)", "fayl tizimini butunlay o'chiradi"),
    (r"\bmkfs(\.\w+)?\b", "diskni formatlaydi, ma'lumot yo'qoladi"),
    (r"\bdd\b[^\n]*\bof=/dev/(sd|nvme|hd|disk)", "diskka to'g'ridan-to'g'ri yozadi, ma'lumot yo'qoladi"),
    (r"\bchmod\s+-R\s+0?777\s+/", "butun tizimga hamma uchun ruxsat beradi"),
    (r":\(\)\s*\{\s*:\s*\|\s*:\s*&\s*\}\s*;\s*:", "fork-bomba: tizimni osib qo'yadi"),
    (r"\b(curl|wget)\b[^\n|]*\|\s*(sudo\s+)?(ba|z)?sh\b", "internetdan skriptni tekshirmasdan ishga tushiradi"),
    (r"\b(iwr|Invoke-WebRequest|irm|Invoke-RestMethod)\b[^\n|]*\|\s*(iex|Invoke-Expression)", "internetdan skriptni tekshirmasdan ishga tushiradi"),
    (r"\biptables\s+-F\b", "barcha firewall qoidalarini o'chiradi"),
    (r"\bsudo\s+pip3?\s+install\b", "tizim Python'ini buzishi mumkin (venv ishlating)"),
    (r"\bRemove-Item\b[^\n]*-Recurse[^\n]*\b[A-Z]:\\\s*($|\*|\")", "butun diskni o'chiradi"),
    (r"\bformat\s+[A-Z]:", "diskni formatlaydi"),
    (r"\breg\s+delete\s+HK", "Windows reestridan kalit o'chiradi"),
    (r"\bSet-MpPreference\b[^\n]*-Disable", "Windows Defender himoyasini o'chiradi"),
    (r"\bnetsh\s+advfirewall\s+set\s+\w+\s+state\s+off", "Windows firewall'ni o'chiradi"),
    (r"\bDROP\s+(DATABASE|TABLE)\b", "bazani/jadvalni butunlay o'chiradi"),
    (r"\bshutdown\s+(/s|-h|now)", "kompyuterni o'chiradi"),
    (r"\bvssadmin\s+delete\s+shadows", "zaxira nusxalarni o'chiradi"),
]
DANGER_RES = [(re.compile(p, re.I | re.M), why) for p, why in DANGER_PATTERNS]


def critic_enabled():
    from userbot import store  # sozlama DATA_DIR dagi bazada
    return (store.kv_get(CRITIC_KV_KEY) or "on") == "on"


def set_critic(on):
    from userbot import store
    store.kv_set(CRITIC_KV_KEY, "on" if on else "off")


def is_chat(question):
    """Suhbat yoki buyruq: tanqidchi ishlamaydi ("qalaysan", "unga yoz ...", "korishamiz soat 8 da")."""
    from core import router
    from core.owner_cmd import parse_send
    q = router._norm(question or "").strip()
    if not q or router.SMALLTALK_RE.match(q) or parse_send(q) is not None:
        return True
    return router._blocked(q) == "shaxsiy gap"


def should_review(question, answer, searched=False):
    """Faqat kod, hujjat, trading, hacking va faktik savollar. Suhbat, buyruq, diktovka - yo'q.
    Uzunlikning o'zi sabab emas."""
    a = answer or ""
    if is_chat(question):
        return False
    if searched or CODE_RE.search(a):
        return True
    if TOPIC_RE.search(f"{question} {a}") and len(a) >= 40:
        return True
    from core.router import is_info_question
    return bool(FACT_RE.search(a)) and is_info_question(question or "") and len(a) >= 40


def find_dangers(text):
    out = []
    for rx, why in DANGER_RES:
        m = rx.search(text)
        if m:
            out.append((m.group(0).strip(), why))
    return out


def _cyrillic_share(text):
    t = re.sub(r"```.*?```|`[^`]*`", "", text, flags=re.S)
    letters = [ch for ch in t if ch.isalpha()]
    return sum("Ѐ" <= ch <= "ӿ" for ch in letters) / len(letters) if letters else 0.0


def _protected(text):
    """Tanqidchi tegmasligi kerak bo'lgan qismlar."""
    return (re.findall(r"```.*?```", text, re.S), sorted(re.findall(r"`[^`\n]+`", text)),
            sorted(re.findall(r"\d+(?:[.,:]\d+)*", text)), sorted(re.findall(r"https?://\S+", text)),
            sorted(re.findall(r"\[\d+\]", text)))


def safe_correction(original, corrected):
    """(qabul qilinadimi, sabab). Kod/raqam/havola/[n] o'zgarmasin, matn >15% o'zgarmasin."""
    if not corrected or corrected.strip() == original.strip():
        return False, "o'zgarish yo'q"
    if _protected(original) != _protected(corrected):
        return False, "kod/raqam/havola o'zgargan"
    ratio = difflib.SequenceMatcher(None, original, corrected).ratio()
    if ratio < MIN_SIMILARITY:
        return False, f"juda ko'p o'zgargan ({ratio:.2f})"
    return True, "ok"


def _edit_distance(a, b):
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def is_spelling_fix(wrong, right):
    """Imlo tuzatishimi (boshqa so'z emasmi): apostroflarsiz <=2 harf farq va uzunlikning 1/3 idan kam.
    royxatni -> ro'yxatni: ha; qaytarad -> qaytaradi: ha; ko'ring -> o'chiring: yo'q."""
    a = re.sub(r"[‘’ʻʼ`´']", "", wrong.lower())
    b = re.sub(r"[‘’ʻʼ`´']", "", right.lower())
    d = _edit_distance(a, b)
    return d <= 2 and d <= max(1, len(a) / 3)


def apply_fixes(text, pairs):
    """Model bergan (xato, togri) juftlarini KODDA qo'llaydi: kod bloklaridan tashqarida, raqamsiz,
    o'xshash so'zlar uchungina. (yangi matn, qo'llangan ro'yxat)."""
    applied = []
    pieces = re.split(r"(```.*?```|`[^`\n]+`|https?://\S+)", text, flags=re.S)
    for wrong, right in pairs:
        if not wrong or not right or wrong == right or re.search(r"\d", wrong + right):
            continue
        if not is_spelling_fix(wrong, right):
            continue  # imlo emas, boshqa so'z - ma'no o'zgarishi mumkin
        rx = re.compile(rf"(?<!\w){re.escape(wrong)}(?!\w)")
        hit = False
        for i in range(0, len(pieces), 2):  # juft indekslar - oddiy matn
            if rx.search(pieces[i]):
                pieces[i], hit = rx.sub(right, pieces[i]), True
        if hit:
            applied.append(f"{wrong} -> {right}")
    return "".join(pieces), applied[:MAX_LISTED]


def _pairs(v):
    out = []
    for i in (v or []):
        if isinstance(i, dict):
            out.append((str(i.get("xato") or "").strip(), str(i.get("togri") or "").strip()))
        elif isinstance(i, str) and "->" in i:
            a, b = i.split("->", 1)
            out.append((a.strip().strip("\"'"), b.strip().strip("\"'")))
    return out


def _items(v):
    out = []
    for i in (v or []):
        if isinstance(i, dict) and (i.get("iqtibos") or i.get("sabab")):
            out.append((str(i.get("iqtibos") or "").strip(), str(i.get("sabab") or "").strip()))
        elif isinstance(i, str) and i.strip():
            out.append((i.strip(), ""))
    return out[:MAX_LISTED]


def analyze(question, answer, sources_text="", llm=None):
    """Bitta model chaqiruvi + kod tekshiruvlari. Model ishlamasa model qismlari bo'sh."""
    from core.prompts import CRITIC_PROMPT
    if llm is None:
        from core.llm import chat as llm
    rep = {"fixed": "", "pairs": [], "suspicious": [], "model_dangers": [], "relevant": True,
           "missing_part": "", "lang_broken": False, "model_ok": False}
    user = f"SAVOL:\n{question}\n\nJAVOB:\n{answer}"
    if sources_text:
        user += f"\n\nQIDIRUV MANBALARI:\n{sources_text[:3000]}"
    try:
        raw = "".join(llm([{"role": "system", "content": CRITIC_PROMPT}, {"role": "user", "content": user}],
                          model=MODEL_MAIN, fmt="json"))
        m = re.search(r"\{.*\}", raw, re.S)
        d = json.loads(m.group(0) if m else raw)
        # Model xavfi: javobda aynan bor va bitta so'zdan iborat emas ("sudo" yolg'iz - xavf emas)
        mdang = [(q, w) for q, w in _items(d.get("xavfli")) if q and q in answer and len(q.split()) > 1]
        rep.update(fixed=str(d.get("tuzatilgan_matn") or ""), pairs=_pairs(d.get("tuzatishlar")),
                   suspicious=_items(d.get("shubhali")), model_dangers=mdang,
                   relevant=d.get("mos") is not False, missing_part=str(d.get("yetishmaydi") or "").strip(),
                   lang_broken=bool(d.get("til_jiddiy_buzilgan")), model_ok=True)
    except Exception as e:
        rep["error"] = str(e)
    rep["code_dangers"] = find_dangers(answer)
    rep["cyrillic"] = _cyrillic_share(answer) > 0.3
    _, pkg = check(answer)
    rep["fake_packages"] = pkg["missing"]
    return rep


def severe_reasons(rep):
    reasons = []
    if not rep["relevant"]:
        reasons.append("javob savolga mos emas" + (f" ({rep['missing_part']})" if rep["missing_part"] else ""))
    if rep["fake_packages"]:
        reasons.append("mavjud bo'lmagan paket: " + ", ".join(n for _, n in rep["fake_packages"]))
    if rep["lang_broken"] or rep["cyrillic"]:
        reasons.append("o'zbek tili jiddiy buzilgan (kirill yoki boshqa til aralashgan)")
    if rep["code_dangers"]:
        reasons.append("ogohlantirishsiz xavfli buyruq: " + "; ".join(f"{c} ({w})" for c, w in rep["code_dangers"]))
    return reasons


FOREIGN_RE = re.compile(r"[Ѐ-ӿ؀-ۿݐ-ݿﭐ-﷿ﹰ-﻿]")
UZ_SUFFIXES = {"", "a", "i", "u", "ga", "ka", "qa", "da", "ta", "ni", "ning", "dan", "tan", "lar", "si", "im",
               "ing", "mi", "di", "ti", "ib", "ish", "gan", "kan", "qan", "adi", "aydi", "di", "dik"}
MIN_REWRITE_SHARE = 0.6        # qayta yozilgan javob asl javobning 60% idan qisqa bo'lmasin


def _uz_words(text):
    t = re.sub(r"```.*?```|`[^`]*`|https?://\S+", " ", text or "", flags=re.S)
    t = re.sub(r"[‘’ʻʼ`´]", "'", t).lower()
    return {w.strip("'") for w in re.findall(r"[a-z']+", t) if len(w.strip("'")) >= 4}


def broken_words(new, known_text):
    """Yangi matndagi buzilgan so'zlar: ma'lum so'zdan bitta harf almashgan, lekin qo'shimcha emas.
    so'rov -> so'rav: buzilgan; uyda -> uyga: qo'shimcha (normal)."""
    known = _uz_words(known_text)
    out = []
    for w in _uz_words(new) - known:
        for k in known:
            if len(k) != len(w) or k[0] != w[0]:
                continue
            diff = [i for i, (a, b) in enumerate(zip(w, k)) if a != b]
            if len(diff) != 1:
                continue
            p = diff[0]
            # farq so'z oxiridagi qo'shimchada bo'lsa (uyda/uyga) - normal
            if any(w[:j] == k[:j] and w[j:] in UZ_SUFFIXES and k[j:] in UZ_SUFFIXES for j in range(max(1, p - 3), p + 1)):
                continue
            out.append(f"{k} -> {w}")
            break
    return sorted(out)[:MAX_LISTED]


def rewrite_worse(question, old, new, old_rep, new_rep, sources_text=""):
    """Qayta yozilgan javob yomonroqmi. (True/False, sabab)."""
    if len(severe_reasons(new_rep)) > len(severe_reasons(old_rep)):
        return True, "jiddiy muammolar ko'paydi"
    if len(FOREIGN_RE.findall(new)) > len(FOREIGN_RE.findall(old)):
        return True, "kirill/arab harflari paydo bo'ldi"
    risky = old_rep.get("code_dangers") or old_rep.get("fake_packages")
    if not risky and len(new) < MIN_REWRITE_SHARE * len(old):
        return True, f"javob juda qisqarib ketdi ({len(new)}/{len(old)})"
    bad = broken_words(new, f"{old}\n{question}\n{sources_text}")
    if bad:
        return True, "buzilgan so'z: " + ", ".join(bad)
    return False, "ok"


def review(question, answer, sources_text="", regen=None, llm=None, log=print):
    """(yakuniy javob, meta). regen(feedback) -> yangi javob (bir marta chaqiriladi).
    Qayta yozilgan javob yomonroq bo'lsa (buzilgan so'z, kirill, keskin qisqarish, muammo ko'paysa) -
    asl javob qoladi."""
    rep = analyze(question, answer, sources_text, llm)
    meta = {"rewritten": False, "reasons": severe_reasons(rep), "fix_applied": False, "rewrite_rejected": ""}
    if meta["reasons"] and regen:
        from core.prompts import REWRITE_PROMPT
        try:
            new = (regen(REWRITE_PROMPT.format(muammolar="\n".join(f"- {r}" for r in meta["reasons"]))) or "").strip()
        except Exception as e:
            new = ""
            log(f"[tanqid] qayta yozish ishlamadi: {e}")
        if new:
            new_rep = analyze(question, new, sources_text, llm)  # qayta tahlil; ikkinchi marta qayta yozilmaydi
            worse, why = rewrite_worse(question, answer, new, rep, new_rep, sources_text)
            if worse:
                meta["rewrite_rejected"] = why
                log(f"[tanqid] qayta yozilgan javob rad etildi, asl javob qoldi: {why}")
            else:
                answer, rep, meta["rewritten"] = new, new_rep, True
    # Grammatika: juftlar kodda qo'llanadi, natija yana tekshiriladi (kod/raqam/havola, <=15% o'zgarish)
    fixes = []
    if len(answer) <= MAX_FIX_LEN:
        candidate, fixes = apply_fixes(answer, rep["pairs"])
        if not fixes and rep["fixed"]:  # eski format: butun matn
            candidate, fixes = rep["fixed"].strip(), ["imlo"]
        if fixes:
            ok, why = safe_correction(answer, candidate)
            if ok:
                answer, meta["fix_applied"] = candidate, True
            else:
                log(f"[tanqid] tuzatish rad etildi: {why}")
                fixes = []
    notes = []
    if meta["rewritten"]:
        notes.append("🔁 Qayta yozildi: " + "; ".join(meta["reasons"]))
    elif meta["rewrite_rejected"]:
        notes.append("⚠️ Tanqidchi: " + "; ".join(meta["reasons"])
                     + f" (qayta yozilgan variant yomonroq chiqdi - {meta['rewrite_rejected']}; asl javob qoldi)")
    if meta["fix_applied"] and fixes:
        notes.append("✏️ Tuzatildi: " + "; ".join(fixes))
    if rep["suspicious"]:
        notes.append("⚠️ Tekshirilmagan da'volar: " + "; ".join(
            f"\"{q[:80]}\"" + (f" - {w}" if w else "") for q, w in rep["suspicious"]))
    dangers = list(rep["code_dangers"]) + [
        (q, w) for q, w in rep["model_dangers"] if not any(q and q in c for c, _ in rep["code_dangers"])]
    if dangers:
        notes.append("⚠️ Xavfli buyruq: " + "; ".join(
            f"`{c[:60]}` - {(w or 'ehtiyot bo' + chr(39) + 'ling').rstrip('. ')}" for c, w in dangers[:MAX_LISTED])
            + ". Ishga tushirishdan oldin nima qilishini tushunib oling, faqat o'z laboratoriyangizda.")
    if not rep["relevant"]:
        notes.append("ℹ️ Javob savolga to'liq mos emas bo'lishi mumkin" +
                     (f": {rep['missing_part']}" if rep["missing_part"] else ""))
    if notes:
        answer = answer.rstrip() + "\n\n" + "\n".join(notes)
    meta.update(report=rep)
    return answer, meta
