# Qidiruv -> filtr -> prompt uchun kontekst va (kod yozadigan) manbalar ro'yxati.
from config import SEARCH_RESULTS
from search import filter as sfilter
from search.searx import search, SearchError

ANSWER_RULES = (
    "Quyida internetdan qidiruv natijalari bor. QOIDALAR:\n"
    "- Faqat shu natijalarga tayan. Raqam, narx, versiya, sanani faqat natijadan ol.\n"
    "- Faktdan keyin manba raqamini yoz: [1], [2].\n"
    "- Natijalarda javob bo'lmasa yoki ular bir-biriga zid bo'lsa, taxmin qilma: ochiq "
    "'Bilmayman' yoki 'Aniq ma'lumot topilmadi' de.\n"
    "- (eski) belgili manba eskirgan bo'lishi mumkin, buni hisobga ol.\n"
    "- Havolalarni o'zing yozma, manbalar ro'yxatini tizim qo'shadi."
)


def gather(query, k=SEARCH_RESULTS):
    """(natijalar, xato_matni). Xato bo'lsa natijalar bo'sh."""
    try:
        return sfilter.rank(search(query, n=20), k=k), None
    except SearchError as e:
        return [], str(e)


def context_block(results, query):
    lines = [f"Qidiruv so'rovi: {query}"]
    for i, r in enumerate(results, 1):
        tags = ", ".join(filter(None, [r.get("date"), "rasmiy" if r.get("official") else "",
                                       "eski" if r.get("stale") else ""]))
        lines.append(f"[{i}] {r['title']} ({r['domain']}{', ' + tags if tags else ''})\n    {r['content'][:500]}")
    return ANSWER_RULES + "\n\n" + "\n".join(lines)


def sources_block(results):
    if not results:
        return ""
    return "\n\nManbalar:\n" + "\n".join(
        f"{i}. {r['title'] or r['domain']} - {r['url']}" for i, r in enumerate(results, 1))
