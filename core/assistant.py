# Egasi bilan suhbat (bot va chat.py): kerak bo'lsa qidiruv -> javob -> tanqidchi -> paket tekshiruvi -> manbalar.
import time

from config import MODEL_MAIN, MODEL_FAST
from core import router, verifier
from core.llm import chat, TEMP_CHAT
from search import pipeline

NO_SEARCH_NOTE = ("Internetdan qidirib bo'lmadi. Agar savol yangi yoki o'zgaruvchan ma'lumot haqida bo'lsa "
                  "va aniq bilmasang, taxmin qilma - 'Bilmayman, internetdan tekshira olmadim' de.")


def _critic_on():
    try:
        return verifier.critic_enabled()
    except Exception:
        return True  # sozlamani o'qib bo'lmasa - standart: yoqilgan


def respond(system, history, q, force_query=None, log=print, trading=False, route=None):
    """(javob, meta). force_query - /qidir buyrug'i yoki egasi "Ha, qidir" bosgan (router chetlab o'tiladi).
    route - oldindan hisoblangan router.decide() natijasi (masalan egasi "Yo'q" bosgan: search=False).
    trading - /trading rejimi: SMC/risk bilim prompt'i va oxirida (kod qo'shadigan) eslatma."""
    meta = {"search": False, "query": "", "why": "", "results": [], "error": None}
    if trading:
        from modules.trading.knowledge import TRADING_PROMPT
        system = system + "\n\n" + TRADING_PROMPT
    if force_query:
        meta.update(search=True, query=force_query, why="/qidir")
    else:
        d = route or router.decide(q)
        meta.update(search=d["search"], query=d["query"], why=d["why"])

    if meta["search"]:
        results, err = pipeline.gather(meta["query"])
        meta["results"], meta["error"] = results, err
        if results:
            system = system + "\n\n" + pipeline.context_block(results, meta["query"])
        else:
            system = system + "\n\n" + NO_SEARCH_NOTE
        log(f"[qidiruv] {meta['query']!r}: {len(results)} natija ({meta['why']})" + (f"; xato: {err.splitlines()[0]}" if err else ""))

    messages = [{"role": "system", "content": system}] + history + [{"role": "user", "content": q}]

    def generate(msgs):
        try:
            return ("".join(chat(msgs, model=MODEL_MAIN, temperature=TEMP_CHAT)) or "").strip()
        except Exception:
            return ("".join(chat(msgs, model=MODEL_FAST, temperature=TEMP_CHAT)) or "").strip()  # yiqilsa - chaqiruvchi ushlaydi

    answer = generate(messages)

    # Tanqidchi: faqat uzun/aniq ma'lumotli javoblarda; jiddiy xatoda BIR marta qayta yozadi
    if _critic_on() and verifier.should_review(q, answer, bool(meta["results"])):
        draft = answer
        t0 = time.time()
        sources = pipeline.context_block(meta["results"], meta["query"]) if meta["results"] else ""
        answer, cmeta = verifier.review(
            q, answer, sources, log=log,
            regen=lambda feedback: generate(messages + [{"role": "assistant", "content": draft},
                                                        {"role": "user", "content": feedback}]))
        meta["critic"] = cmeta
        log(f"[tanqid] {time.time() - t0:.1f}s; qayta yozildi={cmeta['rewritten']}; "
            f"tuzatildi={cmeta['fix_applied']}; sabab={cmeta['reasons']}")

    answer, rep = verifier.check(answer)
    meta["verify"] = rep
    if meta["results"]:
        answer += pipeline.sources_block(meta["results"])
    elif meta["search"] and meta["error"]:
        answer += "\n\n⚠️ Qidiruv ishlamadi: " + meta["error"].splitlines()[0] + \
                  "\n(SearXNG yo'riqnomasi: /qidiruv-holat)"
    if trading:
        from modules.trading.knowledge import with_disclaimer
        answer = with_disclaimer(answer)
    return answer, meta
