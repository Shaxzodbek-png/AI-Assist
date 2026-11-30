# Userbot: Radiuz Shahzodbekning akkauntida suhbatni o'zi yuritadi.
# Ishga tushirish (radiuz papkasidan): python -m userbot.main
#
# Suhbat har doim bir xil: model tabiiy gaplashadi, maqsadni bilib oladi, hech narsa va'da qilmaydi.
# Darajalar faqat egasiga QACHON qaytishni belgilaydi:
#   green  - maqsad aniq va muhim bo'lsa (yoki ~7 almashinuvdan keyin) bitta qisqa hisobot.
#   yellow - aniq javob kerak (vaqt/pul/ha-yo'q/va'da): odamga "ko'rib aytaman", egasiga hisobot +
#            variantlar, egasining javobi kutiladi (botda hisobotga reply -> outbox -> shu yerdan yuboriladi).
#   red    - kalit so'z yoki o'ta shaxsiy: odamga hech narsa yozilmaydi, egasiga darhol xabar.
# AI ekani shaxsiy savolda va "AI misan?" da shablon bilan ochiq aytiladi.
# Tanimagan odam yozishi bilan egasidan "Bu odam kim?" so'raladi (tugma yoki reply bilan ko'rsatma);
# javob contacts.relation / contacts.note ga yoziladi va keyingi javoblarda prompt'ga qo'shiladi.
# Maqsad aniq bo'lganda hisobotda Radiuzning o'z takliflari ham bo'ladi.
#
# XAVFSIZLIK: USERBOT_MODE=test bo'lsa faqat TEST_USER_IDS dagilarga yoziladi,
# qolganlar faqat konsolga chiqadi. send_as_owner() buni qayta tekshiradi.
#
# TODO: qo'ng'iroqlar (kiruvchi qo'ng'iroqqa avto-javob) hozircha yo'q.

import asyncio
import json
import random
import re
import time

import requests
from telethon import TelegramClient, events

from config import (TG_API_ID, TG_API_HASH, TELEGRAM_TOKEN, OWNER_ID, MODEL_MAIN, MODEL_FAST,
                    USERBOT_SESSION, USERBOT_DELAY, OWNER_ACTIVE_WINDOW, CONTACT_RESET,
                    USERBOT_MODE, TEST_USER_IDS, SOFT_REPORT_TURNS, LEARN_FROM_OWNER, require_data_dir)
from core import logfile, commitments, router, verifier
from search import pipeline
from core.retention import combine as rate_message
from core.guest import (classify, is_very_personal, needs_decision, find_amount, is_refusal,
                        normalize, TEMPLATES)
from core.llm import chat, TEMP_CHAT
from core.prompts import TURN_ANALYZE_PROMPT, REPLY_PROMPT, ANALYZE_PROMPT
from memory import db
from userbot import control, store, style, guard

TELEGRAM_SERVICE_ID = 777000
OUTBOX_POLL = 3  # soniya
PART_DELAY = (1, 3)  # bo'lingan xabarlar orasida kutish, soniya
LLM_MODELS = (MODEL_MAIN, MODEL_MAIN, MODEL_FAST)  # 1 urinish + 1 qayta + tez model

client = None       # run() da yaratiladi
_pending = {}       # chat_id -> [matnlar], kutish davomida yig'iladi
_busy = set()       # hozir javob tayyorlanayotgan chatlar: bir chatda bir vaqtda faqat bitta ishlov
_owner_last = {}    # chat_id -> egasi o'zi oxirgi marta yozgan vaqt
_self_sent = set()  # (chat_id, matn) - Radiuz yuborgan xabarlar, "egasi yozdi" deb sanalmaydi
_last_in = {}       # chat_id -> (oxirgi kiruvchi matn, vaqt): egasining javobidan o'rganish uchun
LEARN_WINDOW = 30 * 60  # egasi shu vaqt ichida javob bersa, (odam xabari -> egasi javobi) namuna bo'ladi
LEARN_MAX_LEN = 300
LEARN_SKIP = {"stop", "test", "pauza", "davom"}  # sinov/buyruq so'zlari namuna emas


RULE_RE = re.compile(r"(yo'q de|ha de|rozi bo'l|rad et|berma|ber\b|de\b|deb ayt|ayt)", re.I)


def note_has_rule(note):
    """Ko'rsatmada qaror haqida qoida bormi ("pul so'rasa yo'q de"). Oddiy "Xotinim" - yo'q."""
    if not note:
        return False
    n = normalize(note).lower()
    return needs_decision(n) or bool(RULE_RE.search(n))


pronoun = store.pronoun  # oila/do'st - 'sen', qolganlar - 'siz', ko'rsatma ustun


# ---------- yordamchilar ----------

def allowed(chat_id):
    return USERBOT_MODE == "hammaga" or chat_id in TEST_USER_IDS


def log(tag, person, text, result):
    logfile.write(f"[{time.strftime('%H:%M:%S')}] {tag:<7} {person}: {text!r} -> {result}")


def red_reason(text):
    kw = control.find_keyword(text)
    if kw:
        return f"kalit so'z: {kw}"
    if is_very_personal(text):
        return "o'ta shaxsiy"
    w = guard.sensitive_word(text)
    if w:
        return f"muhim shaxsiy: {w}"
    return None


def notify_owner(text, buttons=None):
    """Bot orqali egasiga yozadi, xabar id sini qaytaradi. buttons: [(matn, callback_data), ...]"""
    data = {"chat_id": OWNER_ID, "text": text[:4000]}
    if buttons:
        data["reply_markup"] = json.dumps(
            {"inline_keyboard": [[{"text": t, "callback_data": d}] for t, d in buttons]})
    try:
        r = requests.post(f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage",
                          data=data, timeout=15)
        return r.json().get("result", {}).get("message_id")
    except (requests.RequestException, ValueError) as e:
        print("Bildirishnoma yuborilmadi:", e)
        return None


def _parse_json(raw):
    m = re.search(r"\{.*\}", raw, re.S)
    return json.loads(m.group(0) if m else raw)


def who(c):
    uname = f" @{c['username']}" if c.get("username") else ""
    rel = f", {c['relation']}" if c.get("relation") else ""
    return f"{c.get('name') or 'begona'}{uname} (id {c['id']}{rel})"


def owner_active(chat_id):
    return time.time() - _owner_last.get(chat_id, 0) < OWNER_ACTIVE_WINDOW


# ---------- model ----------

def build_context(c):
    name = c.get("name") or "noma'lum"
    rel = c.get("relation") or "noma'lum (tanimagan odam)"
    parts = [f"Suhbatdosh: {name}. Shahzodbek bilan munosabati: {rel}."]
    pr = pronoun(c)
    if pr == "sen":
        parts.append("Yaqin odam: iliqroq va erkinroq yoz. Unga 'sen' deb murojaat qil.")
    else:
        parts.append("Unga 'siz' deb hurmat bilan murojaat qil.")
    last = next((h["content"] for h in reversed(c["history"]) if h["role"] == "user"), "")
    ex = style.pick_examples(pr, last)
    if ex:
        parts.append(
            "Shahzodbekning haqiqiy yozish uslubi (shunday qisqa va og'zaki yoz):\n"
            + "\n".join(f"Odam: {q}\nShahzodbek: {a}\n" for q, a in ex)
            + "\nNamunalar faqat uslub uchun. Ulardagi hech qanday voqeani, joyni yoki holatni "
              "faktga aylantirma, Shahzodbek haqida bilmagan narsani to'qima.")
    if c.get("note"):
        parts.append(f"SHAHZODBEKNING SHU ODAM HAQIDAGI KO'RSATMASI (qat'iy amal qil): {c['note']}")
    if c["status"] == "javob kutilmoqda":
        parts.append("DIQQAT: shu odamning savoli bo'yicha Shahzodbekning javobi kutilmoqda.")
    parts.append(f"Almashinuvlar soni: {c.get('turns') or 0}.")
    facts = db.list_facts()
    if facts:
        parts.append("Shahzodbek haqida faktlar (faqat uslub va kontekst uchun; manzil, ish, oila, "
                     "rejalar kabi shaxsiy narsalarni suhbatdoshga aytma):\n"
                     + "\n".join(f"- {t}" for _, t in facts))
    # Tuzatishlardan o'rganish: egasi tanlagan/tahrirlagan/o'zi yozgan javoblar (style_examples dan alohida)
    query = f"{last} {c.get('purpose') or ''}"
    ex = store.similar_examples(query, c.get("relation"), pr)
    if ex:
        lines = []
        for e in ex:
            odam = f" Odam: \"{e['guest_text']}\"." if e.get("guest_text") else ""
            taklif = f" Radiuz taklifi: \"{e['proposed'][0]}\"." if e.get("proposed") and e["source"] != "tanlandi" else ""
            lines.append(f"- Holat: {e['situation']}.{odam}{taklif} -> Shahzodbek yozdi: \"{e['reply']}\" ({e['source']})")
        parts.append("Shahzodbek o'xshash holatlarda shunday javob bergan (tahrirlandi/o'zim - uning tuzatishi, "
                     "shunga ko'proq moslash):\n" + "\n".join(lines)
                     + "\nBu namunalar yondashuv va uslub uchun. Ulardagi summa, sana, va'da va ismlarni "
                       "boshqa odamga ko'chirma.")
    return "\n\n".join(parts)


def llm_json(system, history):
    """Ollama'dan JSON oladi: xato bo'lsa bir marta qayta urinadi, keyin MODEL_FAST.
    Qaytaradi: (dict, model, soniya). Hammasi yiqilsa RuntimeError."""
    errors = []
    for model in LLM_MODELS:
        t0 = time.time()
        try:
            raw = "".join(chat([{"role": "system", "content": system}] + history,
                               model=model, fmt="json"))
            return _parse_json(raw), model, time.time() - t0
        except Exception as e:
            errors.append(f"{model}: {e}")
            logfile.write(f"  LLM xatosi ({model}, {time.time() - t0:.1f}s): {e}")
    raise RuntimeError(" | ".join(errors))


GUEST_SEARCH_NOTE = ("\nBu begona bilan suhbat: faktik savolga Shahzodbek uslubida qisqa (1-2 gap) va aniq "
                     "javob ber, [1] belgilarini yozma. Natijalarda javob yo'q bo'lsa 'bilmayman' de.")
GUEST_NO_SEARCH = ("Odam faktik savol berdi, lekin internetdan tekshirib bo'lmadi. Aniq bilmasang "
                   "taxmin qilma, qisqa 'bilmayman' de.")
UNKNOWN_RE = re.compile(r"(bilmayman|topilmadi|aniq emas|aniq aytolmayman)", re.I)


async def web_context(text):
    """Begonaning umumiy faktik savoli uchun qidiruv. (prompt qo'shimchasi, natijalar, jurnal matni)."""
    d = await asyncio.to_thread(router.decide, text, "guest")
    if not d["search"]:
        return "", [], ""
    results, err = await asyncio.to_thread(pipeline.gather, d["query"])
    if results:
        return pipeline.context_block(results, d["query"]) + GUEST_SEARCH_NOTE, results, \
            f"qidiruv {d['query']!r}: {len(results)} natija"
    return GUEST_NO_SEARCH, [], f"qidiruv {d['query']!r} ishlamadi"


MAX_SENTENCES = 2   # odam telefonda shunday yozadi: ko'pi bilan 2 gap
CLEAN_PREFIX_RE = re.compile(r"^\s*(shahzodbek|shah|men|javob|radiuz)\s*:\s*", re.I)


def clean_reply(text):
    """Model javobidan ortiqchasini olib tashlaydi: tirnoq, "Shahzodbek:" boshlanishi, ko'p qator."""
    t = (text or "").strip()
    t = CLEAN_PREFIX_RE.sub("", t)
    lines = [ln.strip() for ln in t.splitlines() if ln.strip()]
    t = " ".join(lines[:2]).strip().strip('"“”«»').strip()
    sents = re.split(r"(?<=[.!?])\s+", t)
    return " ".join(sents[:MAX_SENTENCES]).strip()


def llm_text(system, history):
    """Oddiy matnli javob (suhbat temperaturasi). Xato bo'lsa bir marta qayta, keyin MODEL_FAST."""
    errors = []
    for model in LLM_MODELS:
        try:
            out = "".join(chat([{"role": "system", "content": system}] + history,
                               model=model, temperature=TEMP_CHAT))
            if out.strip():
                return out
            errors.append(f"{model}: bo'sh javob")
        except Exception as e:
            errors.append(f"{model}: {e}")
            logfile.write(f"  LLM xatosi ({model}): {e}")
    raise RuntimeError(" | ".join(errors))


def converse(c, extra=""):
    """Ikki qadam: 1) tahlil (JSON, aniq), 2) odamga javob (oddiy matn, jonli).
    O'ta shaxsiy mavzuda javob yozilmaydi (reply bo'sh, sensitive=True).
    _regen(izoh) - javobni izoh bilan qayta yozdirish (himoya da'vo topsa)."""
    t0 = time.time()
    ctx = build_context(c) + ("\n\n" + extra if extra else "")
    last = next((h["content"] for h in reversed(c["history"]) if h["role"] == "user"), "")
    if guard.smalltalk_kind(last) and not guard.decision_kind(last) and not guard.sensitive_word(last):
        # Salom-alik, "qayerdasan", "nima qilyapsan": tahlil shart emas, javob ikki baravar tezroq
        d, model = {"maqsad_aniq": False, "maqsad": "salomlashish/suhbat", "shoshilinchlik": "past",
                    "muhimlik": "0"}, MODEL_MAIN
    else:
        d, model, _ = llm_json(TURN_ANALYZE_PROMPT + "\n\n" + ctx, c["history"])
    a = {
        "_model": model,
        "reply": "",
        "needs_owner": bool(d.get("aniq_javob_kerak")),
        "topic": str(d.get("mavzu") or "").strip(),
        "amount": str(d.get("summa") or "").strip(),
        "clear": bool(d.get("maqsad_aniq")),
        "purpose": str(d.get("maqsad") or "noaniq").strip(),
        "urgency": d.get("shoshilinchlik") if d.get("shoshilinchlik") in store.URGENCY else "o'rta",
        "important": bool(d.get("muhim")),
        "sensitive": bool(d.get("shaxsiy_muhim")),
        "sensitive_why": str(d.get("shaxsiy_sabab") or "").strip(),
        "opinion": str(d.get("fikr") or "").strip(),
        "variants": _list(d.get("variantlar")),
        "tips": _list(d.get("takliflar")),
        "rating": d.get("muhimlik"),
    }
    hint = ""
    if a["needs_owner"]:
        hint = (f"\n\nDIQQAT: odam aniq javob kutyapti ({a['topic'] or 'qaror'}). O'zing hal qilma: "
                "rozi ham bo'lma, rad ham etma, neytral qisqa gap yoz.")

    def regen(feedback=""):
        system = REPLY_PROMPT + "\n\n" + ctx + hint
        if feedback:
            system += f"\n\nOLDINGI VARIANTINGDA XATO BOR: {feedback}. Shuni tuzatib, boshqacha yoz."
        return clean_reply(llm_text(system, c["history"]))

    if not a["sensitive"]:
        a["reply"] = regen()
    a["_regen"] = regen
    a["_secs"] = time.time() - t0
    return a


def _list(v):
    if isinstance(v, str):
        v = [v]
    return [str(x).strip() for x in (v or []) if str(x).strip()][:3]


def red_advice(c):
    system = ANALYZE_PROMPT + "\n\nMaqsad_aniq = true deb hisobla. Odamga javob yuborilmaydi."
    system += "\n\n" + build_context(c)
    d, model, secs = llm_json(system, c["history"])
    return {
        "_model": model, "_secs": secs,
        "purpose": str(d.get("maqsad") or "noaniq").strip(),
        "urgency": d.get("shoshilinchlik") if d.get("shoshilinchlik") in store.URGENCY else "yuqori",
        "opinion": str(d.get("fikr") or "").strip(),
        "variants": _list(d.get("variantlar")),
        "tips": _list(d.get("takliflar")),
    }


# ---------- hisobot ----------

def build_report(c, a, level, text, reply, reason=None, topic=None, amount=None, why=None, ref=None):
    icon = {"red": "🔴", "yellow": "🟡", "green": "🟢"}[level]
    if level != "green" or a["urgency"] == "yuqori":
        icon = "⚠️ " + icon
    title = {"red": "Darhol: odamga javob yozilmadi",
             "yellow": "Aniq javobingiz kerak",
             "green": "Qisqa hisobot"}[level]
    lines = [f"{icon} {title}" + (f" ({reason})" if reason else ""),
             f"Kim: {who(c)}",
             f"Maqsad: {a['purpose']}"]
    if topic:
        lines.append(f"Mavzu: {topic}")
    if amount:
        lines.append(f"Summa: {amount}")
    lines += [f"Shoshilinchlik: {a['urgency']}",
              f"Oxirgi xabar{f' ({ref})' if ref else ''}: {text}"]
    if why:
        lines.append(f"Nega sizga keldi: {why}")
    if reply:
        lines.append(f"Men yozdim: {reply}")
    lines += ["", f"Fikrim: {a['opinion'] or '-'}"]
    if a.get("tips"):
        lines.append("Takliflarim:")
        lines += [f"• {t}" for t in a["tips"]]
    if a["variants"]:
        lines.append("Variantlar:")
        lines += [f"{i}. {v}" for i, v in enumerate(a["variants"], 1)]
    lines += ["", "Javob: shu xabarga reply qilib raqam (1/2/3) yoki o'z matningizni yozing."]
    return "\n".join(lines)


async def send_report(c, a, level, text, reply, reason=None, **extra):
    msg_id = await asyncio.to_thread(notify_owner, build_report(c, a, level, text, reply, reason, **extra))
    if msg_id:
        store.add_report(msg_id, c["id"], a["variants"], a["purpose"],
                         guest_text=text, level=level, topic=extra.get("topic"))
        store.set_last_notice(c["id"], c.get("name"), msg_id)  # botda "unga yoz ..." shu odamga ketadi


# ---------- yuborish ----------

async def send_as_owner(chat_id, text):
    if not allowed(chat_id) or control.is_paused():  # oxirgi himoya chizig'i
        logfile.write(f"BLOKLANDI: id {chat_id} ga yuborilmadi (test rejimi yoki pauza)")
        return False
    _self_sent.add((chat_id, text))
    await client.send_message(chat_id, text)
    store.add_history(chat_id, "assistant", text)
    return store.log_message(chat_id, "assistant", text, store.last_rating(chat_id))  # g id (truthy)


async def check_commitment(contact_id, contact_name, text, ref):
    """Shahzodbek nomidagi xabardan va'da/vazifa topilsa, botda tasdiq so'raydi (fonda)."""
    try:
        cand = await asyncio.to_thread(commitments.detect, text)
        if cand:
            cid = await asyncio.to_thread(commitments.propose, cand, contact_id, contact_name,
                                          ref, text, notify_owner)
            logfile.write(f"[va'da] {ref} {contact_name}: {cand['text']} -> "
                          f"{'tasdiq so`raldi #' + str(cid) if cid else 'takror, so`ralmadi'}")
    except Exception as e:
        logfile.write(f"[va'da] {ref} xato: {e}")


async def send_parts(chat_id, parts):
    """1-3 ta xabarni orasida 1-3 soniya kutib yuboradi. Oxirgi yuborilgan g id (yoki False)."""
    sent = False
    for i, p in enumerate(parts):
        if i:
            await asyncio.sleep(random.uniform(*PART_DELAY))
            if control.is_paused() or owner_active(chat_id):
                break
        sent = await send_as_owner(chat_id, p) or sent
    return sent


# ---------- "Bu odam kim?" ----------

async def ask_relation(c, text):
    """Tanimagan odam yozishi bilan egasidan so'raydi. Tugma yoki reply bilan erkin ko'rsatma."""
    store.update_contact(c["id"], relation_asked=1)
    buttons = [(r, f"rel:{c['id']}:{r}") for r in store.RELATIONS]
    msg_id = await asyncio.to_thread(
        notify_owner,
        f"❓ Bu odam kim?\n{who(c)}\nXabari: {text}\n\n"
        "Tugmani bosing yoki shu xabarga reply qilib yozing, masalan:\n"
        "\"akam Anvar, samimiy gapir, pul so'rasa yo'q de\"",
        buttons,
    )
    if msg_id:
        store.add_report(msg_id, c["id"], [], text, kind="relation")
        store.set_last_notice(c["id"], c.get("name"), msg_id)


# ---------- asosiy oqim ----------

async def chat_worker(chat_id, sender):
    """Bitta chat uchun navbat: javob tayyorlanayotganda kelgan xabarlar kutadi va keyin birga
    ko'riladi. Avval har bir xabar alohida jarayon ochardi: javoblar ustma-ust va takror ketardi."""
    try:
        while _pending.get(chat_id):
            await process(chat_id, sender)
    except Exception as e:
        logfile.write(f"[ishchi] {chat_id} xato: {e}")
    finally:
        _busy.discard(chat_id)


def new_messages_waiting(chat_id):
    """Model ishlayotganda odam yana yozdimi. Unda eski javob yuborilmaydi, hammasiga birga javob beriladi."""
    return bool(_pending.get(chat_id))


async def process(chat_id, sender):
    await asyncio.sleep(random.uniform(*USERBOT_DELAY))
    text = "\n".join(_pending.pop(chat_id, []))
    if not text:
        return
    name = " ".join(filter(None, [getattr(sender, "first_name", None),
                                  getattr(sender, "last_name", None)])) or None
    c = store.ensure_contact(chat_id, name, getattr(sender, "username", None))
    person = who(c)
    if control.is_paused() or owner_active(chat_id):
        log("-", person, text, "javob yo'q (pauza yoki siz yozyapsiz)")
        return

    if c["status"] != "yangi" and time.time() - (c["updated_at"] or 0) > CONTACT_RESET:
        store.reset_contact(chat_id)
    store.add_history(chat_id, "user", text)
    c = store.get_contact(chat_id)
    store.update_contact(chat_id, turns=(c.get("turns") or 0) + 1,
                         status="aniqlanmoqda" if c["status"] == "yangi" else c["status"])
    c = store.get_contact(chat_id)
    if not c.get("relation") and not c.get("note") and not c.get("relation_asked"):
        await ask_relation(c, text)

    # RED: odamga hech narsa yozilmaydi, egasiga darhol
    reason = red_reason(text)
    if reason:
        ref = f"g{store.log_message(chat_id, 'user', text, 1)}"  # red - har doim muhim
        try:
            a = await asyncio.to_thread(red_advice, c)
            timing = f"[{a['_model']}, {a['_secs']:.1f}s]"
        except Exception as e:
            a = {"purpose": "noaniq", "urgency": "yuqori", "opinion": f"(tahlil ishlamadi: {e})",
                 "variants": [], "tips": []}
            timing = "[model ishlamadi]"
        store.update_contact(chat_id, status="javob kutilmoqda", purpose=a["purpose"],
                             urgency=a["urgency"], reported=1)
        await send_report(c, a, "red", text, None, reason, ref=ref)
        log("RED", person, text, f"odamga yozilmadi; sizga darhol yuborildi ({reason}) {ref} {timing}")
        return

    try:
        extra, web_results, web_log = await web_context(text)
    except Exception as e:  # qidiruv xatosi suhbatni to'xtatmasin
        extra, web_results, web_log = GUEST_NO_SEARCH, [], f"qidiruv xatosi: {e}"
    try:
        a = await asyncio.to_thread(converse, c, extra)
    except Exception as e:
        # Odamga xato matni yuborilmaydi, faqat egasiga. Baho noma'lum: kod topmasa 'maybe'.
        ref = f"g{store.log_message(chat_id, 'user', text, rate_message(text, None))}"
        msg_id = await asyncio.to_thread(
            notify_owner, f"⚠️ Model ishlamadi, odamga hech narsa yozilmadi.\nKim: {person}\n"
                          f"Xabar ({ref}): {text}\nXato: {e}\n\nJavob: shu xabarga reply qiling.")
        if msg_id:
            store.add_report(msg_id, chat_id, [], "model ishlamadi", guest_text=text)
            store.set_last_notice(chat_id, c.get("name"), msg_id)
        log("XATO", person, text, f"odamga yozilmadi; {e}")
        return
    timing = f"[{a['_model']}, {a['_secs']:.1f}s]"
    if new_messages_waiting(chat_id):
        log("-", person, text, f"javob yuborilmadi: odam yana yozdi, hammasiga birga javob beraman {timing}")
        return
    rating = rate_message(text, a["rating"])
    ref = f"g{store.log_message(chat_id, 'user', text, rating)}"

    # Model o'ta shaxsiy/nozik mavzu deb topdi: odamga yozilmaydi, egasiga darhol + takliflar
    if a.get("sensitive") and not guard.smalltalk_kind(text):
        reason = "muhim shaxsiy" + (f": {a['sensitive_why']}" if a.get("sensitive_why") else "")
        store.update_contact(chat_id, status="javob kutilmoqda", purpose=a["purpose"],
                             urgency=a["urgency"], reported=1)
        await send_report(c, {**a, "urgency": "yuqori"}, "red", text, None, reason, ref=ref)
        log("RED", person, text, f"odamga yozilmadi; sizga yuborildi ({reason}) {ref} {timing}")
        return

    # Qaror kerakmi - KOD hal qiladi (pul, uchrashuv/vaqt, ha/yo'q, va'da). Oddiy gap ("Aloo", "qayerdasiz?")
    # va faktik savol (router qidirdi: "dollar kursi?") - qaror emas, kutish javobi berilmaydi.
    has_note = note_has_rule(c.get("note"))
    searched = web_log.startswith("qidiruv")
    pr = pronoun(c)
    recent = guard.recent_replies(c["history"])
    small = guard.smalltalk_kind(text)
    dkind = None if (small or searched) else guard.decision_kind(text)
    if not dkind and not small and not searched and c.get("decision"):
        dkind = c["decision"]  # odam maqsadni aniqlash savolimizga javob beryapti
    model_flag = a["needs_owner"] and not small and not searched
    refused = is_refusal(a["reply"]) and not has_note
    decision = bool(dkind) or model_flag
    amount = a["amount"] or find_amount(text)
    topic = a["topic"] or guard.TOPIC_BY_KIND.get(dkind) or text[:40]
    cfields = {}            # kontaktga yoziladigan hisoblagichlar (aniqlash savollari, kutish javoblari)
    clarifying = hold_out = False
    clarify_n = c.get("clarify") or 0

    # Javob tanlash. Halollik shablonlari majburiy.
    cat = classify(text)
    if cat == "ai_savol":
        reply, how = TEMPLATES["ai_savol"], "AI shablon"
    elif cat == "shaxsiy":
        reply, how = TEMPLATES["shaxsiy"], "shaxsiy shablon"
    elif dkind and not has_note:
        # Pul/uchrashuv: avval maqsadni 1-2 tabiiy savol bilan aniqlash, keyin kutish javobi + hisobot
        # (faqat birinchi kutish javobidan oldin: hisobot ketgandan keyin qayta so'roq qilinmaydi)
        if dkind in guard.CLARIFY_KINDS and not (c.get("holds") or 0) and clarify_n < guard.MAX_CLARIFY \
                and (clarify_n == 0 or not a["clear"]):
            q = guard.clarify_question(dkind, pr, a["reply"], recent, has_amount=bool(amount))
            if q:
                reply, how, clarifying = q, "aniqlash savoli", True
                cfields.update(clarify=clarify_n + 1, decision=dkind)
        if not clarifying:
            hold = guard.pick_hold(style.holds(), c.get("last_hold"), c.get("holds") or 0, recent)
            if hold:
                reply, how = hold, "kutish javobi"
                cfields.update(holds=(c.get("holds") or 0) + 1, last_hold=hold, decision=None)
            else:  # suhbatda 2 ta kutish javobi ishlatilgan: odamga yozilmaydi, egasiga xabar
                reply, how, hold_out = "", "kutish limiti", True
                cfields.update(decision=None)
    else:
        # Model javobi: rad javob, Shahzodbek holati haqidagi da'vo, va'da, takror - neytral savolga almashadi
        raw = "" if refused else a["reply"]
        reply, why_s = guard.sanitize(raw, small, pr, recent, allow_promise=has_note and decision)
        if why_s and raw and a.get("_regen"):
            # Tayyor qolip robotdek eshitiladi: avval modelning o'ziga bir marta tuzattiramiz
            try:
                raw2 = await asyncio.to_thread(a["_regen"], guard.feedback(why_s))
                reply2, why2 = guard.sanitize(raw2, small, pr, recent, allow_promise=has_note and decision)
                if not why2 and not is_refusal(raw2):
                    reply, why_s = reply2, ""
                    a["reply"] = raw2
                    logfile.write(f"  qayta yozildi ({why_s}): {raw!r} -> {raw2!r}")
            except Exception as e:
                logfile.write(f"  qayta yozish xatosi: {e}")
        if refused:
            how = "neytral (model rad etmoqchi edi)"
        elif why_s:
            how = f"neytral ({why_s})"
        else:
            how = "ko'rsatma bo'yicha" if decision and has_note else "model"
        if not reply:
            reply, how = "", "takror, yozilmadi"

    # To'qilgan paket/kutubxona nomi bo'lsa begonaga yubormaymiz
    if how == "model" and reply:
        _, vrep = await asyncio.to_thread(verifier.check, reply)
        if vrep["missing"] or vrep["soft_missing"]:
            web_log += f"; to'qilgan nom: {vrep['missing'] or vrep['soft_missing']}"
            reply, how = "buni aniq bilmayman", "tekshiruv: bilmayman"

    # Uslub: shablonlar faqat formatlanadi, qolgani bo'linadi/qisqartiriladi
    if not reply:
        parts = []
    elif how in ("AI shablon", "shaxsiy shablon"):
        parts = style.style_template(reply)
    else:
        parts = style.style_reply(reply)
    # Qidiruvga tayangan javob: bitta manba havolasi (uslubsiz, alohida xabar)
    if web_results and how == "model" and parts and not UNKNOWN_RE.search(" ".join(parts)):
        parts.append(f"manba: {web_results[0]['url']}")
    reply = " | ".join(parts)

    # Model ishlagan paytda pauza yoki egasi yozgan bo'lishi mumkin
    if control.is_paused() or owner_active(chat_id):
        log("-", person, text, f"javob yo'q (pauza yoki siz yozyapsiz) {timing}")
        return
    if new_messages_waiting(chat_id) and how not in ("AI shablon", "shaxsiy shablon"):
        log("-", person, text, f"javob yuborilmadi: odam yana yozdi, hammasiga birga javob beraman {timing}")
        return
    sent = await send_parts(chat_id, parts)
    # Radiuzning oddiy javoblari ham va'da uchun tekshiriladi (kutish gaplari va shablonlar - yo'q)
    if sent and how in ("model", "ko'rsatma bo'yicha"):
        asyncio.create_task(check_commitment(chat_id, c.get("name"), " ".join(parts), f"g{sent}"))

    fields = {"purpose": a["purpose"], "urgency": a["urgency"]} if a["clear"] else {}
    fields.update(cfields)
    if clarifying:
        level = "green"
        store.update_contact(chat_id, **fields)
        result = f"bildirishnoma hali yo'q: maqsad aniqlanmoqda ({dkind}, savol {fields['clarify']}/{guard.MAX_CLARIFY})"
    elif hold_out:
        level = "yellow"
        store.update_contact(chat_id, status="javob kutilmoqda", **fields)
        msg_id = await asyncio.to_thread(
            notify_owner, f"🟡 {person} yana yozdi. Kutish javoblari tugadi ({guard.MAX_HOLDS}/{guard.MAX_HOLDS}), "
                          f"odamga yozilmadi.\nXabar ({ref}): {text}\n\nJavob: shu xabarga reply qiling.")
        if msg_id:
            store.add_report(msg_id, chat_id, [], "kutish limiti", guest_text=text, level="yellow", topic=topic)
            store.set_last_notice(chat_id, c.get("name"), msg_id)
        result = "kutish limiti: odamga yozilmadi, sizga xabar yuborildi"
    elif decision:
        level = "yellow"
        key = normalize(f"{topic} {amount}").lower().strip()
        if key in c["topics"]:
            if fields:
                store.update_contact(chat_id, **fields)
            result = f"bildirishnoma yo'q: shu mavzu allaqachon yuborilgan ({key})"
        else:
            why = ", ".join(filter(None, [f"kod: {dkind}" if dkind else "",
                                          "model" if a["needs_owner"] else "",
                                          "model rad etmoqchi edi" if refused else ""]))
            a = {**a, "purpose": a["purpose"] if a["clear"] else topic}
            store.update_contact(chat_id, status="javob kutilmoqda", reported=1,
                                 topics=c["topics"] + [key], **fields)
            await send_report(c, a, "yellow", text, reply if sent else None,
                              topic=topic, amount=amount, why=why, ref=ref)
            result = f"bildirishnoma yuborildi: {key} ({why})"
    elif not c.get("reported") and ((a["clear"] and a["important"]) or c["turns"] >= SOFT_REPORT_TURNS):
        level = "green"
        store.update_contact(chat_id, status="yetkazildi", reported=1, **fields)
        await send_report(c, a, "green", text, reply if sent else None, ref=ref)
        result = "qisqa hisobot yuborildi"
    else:
        level = "green"
        if fields:
            store.update_contact(chat_id, **fields)
        if c.get("reported"):
            result = "bildirishnoma yo'q: oddiy xabar, hisobot avval yuborilgan"
        elif not a["clear"]:
            result = "bildirishnoma yo'q: maqsad hali aniq emas"
        else:
            result = "bildirishnoma yo'q: maqsad aniq, lekin muhim emas"
    sent_txt = f"yozdim ({how}): {reply!r}" if sent else "odamga yozilmadi"
    web = f"; {web_log}" if web_log else ""
    log(level.upper(), person, text, f"{sent_txt}; {result}; {ref} muhimlik={rating}{web} {timing}")


async def outbox_loop():
    """Egasi botda tanlagan javoblarni uning nomidan yuboradi."""
    while True:
        await asyncio.sleep(OUTBOX_POLL)
        if control.is_paused():
            continue
        for item in store.outbox_pending():
            cid = item["contact_id"]
            try:
                gid = await send_as_owner(cid, item["text"])
                if gid:
                    store.update_contact(cid, status="yetkazildi")
                    log("OWNER", f"id {cid}", item["text"], "sizning javobingiz yuborildi")
                    c = store.get_contact(cid) or {}
                    asyncio.create_task(check_commitment(cid, c.get("name"), item["text"], f"g{gid}"))
                else:
                    await asyncio.to_thread(notify_owner, f"⚠️ id {cid} ga yuborilmadi (test rejimi).")
            except Exception as e:
                await asyncio.to_thread(notify_owner, f"⚠️ Javob yuborilmadi (id {cid}): {e}")
            store.outbox_done(item["id"])


# ---------- Telegram hodisalari ----------

async def learn_from_owner(event):
    """Egasi o'zi yozgan javob: (odamning oxirgi xabari -> egasi javobi) namuna sifatida saqlanadi.
    Keyin o'xshash holatda Radiuz shu javoblarga qarab yozadi. Faqat odam bilan shaxsiy chat,
    30 daqiqa ichidagi javob, qisqa matn, maxfiy ma'lumotsiz."""
    try:
        text = (event.raw_text or "").strip()
        last = _last_in.get(event.chat_id)
        if not text or len(text) > LEARN_MAX_LEN or not last or time.time() - last[1] > LEARN_WINDOW:
            return
        if db.is_secret(text) or db.is_secret(last[0]) or text.startswith("/") \
                or text.lower().strip(" .!") in LEARN_SKIP:
            return
        chat_obj = await event.get_chat()
        if getattr(chat_obj, "bot", False) or getattr(chat_obj, "is_self", False):
            return
        c = store.get_contact(event.chat_id) or {}
        eid = store.add_example("egasi o'zi javob berdi", text, "kuzatuv", guest_text=last[0],
                                contact_id=event.chat_id, relation=c.get("relation"),
                                pronoun_=store.pronoun(c) if c else None)
        if eid:
            logfile.write(f"[o'rganish] {event.chat_id}: {last[0][:60]!r} -> {text[:60]!r}")
    except Exception as e:
        logfile.write(f"[o'rganish] xato: {e}")


async def on_outgoing(event):
    if not event.is_private:
        return
    key = (event.chat_id, event.raw_text)
    if key in _self_sent:
        _self_sent.discard(key)
        return
    _owner_last[event.chat_id] = time.time()
    if LEARN_FROM_OWNER and event.raw_text:
        asyncio.create_task(learn_from_owner(event))
    # Qo'lda yozgan xabaringiz: faqat va'da topilsa parcha saqlanadi (xabarning o'zi yozilmaydi)
    if event.raw_text and commitments.has_hint(event.raw_text):
        chat = await event.get_chat()
        if getattr(chat, "bot", False):
            return
        name = "o'zim (Saqlangan xabarlar)" if getattr(chat, "is_self", False) else \
            " ".join(filter(None, [getattr(chat, "first_name", None), getattr(chat, "last_name", None)])) or None
        asyncio.create_task(check_commitment(event.chat_id, name, event.raw_text,
                                             f"tg:{event.chat_id}:{event.id}"))


async def on_incoming(event):
    if not event.is_private or not event.raw_text:
        return
    sender = await event.get_sender()
    if sender is None or getattr(sender, "bot", False) or getattr(sender, "is_self", False):
        return
    if event.chat_id in (TELEGRAM_SERVICE_ID, OWNER_ID):
        return
    _last_in[event.chat_id] = (event.raw_text.strip(), time.time())  # egasi javob bersa - namuna
    tmp = {"id": event.chat_id, "name": getattr(sender, "first_name", None),
           "username": getattr(sender, "username", None)}
    if not allowed(event.chat_id):
        log("TEST", who(tmp), event.raw_text, "ro'yxatda yo'q, faqat konsol")
        return
    if control.is_paused():
        log("PAUZA", who(tmp), event.raw_text, "javob yo'q")
        return
    if owner_active(event.chat_id):
        log("-", who(tmp), event.raw_text, "siz yozyapsiz, aralashmayman")
        return

    _pending.setdefault(event.chat_id, []).append(event.raw_text.strip())
    if event.chat_id not in _busy:  # ketma-ket xabarlar bitta javobga birlashadi
        _busy.add(event.chat_id)
        asyncio.create_task(chat_worker(event.chat_id, sender))


def run():
    require_data_dir()
    if not TG_API_ID or not TG_API_HASH:
        raise SystemExit(".env da TG_API_ID va TG_API_HASH to'ldirilmagan.")
    if not TELEGRAM_TOKEN or not OWNER_ID:
        raise SystemExit(".env da TELEGRAM_TOKEN va OWNER_TELEGRAM_ID to'ldirilmagan.")
    if USERBOT_MODE not in ("test", "hammaga"):
        raise SystemExit("USERBOT_MODE faqat 'test' yoki 'hammaga' bo'lishi mumkin.")
    global client
    client = TelegramClient(USERBOT_SESSION, TG_API_ID, TG_API_HASH)
    client.add_event_handler(on_outgoing, events.NewMessage(outgoing=True))
    client.add_event_handler(on_incoming, events.NewMessage(incoming=True))
    client.start()
    client.loop.create_task(outbox_loop())
    if USERBOT_MODE == "test":
        print(f"TEST rejimi: faqat {sorted(TEST_USER_IDS) or 'hech kim'} ga javob beraman.")
    else:
        print("DIQQAT: 'hammaga' rejimi, barcha shaxsiy chatlarga javob beraman.")
    print("Radiuz userbot ishga tushdi. To'xtatish: Ctrl+C", flush=True)
    client.run_until_disconnected()


if __name__ == "__main__":
    run()
