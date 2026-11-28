# SearXNG orqali qidiruv (Docker'da, faqat shu kompyuterda: 127.0.0.1:8080).
import requests

from config import SEARXNG_URL, SEARCH_TIMEOUT

DOCKER_HELP = (
    "SearXNG'ni ishga tushirish (bir marta):\n"
    "  docker run -d --name searxng --restart unless-stopped -p 127.0.0.1:8080:8080 "
    "-v D:\\RadiuzData\\searxng:/etc/searxng searxng/searxng\n"
    "Keyin D:\\RadiuzData\\searxng\\settings.yml da 'search:' bo'limiga qo'shing:\n"
    "  formats:\n    - html\n    - json\n"
    "va qayta ishga tushiring: docker restart searxng\n"
    "Tekshirish: http://localhost:8080/search?q=test&format=json"
)


class SearchError(Exception):
    """Qidiruv ishlamadi: matnida sabab va ishga tushirish yo'riqnomasi bor."""


def ping():
    try:
        r = requests.get(f"{SEARXNG_URL}/search", params={"q": "test", "format": "json"},
                         timeout=SEARCH_TIMEOUT)
        if r.status_code == 403:
            return False, "SearXNG ishlayapti, lekin JSON format o'chiq.\n" + DOCKER_HELP
        r.raise_for_status()
        return True, f"SearXNG ishlayapti: {len(r.json().get('results', []))} natija"
    except requests.RequestException as e:
        return False, f"SearXNG'ga ulanib bo'lmadi ({SEARXNG_URL}): {e}\n" + DOCKER_HELP


def search(query, n=10, time_range=None):
    """[{title, url, content, engine, published, position}]. Xato bo'lsa SearchError."""
    params = {"q": query, "format": "json", "safesearch": 1}
    if time_range:
        params["time_range"] = time_range  # day | month | year
    try:
        r = requests.get(f"{SEARXNG_URL}/search", params=params, timeout=SEARCH_TIMEOUT)
    except requests.RequestException as e:
        raise SearchError(f"SearXNG'ga ulanib bo'lmadi ({SEARXNG_URL}): {e}\n{DOCKER_HELP}") from e
    if r.status_code == 403:
        raise SearchError("SearXNG JSON formatni o'chirib qo'ygan.\n" + DOCKER_HELP)
    if r.status_code != 200:
        raise SearchError(f"SearXNG xatosi: HTTP {r.status_code}")
    try:
        data = r.json()
    except ValueError as e:
        raise SearchError("SearXNG JSON qaytarmadi.\n" + DOCKER_HELP) from e
    out = []
    for i, it in enumerate(data.get("results", [])[:n]):
        if not it.get("url"):
            continue
        out.append({
            "title": (it.get("title") or "").strip(),
            "url": it["url"],
            "content": (it.get("content") or "").strip(),
            "engine": it.get("engine") or "",
            "published": it.get("publishedDate") or "",
            "position": i,
        })
    return out
