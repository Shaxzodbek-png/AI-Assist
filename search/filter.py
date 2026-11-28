# Qidiruv natijalarini filtrlash: dublikatlar, spam domenlar, rasmiy manbalar oldinga, eskilar pastga.
import datetime
import os
import re
from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode

DOMAINS_FILE = os.path.join(os.path.dirname(__file__), "domains.txt")
TRACKING = re.compile(r"^(utm_|fbclid$|gclid$|yclid$|mc_|ref$|ref_src$)")
STALE_YEARS = 2


def load_domains(path=DOMAINS_FILE):
    spam, official, section = set(), [], None
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.strip().lower()
                if not line or line.startswith("#"):
                    continue
                if line in ("[spam]", "[official]"):
                    section = line[1:-1]
                elif section == "spam":
                    spam.add(line)
                elif section == "official":
                    official.append(line)
    except OSError:
        pass
    return spam, official


def domain_of(url):
    host = (urlsplit(url).hostname or "").lower()
    return host[4:] if host.startswith("www.") else host


def normalize_url(url):
    """Dublikat aniqlash uchun: sxema/www/oxirgi '/'/fragment/utm_* larsiz."""
    p = urlsplit(url.strip())
    query = urlencode([(k, v) for k, v in parse_qsl(p.query) if not TRACKING.match(k.lower())])
    path = p.path.rstrip("/") or ""
    return urlunsplit(("", domain_of(url), path, query, ""))


def matches(domain, pattern):
    """'github.com' (subdomenlar bilan), '*.readthedocs.io', 'docs.*'."""
    if pattern.startswith("*."):
        return domain.endswith(pattern[1:])
    if pattern.endswith(".*"):
        return domain.startswith(pattern[:-1])
    return domain == pattern or domain.endswith("." + pattern)


def result_date(r):
    """publishedDate, bo'lmasa havola/sarlavhadagi yil (2015 -> 2015-01-01)."""
    pub = r.get("published") or ""
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})", pub)
    if m:
        try:
            return datetime.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            pass
    m = re.search(r"(?<!\d)(20[0-3]\d|199\d)(?!\d)", f"{r.get('url', '')} {r.get('title', '')}")
    return datetime.date(int(m.group(1)), 1, 1) if m else None


def _title_words(t):
    return {w for w in re.findall(r"\w+", (t or "").lower()) if len(w) > 2}


def _same_title(a, b):
    wa, wb = _title_words(a), _title_words(b)
    return bool(wa and wb) and len(wa & wb) / len(wa | wb) >= 0.9


def rank(results, k=5, today=None, domains=None):
    """Filtrlangan va tartiblangan k ta natija. Har biriga official/date/stale belgilari qo'shiladi."""
    today = today or datetime.date.today()
    spam, official = domains or load_domains()
    seen_urls, kept = set(), []
    for r in results:
        dom = domain_of(r["url"])
        if any(matches(dom, s) for s in spam):
            continue
        key = normalize_url(r["url"])
        if key in seen_urls:
            continue
        if any(x["domain"] == dom and _same_title(r.get("title"), x.get("title")) for x in kept):
            continue  # bir saytdagi deyarli bir xil sarlavha
        seen_urls.add(key)
        d = result_date(r)
        age = (today - d).days / 365 if d else None
        r = {**r, "domain": dom, "official": any(matches(dom, o) for o in official),
             "date": d.isoformat() if d else "", "stale": bool(age and age > STALE_YEARS)}
        # SearXNG o'rni yumshoq hisobga olinadi, rasmiy manba (+0.5) top-10 dagi oddiy saytdan oldinda bo'ladi
        score = max(0.0, 1.0 - 0.04 * r.get("position", 0))
        score += 0.5 if r["official"] else 0
        if age is not None:
            score += -0.6 if age > 5 else (-0.4 if age > STALE_YEARS else (0.1 if age < 1 else 0))
        r["score"] = round(score, 3)
        kept.append(r)
    kept.sort(key=lambda x: x["score"], reverse=True)
    return kept[:k]
