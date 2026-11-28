# Telegram bot: egasi bilan suhbat, buyruqlar, hisobotlarga javob, fon vazifalar.
import datetime
import json
import re
import threading
import time
import telebot
from telebot.types import InlineKeyboardMarkup, InlineKeyboardButton
from config import (TELEGRAM_TOKEN, OWNER_ID, PURGE_HOUR, REVIEW_HOUR, SEARCH_CONFIRM, SEND_CONTEXT_WINDOW,
                    require_data_dir)
from core import logfile, retention, commitments, observe, assistant, verifier, router, owner_cmd
from search import searx
from modules.documents import analyze as docs
from modules.trading import chart, robot, risk, knowledge as trading
from core.prompts import SYSTEM_PROMPT
from memory import db
from core.guest import handle_guest, normalize
from userbot import control
from userbot import store as ustore


bot = telebot.TeleBot(TELEGRAM_TOKEN)
history = db.recent_messages(20)


def build_system():
    facts = db.list_facts()
    if not facts:
        return SYSTEM_PROMPT
    lines = "\n".join("- " + t for _, t in facts)
    return SYSTEM_PROMPT + "\n\nShahzodbek haqida ma'lum faktlar:\n" + lines


def send_long(chat_id, text, reply_markup=None):
    """Uzun matnni 4000 belgidan bo'lib yuboradi. Yuborilgan xabar id lari ro'yxati."""
    text = text.replace("**", "")
    parts = [text[i:i + 4000] for i in range(0, len(text), 4000)] or [""]
    return [bot.send_message(chat_id, p, reply_markup=reply_markup if n == len(parts) - 1 else None).message_id
            for n, p in enumerate(parts)]


# "Xotinim", "akam", "oshnam" kabi so'zlardan munosabatni aniqlash
RELATION_WORDS = {
    "oila": ["oila", "xotin", "rafiqa", "turmush o'rtog", "er", "ona", "oyi", "ota", "dada", "aka",
             "uka", "opa", "singil", "o'g'il", "qiz", "buvi", "bobo", "amaki", "tog'a", "xola",
             "amma", "jiyan", "kuyov", "kelin", "qaynona", "qaynota", "qaynog'a", "qaynsingil"],
    "do'st": ["do'st", "dost", "oshna", "jo'ra", "sinfdosh", "kursdosh", "qo'shni"],
    "hamkasb": ["hamkasb", "ishdosh", "boshliq", "boshlig'", "xo'jayin", "mijoz", "sherik", "hamkor"],
    "begona": ["begona", "notanish", "tanimayman"],
}
_SUFFIX = r"(m|im|i|si|miz|imiz|ingiz|ng|ing|lar|larim|larimiz)?"


def detect_relation(text):
    """('oila', 'xotin') kabi qaytaradi yoki (None, None)."""
    t = normalize(text).lower()
    for rel in ustore.RELATIONS:
        if re.search(rf"\b{re.escape(rel)}\b", t):
            return rel, None
    for rel, words in RELATION_WORDS.items():
        for w in words:
            if re.search(rf"\b{re.escape(w)}{_SUFFIX}\b", t):
                return rel, (w if w != rel else None)
    return None, None


def answer_contact(m, rep, q):
    """Egasi hisobotga reply qildi: variant raqami yoki o'z matni -> userbot yuboradi.
    "Bu odam kim?" xabariga reply - odamga yuborilmaydi, ko'rsatma sifatida saqlanadi."""
    if rep.get("kind") == "relation":
        rel, detail = detect_relation(q)
        fields = {"note": q}
        if rel:
            fields["relation"] = rel
        ustore.update_contact(rep["contact_id"], **fields)
        if rel:
            msg = f"Saqlandi: {rel}" + (f" ({detail})" if detail else "")
        else:
            msg = "Saqlandi: ko'rsatma (munosabat aniqlanmadi, tugmadan tanlashingiz mumkin)"
        print(f"[bot] id {rep['contact_id']}: {msg} | {q!r}", flush=True)
        bot.reply_to(m, msg)
        return
    variants = rep["variants"]
    if q.isdigit():
        n = int(q)
        if not 1 <= n <= len(variants):
            bot.reply_to(m, "Bunday variant yo'q. Raqam yoki o'z matningizni yozing.")
            return
        text, kind, proposed = variants[n - 1], "tanlandi", [variants[n - 1]]
    else:
        # Variantga o'xshash (so'zlarning >=50% mos) - tahrirlangan, aks holda o'zingiz yozgansiz
        best = max(variants, key=lambda v: ustore.jaccard(q, v), default=None)
        if best and ustore.jaccard(q, best) >= 0.5:
            text, kind, proposed = q, "tahrirlandi", [best]
        else:
            text, kind, proposed = q, "o'zim", variants
    ustore.outbox_add(rep["contact_id"], text)
    c = ustore.get_contact(rep["contact_id"]) or {}
    eid = ustore.add_example(rep["situation"], text, kind, guest_text=rep.get("guest_text"),
                             contact_id=rep["contact_id"], relation=c.get("relation"),
                             pronoun_=ustore.pronoun(c), level=rep.get("level"),
                             topic=rep.get("topic"), proposed=proposed)
    note = " Userbot pauzada, /davom dan keyin ketadi." if control.is_paused() else ""
    learned = f"\n📚 Namuna #{eid} ({kind})" if eid else ""
    bot.reply_to(m, f"Yuboriladi: {text}{note}{learned}")


@bot.callback_query_handler(func=lambda cq: (cq.data or "").startswith("rel:"))
def on_relation(cq):
    """Userbot so'ragan "Bu odam kim?" tugmasi: javob contacts.relation ga yoziladi."""
    if cq.from_user.id != OWNER_ID:
        bot.answer_callback_query(cq.id)
        return
    _, cid, rel = cq.data.split(":", 2)
    try:
        ustore.update_contact(int(cid), relation=rel)
    except ValueError:
        bot.answer_callback_query(cq.id, "Xato tanlov.")
        return
    bot.answer_callback_query(cq.id, f"Saqlandi: {rel}")
    bot.edit_message_text(f"{cq.message.text}\n\n✅ {rel}", cq.message.chat.id, cq.message.message_id)


# ---------- muddatli saqlash: ko'rik, tozalash, fon vazifalar ----------

def _kb(rows):
    kb = InlineKeyboardMarkup()
    for row in rows:
        kb.row(*[InlineKeyboardButton(t, callback_data=d) for t, d in row])
    return kb


def send_next_review():
    """Navbatdagi "maybe" xabarni ko'rsatadi. Qolmagan bo'lsa False."""
    nxt = retention.next_maybe()
    if not nxt:
        bot.send_message(OWNER_ID, "✅ Shubhali xabarlar qolmadi.")
        return False
    src, mid = nxt
    bot.send_message(OWNER_ID, retention.describe(src, mid), reply_markup=_kb([[
        ("💾 Saqlash", f"rv:save:{src}:{mid}"),
        ("🗑 O'chirish", f"rv:del:{src}:{mid}"),
        ("⏳ Keyinroq", f"rv:later:{src}:{mid}")]]))
    return True


@bot.callback_query_handler(func=lambda cq: (cq.data or "").startswith("rv:"))
def on_review(cq):
    if cq.from_user.id != OWNER_ID:
        bot.answer_callback_query(cq.id)
        return
    _, action, src, mid = cq.data.split(":")
    result = retention.decide(src, int(mid), action)
    bot.answer_callback_query(cq.id, result)
    bot.edit_message_text(f"{cq.message.text}\n\n✅ {result}", cq.message.chat.id, cq.message.message_id)
    logfile.write(f"[ko'rik] {src}{mid}: {result}", name="bot")
    send_next_review()


@bot.callback_query_handler(func=lambda cq: (cq.data or "").startswith("tz:"))
def on_purge_confirm(cq):
    if cq.from_user.id != OWNER_ID:
        bot.answer_callback_query(cq.id)
        return
    if cq.data == "tz:ha":
        counts = retention.purge()
        text = "🧹 Tozalandi:\n" + _counts_text(counts)
        logfile.write(f"[tozalash qo'lda] {counts}", name="bot")
    else:
        text = "Bekor qilindi, hech narsa o'chirilmadi."
    bot.answer_callback_query(cq.id)
    bot.edit_message_text(text, cq.message.chat.id, cq.message.message_id)


def _counts_text(counts):
    names = {"begona_xabarlar": "begona xabarlari", "bot_xabarlar": "bot suhbati xabarlari",
             "hisobotlar": "eski hisobotlar", "outbox": "yuborilgan javoblar navbati",
             "kontakt_tarixi": "kontakt tarixi (kontekst)", "loglar": "log fayllar",
             "hujjatlar": "hujjatlar (saqlanmaganlari)"}
    return "\n".join(f"- {names[k]}: {v}" for k, v in counts.items() if k in names) + \
        f"\n({counts['_cutoff']} dan eski, muhim va shubhali xabarlar tegilmaydi)"


def handle_retention_command(m, q):
    """/muhim, /xotira, /tozala-hozir. Bajarilgan bo'lsa True."""
    if q == "/xotira":
        bot.reply_to(m, retention.stats())
        return True
    if q == "/tozala-hozir":
        counts = retention.purge(dry_run=True)
        if not any(v for k, v in counts.items() if k != "_cutoff"):
            bot.reply_to(m, f"O'chiradigan narsa yo'q ({counts['_cutoff']} dan eski oddiy xabar yo'q).")
            return True
        bot.reply_to(m, "Shular o'chiriladi (qaytarib bo'lmaydi):\n" + _counts_text(counts),
                     reply_markup=_kb([[("✅ Ha, o'chir", "tz:ha"), ("❌ Yo'q", "tz:yoq")]]))
        return True
    if q == "/muhim" or q.startswith("/muhim "):
        arg = q[len("/muhim"):].strip()
        if not arg:
            rows = store_recent()
            bot.reply_to(m, "Oxirgi xabarlar (saqlash: /muhim g12):\n" + rows if rows else "Xabarlar yo'q.")
            return True
        ref = retention.parse_ref(arg)
        if not ref:
            bot.reply_to(m, "Format: /muhim g123 (begona yozishmasi) yoki /muhim b45 (bot suhbati)")
        elif retention.save_important(*ref):
            bot.reply_to(m, f"💾 {arg} muhimlarga saqlandi, hech qachon avto-o'chmaydi.")
        else:
            bot.reply_to(m, f"{arg} topilmadi (o'chirilgan bo'lishi mumkin).")
        return True
    return False


def store_recent():
    def mark(r):
        return "💾" if r["important"] else ("🤔" if r["maybe"] else "")
    lines = ["Begonalar bilan:"]
    for r in ustore.recent_guest_messages(8):
        who = (r["name"] or "begona") if r["role"] == "user" else "Radiuz"
        lines.append(f"g{r['id']} {mark(r)} {who}: {r['text'][:60]}")
    lines.append("Bot suhbati:")
    for r in db.recent_rows(5):
        who = "siz" if r["role"] == "user" else "Radiuz"
        lines.append(f"b{r['id']} {mark(r)} {who}: {r['content'][:60]}")
    return "\n".join(lines)


# ---------- va'dalar daftari ----------

def send_with_buttons(text, buttons):
    """core.commitments.propose uchun: egasiga tugmali xabar, message_id qaytaradi."""
    return bot.send_message(OWNER_ID, text, reply_markup=_kb([[b] for b in buttons])).message_id


def bot_check_commitment(text, ref):
    try:
        cand = commitments.detect(text)
        if cand:
            commitments.propose(cand, None, None, ref, text, send_with_buttons)
            logfile.write(f"[va'da] {ref}: {cand['text']}", name="bot")
    except Exception as e:
        logfile.write(f"[va'da] {ref} xato: {e}", name="bot")


@bot.callback_query_handler(func=lambda cq: (cq.data or "").startswith("cm:"))
def on_commitment(cq):
    if cq.from_user.id != OWNER_ID:
        bot.answer_callback_query(cq.id)
        return
    _, action, cid = cq.data.split(":")
    cid = int(cid)
    if action == "yes":
        nid = commitments.confirm(cid)
        result = f"Saqlandi (#{nid}). Eslataman." if nid else "Topilmadi (muddati o'tgan)."
    elif action == "no":
        commitments.reject(cid)
        result = "Saqlanmadi."
    else:
        msg = bot.send_message(OWNER_ID, "📅 Yangi sanani shu xabarga reply qilib yozing "
                                         "(masalan: 5-dekabr, ertaga, dushanba soat 15, oy oxiri). "
                                         "Keyin yana tasdiqlash so'rayman.")
        ustore.kv_set(f"cmdate:{msg.message_id}", cid)
        bot.answer_callback_query(cq.id)
        return
    bot.answer_callback_query(cq.id, result)
    bot.edit_message_text(f"{cq.message.text}\n\n✅ {result}", cq.message.chat.id, cq.message.message_id)


def handle_commitment_command(m, q):
    """/rejalar, /bajarildi n, /kechiktir n <sana>, /ochir n. Bajarilgan bo'lsa True."""
    if q == "/rejalar":
        bot.reply_to(m, commitments.pending_text())
        return True
    for cmd, status, done in (("/bajarildi", "bajarildi", "✅ Bajarildi"),
                              ("/ochir", "o'chirildi", "🗑 O'chirildi")):
        if q == cmd or q.startswith(cmd + " "):
            arg = q[len(cmd):].strip()
            if not arg.isdigit():
                bot.reply_to(m, f"Format: {cmd} 3 (raqam /rejalar da)")
                return True
            c = commitments.set_status(int(arg), status)
            bot.reply_to(m, f"{done}: {c['text']}" if c else f"#{arg} topilmadi.")
            return True
    if q == "/kechiktir" or q.startswith("/kechiktir "):
        parts = q.split(maxsplit=2)
        if len(parts) < 3 or not parts[1].isdigit():
            bot.reply_to(m, "Format: /kechiktir 3 5-dekabr (yoki: ertaga, dushanba soat 15)")
            return True
        ok, msg = commitments.postpone(int(parts[1]), parts[2])
        bot.reply_to(m, ("✅ " if ok else "⚠️ ") + msg)
        return True
    return False


# ---------- tuzatishlardan o'rganish: namunalar va yakshanba kuzatuvlari ----------

OBSERVE_WEEKDAY, OBSERVE_HOUR = 6, 19   # yakshanba 19:00


def observe_due_key(now):
    """Oxirgi o'tgan "yakshanba 19:00" sanasi (bot o'chiq bo'lsa keyingi ishga tushishda bajariladi)."""
    days_back = (now.weekday() - OBSERVE_WEEKDAY) % 7
    sunday = now.date() - datetime.timedelta(days=days_back)
    if days_back == 0 and now.hour < OBSERVE_HOUR:
        sunday -= datetime.timedelta(days=7)
    return sunday.isoformat()


def send_observations():
    obs, why = observe.generate()
    logfile.write(f"[kuzatuv] {len(obs)} ta; {why}", name="bot")
    if not obs:
        return
    bot.send_message(OWNER_ID, f"🔍 Haftalik kuzatuvlar ({why}). Tasdiqlaganlaringiz faktlarga yoziladi, "
                               "javob bermasangiz yozilmaydi.")
    for oid, (text, evidence) in zip(observe.save_pending(obs), obs):
        bot.send_message(OWNER_ID, f"• {text}" + (f"\nDalil: {evidence}" if evidence else ""),
                         reply_markup=_kb([[("✅ Faktlarga qo'sh", f"ob:yes:{oid}"), ("❌ Yo'q", f"ob:no:{oid}")]]))


@bot.callback_query_handler(func=lambda cq: (cq.data or "").startswith("ob:"))
def on_observation(cq):
    if cq.from_user.id != OWNER_ID:
        bot.answer_callback_query(cq.id)
        return
    _, action, oid = cq.data.split(":")
    if action == "yes":
        ok, result = observe.accept(int(oid))
    else:
        observe.reject(int(oid))
        ok, result = False, "Yozilmadi."
    bot.answer_callback_query(cq.id, result)
    bot.edit_message_text(f"{cq.message.text}\n\n{'✅' if ok else '❌'} {result}",
                          cq.message.chat.id, cq.message.message_id)


def handle_learning_command(m, q):
    """/namunalar, /namuna-ochir n. Bajarilgan bo'lsa True."""
    if q == "/namunalar":
        rows = ustore.list_examples(10)
        if not rows:
            bot.reply_to(m, "Namunalar yo'q. Hisobotga reply qilib javob berganingizda yig'iladi.")
            return True
        lines = [f"#{r['id']} [{r['source']}] {r.get('relation') or '-'}: "
                 f"\"{(r.get('guest_text') or r['situation'] or '')[:50]}\" -> \"{r['reply'][:60]}\"" for r in rows]
        bot.reply_to(m, "📚 Oxirgi namunalar:\n" + "\n".join(lines) + "\n\nO'chirish: /namuna-ochir n")
        return True
    if q == "/namuna-ochir" or q.startswith("/namuna-ochir "):
        arg = q[len("/namuna-ochir"):].strip()
        if not arg.isdigit():
            bot.reply_to(m, "Format: /namuna-ochir 5")
        elif ustore.delete_example(int(arg)):
            bot.reply_to(m, f"#{arg} o'chirildi, Radiuz undan o'rganmaydi.")
        else:
            bot.reply_to(m, f"#{arg} topilmadi.")
        return True
    return False


# ---------- C3: hujjat va rasm tahlili (faqat egasi) ----------

DOC_LOCK = threading.Lock()  # GPU bitta: hujjatlar navbat bilan


def _progress(chat_id, message_id):
    """Kutish xabarini yangilaydi (Telegram cheklovi uchun 2.5 soniyada bir martadan ko'p emas)."""
    last = [0.0]

    def update(text, force=False):
        if force or time.time() - last[0] >= 2.5:
            last[0] = time.time()
            try:
                bot.edit_message_text(text, chat_id, message_id)
            except Exception:
                pass  # matn o'zgarmagan yoki xabar o'chirilgan
    return update


def _send_doc_result(res, name):
    markup = None
    if res["more"]:
        markup = _kb([[(f"▶️ Yana {min(res['more'], docs.OCR_BATCH)} sahifa", f"doc:more:{res['doc_id']}"),
                       ("⏹ Yetarli", f"doc:stop:{res['doc_id']}")]])
    tail = (f"\n\n📄 Hujjat #{res['doc_id']} faol: savollaringizni yozing (yoki shu xabarga reply)."
            f"\n/hujjat-saqla {res['doc_id']} - doimiy saqlash (aks holda 3 oydan keyin o'chadi)")
    if res["more"]:
        tail += f"\n⚠️ Yana {res['more']} ta skaner sahifa o'qilmadi. Davom ettiraymi?"
    for mid in send_long(OWNER_ID, f"📄 {name}\n\n{res['summary']}{tail}", reply_markup=markup):
        ustore.kv_set(f"docmsg:{mid}", res["doc_id"])


def _run_doc_job(chat_id, title, job):
    """Uzun ishni alohida oqimda bajaradi: kutish xabari, progress, natija, xato."""
    wait = bot.send_message(chat_id, f"⏳ {title}")
    progress = _progress(chat_id, wait.message_id)

    def worker():
        with DOC_LOCK:
            try:
                job(progress)
                progress("✅ Tayyor", force=True)
            except (docs.DocError, robot.RobotError) as e:
                progress(f"⚠️ {e}", force=True)
            except Exception as e:
                logfile.write(f"[hujjat] xato: {e}", name="bot")
                progress(f"⚠️ Xato: {e}", force=True)
    threading.Thread(target=worker, daemon=True).start()


@bot.message_handler(content_types=["document", "photo"])
def on_file(m):
    if m.from_user.id != OWNER_ID:
        return  # begonalarning fayllari yuklab olinmaydi va o'qilmaydi
    if m.photo:
        f, name = m.photo[-1], "rasm.jpg"  # eng katta o'lcham
    else:
        f, name = m.document, m.document.file_name or "fayl"
    kind = "code" if robot.lang_of(name) else docs.ex.kind_of(name)
    if not kind:
        bot.reply_to(m, "Bu turni o'qiy olmayman. Qabul qilinadi: PDF, DOCX, PPTX, XLSX, CSV, TXT, JPG/PNG, "
                        "robot kodi (.py, .mq4, .mq5, .mqh).")
        return
    limit = robot.MAX_CODE_BYTES if kind == "code" else docs.MAX_BYTES
    if (f.file_size or 0) > limit:
        bot.reply_to(m, f"Fayl juda katta ({f.file_size / 1048576:.2f} MB, chegara {limit / 1048576:g} MB).")
        return
    caption = m.caption or ""

    def job(progress):
        path = docs.inbox_path(name)
        keep_file = False
        try:
            progress("⬇️ yuklab olyapman...")
            with open(path, "wb") as out:
                out.write(bot.download_file(bot.get_file(f.file_id).file_path))
            if kind == "image":
                # Bitta yo'l: grafik -> trading tahlili, aks holda -> oddiy rasm tahlili (C3)
                b64 = docs.image_b64(path)
                progress("🖼 rasm turini aniqlayapman (gemma3)...")
                text = None
                if chart.is_chart(b64):
                    progress("📈 grafik: SMC tahlili (gemma3)...")
                    text = chart.analyze(b64, caption)
                if text is None:  # grafik emas (yoki model grafik emas dedi)
                    progress("🖼 rasmni ko'ryapman (gemma3)...")
                    text = docs.analyze_image(path, caption, b64=b64)
                send_long(OWNER_ID, text)
            elif kind == "code":
                send_long(OWNER_ID, robot.review(path, name, progress, log=lambda s: logfile.write(s, name="bot")))
            else:
                progress("📄 o'qiyapman...")
                res = docs.analyze_file(path, name, progress, log=lambda s: logfile.write(s, name="bot"))
                keep_file = bool(res["more"])  # OCR davomi uchun 24 soatgacha
                _send_doc_result(res, name)
                if caption:
                    send_long(OWNER_ID, docs.answer(res["doc_id"], caption))
        finally:
            if not keep_file:
                docs.remove_file(path)  # tahlildan keyin darhol o'chiriladi
    _run_doc_job(m.chat.id, f"{name}: o'qiyapman...", job)


@bot.callback_query_handler(func=lambda cq: (cq.data or "").startswith("doc:"))
def on_doc_more(cq):
    if cq.from_user.id != OWNER_ID:
        bot.answer_callback_query(cq.id)
        return
    _, action, doc_id = cq.data.split(":")
    doc_id = int(doc_id)
    bot.answer_callback_query(cq.id)
    bot.edit_message_reply_markup(cq.message.chat.id, cq.message.message_id, reply_markup=None)
    if action == "stop":
        docs.stop_ocr(doc_id)
        bot.send_message(OWNER_ID, f"⏹ Hujjat #{doc_id}: qolgan sahifalar o'qilmaydi, fayl o'chirildi.")
        return
    d = docs.get_doc(doc_id)
    _run_doc_job(OWNER_ID, f"{d['name'] if d else doc_id}: davom etyapman...",
                 lambda progress: _send_doc_result(
                     docs.continue_ocr(doc_id, progress, log=lambda s: logfile.write(s, name="bot")),
                     d["name"] if d else str(doc_id)))


def answer_doc_question(m, doc_id, q):
    docs.set_active(doc_id)
    _run_doc_job(m.chat.id, "hujjatdan qidiryapman...",
                 lambda progress: send_long(OWNER_ID, docs.answer(doc_id, q, log=lambda s: logfile.write(s, name="bot"))))


def handle_doc_command(m, q):
    """/hujjatlar, /hujjat n, /hujjat-yop, /hujjat-saqla n, /hujjat-ochir n. Bajarilgan bo'lsa True."""
    if q == "/hujjatlar":
        rows = docs.list_docs()
        act = docs.active_doc()
        lines = [f"{'▶️' if r['id'] == act else '•'} #{r['id']} {r['name']} ({r['kind']}"
                 f"{', ' + str(r['pages']) + ' sahifa' if r['pages'] else ''})"
                 f"{' 💾 doimiy' if r['keep'] else ''} - {time.strftime('%Y-%m-%d', time.localtime(r['created_at']))}"
                 for r in rows]
        bot.reply_to(m, ("📚 Hujjatlar:\n" + "\n".join(lines) +
                         "\n\n/hujjat n - faol qilish, /hujjat-saqla n, /hujjat-ochir n") if rows else "Hujjatlar yo'q.")
        return True
    if q == "/hujjat-yop":
        docs.close_active()
        bot.reply_to(m, "Faol hujjat yopildi, savollar oddiy suhbatga ketadi.")
        return True
    for cmd in ("/hujjat-saqla", "/hujjat-ochir", "/hujjat"):
        if q == cmd or q.startswith(cmd + " "):
            arg = q[len(cmd):].strip()
            if not arg.isdigit():
                bot.reply_to(m, f"Format: {cmd} 3 (raqam /hujjatlar da)")
                return True
            n = int(arg)
            if cmd == "/hujjat-saqla":
                ok, msg = docs.keep_doc(n), f"💾 #{n} doimiy saqlanadi (avto-o'chmaydi)."
            elif cmd == "/hujjat-ochir":
                ok, msg = docs.delete_doc(n), f"🗑 #{n} va uning matni o'chirildi."
                if ok and docs.active_doc() is None:
                    docs.close_active()
            else:
                ok = docs.get_doc(n) is not None
                if ok:
                    docs.set_active(n)
                msg = f"▶️ #{n} faol: savollaringizni yozing."
            bot.reply_to(m, msg if ok else f"#{n} topilmadi.")
            return True
    return False


def tanqid_command(arg):
    """/tanqid on|off - holat DATA_DIR dagi bazada saqlanadi."""
    if arg in ("on", "off"):
        verifier.set_critic(arg == "on")
    elif arg:
        return "Format: /tanqid on | /tanqid off"
    on = verifier.critic_enabled()
    return (f"Tanqidchi: {'yoqilgan' if on else 'o`chirilgan'}. "
            "Faqat uzun yoki aniq ma'lumotli javoblarda ishlaydi (kod, buyruq, raqam, hujjat, trading, hacking).")


# ---------- tugma bilan tasdiqlanadigan amallar (odamga yuborish, qidiruv) ----------

def _pending_put(kind, data):
    key = f"{kind}{time.time_ns() % 10**12}"
    ustore.kv_set(f"pend:{key}", json.dumps(data, ensure_ascii=False))
    return key


def _pending_pop(key):
    """Bir marta ishlatiladi: ikkinchi bosishda None."""
    raw = ustore.kv_get(f"pend:{key}")
    if raw is None:
        return None
    ustore.kv_del(f"pend:{key}")
    return json.loads(raw)


def ask_send(chat_id, notice, text, explicit, q):
    name = notice.get("name") or f"id {notice['contact_id']}"
    key = _pending_put("s", {"cid": notice["contact_id"], "name": name, "text": text, "q": q,
                             "explicit": explicit, "ts": notice["ts"]})
    yes, no = ("✅ Ha", "❌ Yo'q") if explicit else ("✅ Ha, yubor", "❌ Yo'q, oddiy chat")
    bot.send_message(chat_id, f"📤 {name} ga yuboraymi:\n«{text}»",
                     reply_markup=_kb([[(yes, f"snd:yes:{key}"), (no, f"snd:no:{key}")]]))


def try_send_command(chat_id, q):
    """Egasining "unga yoz ..." buyrug'i yoki bildirishnomadan keyingi javob shaklidagi xabari.
    True - xabar shu yerda tugadi (tasdiq so'raldi). Tugma bosilmaguncha hech narsa yuborilmaydi.
    Bunday xabar qidiruv, tanqidchi va va'da ajratuvchiga bormaydi."""
    text = owner_cmd.parse_send(q)
    notice = ustore.last_notice(SEND_CONTEXT_WINDOW)
    if text is not None:
        if not notice:
            bot.send_message(chat_id, "Kimga yuborishni bilmayman: oxirgi 30 daqiqada hech kim haqida bildirishnoma "
                                      "kelmagan. Hisobot xabariga reply qilib yozing, o'sha odamga ketadi.")
            return True
        ask_send(chat_id, notice, text, True, q)
        return True
    # Buyruq so'zisiz: bildirishnomadan keyin, savol bo'lmasa - bir marta so'raladi
    if notice and not owner_cmd.is_question(q) and ustore.kv_get("implicit_skip") != str(notice["ts"]):
        ask_send(chat_id, notice, q, False, q)
        return True
    return False


@bot.callback_query_handler(func=lambda cq: (cq.data or "").startswith("snd:"))
def on_send(cq):
    if cq.from_user.id != OWNER_ID:
        bot.answer_callback_query(cq.id)
        return
    _, action, key = cq.data.split(":", 2)
    d = _pending_pop(key)
    bot.answer_callback_query(cq.id)
    if not d:
        bot.edit_message_text(f"{cq.message.text}\n\n(allaqachon bajarilgan)", cq.message.chat.id, cq.message.message_id)
        return
    if not d["explicit"]:
        ustore.kv_set("implicit_skip", d["ts"])  # shu bildirishnoma uchun boshqa so'ralmaydi
    if action == "yes":
        ustore.outbox_add(d["cid"], d["text"])   # aynan shu matn, uslub qatlamisiz
        note = " Userbot pauzada, /davom dan keyin ketadi." if control.is_paused() else ""
        result = f"✅ Yuboriladi: {d['text']}{note}"
        logfile.write(f"[yuborish] id {d['cid']}: {d['text']!r}", name="bot")
    elif d["explicit"]:
        result = "❌ Bekor qilindi, hech narsa yuborilmadi."
    else:
        result = "💬 Yuborilmadi, oddiy chat sifatida javob beraman."
    bot.edit_message_text(f"{cq.message.text}\n\n{result}", cq.message.chat.id, cq.message.message_id)
    if action == "no" and not d["explicit"]:
        owner_chat(cq.message.chat.id, d["q"])


@bot.callback_query_handler(func=lambda cq: (cq.data or "").startswith("srch:"))
def on_search_confirm(cq):
    if cq.from_user.id != OWNER_ID:
        bot.answer_callback_query(cq.id)
        return
    _, action, key = cq.data.split(":", 2)
    d = _pending_pop(key)
    bot.answer_callback_query(cq.id)
    if not d:
        bot.edit_message_text(f"{cq.message.text}\n\n(allaqachon bajarilgan)", cq.message.chat.id, cq.message.message_id)
        return
    yes = action == "yes"
    bot.edit_message_text(f"{cq.message.text}\n\n{'✅ Qidiryapman' if yes else '❌ Qidiruvsiz javob beraman'}",
                          cq.message.chat.id, cq.message.message_id)
    if yes:
        owner_chat(cq.message.chat.id, d["q"], force_query=d["query"])
    else:
        owner_chat(cq.message.chat.id, d["q"], route={"search": False, "query": "", "why": "egasi qidiruvni rad etdi"})


def owner_chat(chat_id, q, force_query=None, route=None):
    """Egasi bilan oddiy suhbat. Avtomatik qidiruv kerak bo'lsa (SEARCH_CONFIRM) avval tugma bilan so'raladi."""
    global history
    bot.send_chat_action(chat_id, "typing")
    log = lambda s: logfile.write(s, name="bot")  # noqa: E731
    try:
        if force_query is None and route is None:
            route = router.decide(q)
            if route["search"] and SEARCH_CONFIRM:
                key = _pending_put("q", {"q": q, "query": route["query"]})
                log(f"[qidiruv] so'raldi: {route['query']!r} ({route['why']})")
                bot.send_message(chat_id, f"🔎 Internetdan qidiraymi: «{route['query']}»?",
                                 reply_markup=_kb([[("✅ Ha, qidir", f"srch:yes:{key}"), ("❌ Yo'q", f"srch:no:{key}")]]))
                return
        answer, _meta = assistant.respond(build_system(), history, q, force_query, log=log,
                                          trading=trading.is_on(), route=route)
    except Exception as e:
        bot.send_message(chat_id, f"⚠️ Model ishlamadi: {e}")
        return
    history.append({"role": "user", "content": q})
    bid = db.save_message("user", q)
    # Botga yozganingizdagi va'da/vazifa (fonda, javobni kechiktirmaydi). Yuborish buyruqlari bu yerga kelmaydi.
    if commitments.has_hint(q):
        threading.Thread(target=bot_check_commitment, args=(q, f"b{bid}" if bid else "bot"),
                         daemon=True).start()
    history.append({"role": "assistant", "content": answer})
    db.save_message("assistant", answer)
    history = history[-20:]
    send_long(chat_id, answer or "(bo'sh javob)")


def scheduler_loop():
    """Har daqiqa: kunlik tozalash (PURGE_HOUR), oy oxiri ko'rigi (REVIEW_HOUR), bot xabarlarini baholash."""
    first = True
    if not ustore.kv_get("review_month"):  # birinchi ishga tushish: o'tgan oylar uchun ko'rik boshlanmasin
        ustore.kv_set("review_month", retention.month_add(retention.current_month(), -1))
    if not ustore.kv_get("observe_sunday"):  # birinchi kuzatuv - keyingi yakshanba
        ustore.kv_set("observe_sunday", observe_due_key(datetime.datetime.now()))
    while True:
        try:
            now = datetime.datetime.now()
            today, month = now.strftime("%Y-%m-%d"), now.strftime("%Y-%m")
            if ustore.kv_get("purge_day") != today and (first or now.hour >= PURGE_HOUR):
                counts = retention.purge()
                ustore.kv_set("purge_day", today)
                logfile.write(f"[tozalash] {counts}", name="bot")
            # Ko'rik: oyning oxirgi kuni REVIEW_HOUR dan keyin; bot o'chiq bo'lgan bo'lsa keyingi oy boshida
            due = month if retention.is_last_day_of_month(now) and now.hour >= REVIEW_HOUR \
                else retention.month_add(month, -1)
            if (ustore.kv_get("review_month") or "") < due:
                ustore.kv_set("review_month", due)
                if retention.next_maybe():
                    bot.send_message(OWNER_ID, "🗓 Oy oxiri ko'rigi: shubhali xabarlarni bittalab ko'rsataman. "
                                               "Javob bermasangiz hech narsa o'chmaydi.")
                    send_next_review()
            # Va'dalar: soatiga bir marta eslatmalar va eskirgan takliflarni tozalash
            hour_key = now.strftime("%Y-%m-%d %H")
            if ustore.kv_get("remind_hour") != hour_key:
                ustore.kv_set("remind_hour", hour_key)
                commitments.expire_candidates()
                merged = commitments.merge_duplicates()
                if merged:
                    logfile.write(f"[va'da] {merged} ta takror birlashtirildi", name="bot")
                docs.cleanup_inbox()
                for text in commitments.due_reminders(now):
                    bot.send_message(OWNER_ID, text)
                    logfile.write(f"[eslatma] {text.splitlines()[0]}", name="bot")
            # Yakshanba 19:00: haftalik kuzatuvlar
            due_sunday = observe_due_key(now)
            if (ustore.kv_get("observe_sunday") or "") < due_sunday:
                ustore.kv_set("observe_sunday", due_sunday)
                observe.expire()
                send_observations()
            retention.rate_bot_pending(limit=5)
        except Exception as e:
            logfile.write(f"[fon vazifa] xato: {e}", name="bot")
        first = False
        time.sleep(60)


@bot.message_handler(content_types=["text"])
def on_text(m):
    global history
    if m.from_user.id != OWNER_ID:
        bot.send_chat_action(m.chat.id, "typing")
        r = handle_guest(m.from_user.id, m.text.strip())
        if r["reply"]:
            bot.send_message(m.chat.id, r["reply"])
        if r["notify"]:
            u = m.from_user
            name = u.first_name or "begona"
            uname = f" @{u.username}" if u.username else ""
            mark = "⚠️ " if r["category"] in ("shaxsiy", "muhim") else ""
            bot.send_message(OWNER_ID, f"{mark}[{r['category']}] {name}{uname} (id {u.id}): {m.text}")
        return

    q = m.text.strip()

    if q.startswith("/eslab "):
        ok = db.add_fact(q[7:].strip())
        bot.reply_to(m, "Saqlandi." if ok else "Saqlanmadi (takror yoki maxfiy ma'lumot).")
        return
    if q == "/faktlar":
        rows = db.list_facts()
        bot.reply_to(m, "\n".join(f"{i}. {t}" for i, t in rows) or "Faktlar yo'q.")
        return
    if q.startswith("/unut "):
        try:
            db.delete_fact(int(q[6:].strip()))
            bot.reply_to(m, "O'chirildi.")
        except ValueError:
            bot.reply_to(m, "Raqam yozing: /unut 3")
        return
    if handle_retention_command(m, q):
        return
    if q == "/pauza":
        control.set_paused(True)
        bot.reply_to(m, "Userbot pauzada, hech kimga yozmaydi.")
        return
    if q == "/davom":
        control.set_paused(False)
        bot.reply_to(m, "Userbot yana ishlayapti.")
        return
    if q == "/kalitlar":
        words = control.load_keywords()
        bot.reply_to(m, "\n".join(f"- {w}" for w in words) or "Kalit so'zlar yo'q.")
        return
    if q.startswith("/kalit "):
        parts = normalize(q).split(maxsplit=2)
        if len(parts) == 3 and parts[1] == "qo'sh":
            ok = control.add_keyword(parts[2])
            bot.reply_to(m, "Qo'shildi." if ok else "Allaqachon bor yoki bo'sh.")
        elif len(parts) == 3 and parts[1] == "olib-tasha":
            ok = control.remove_keyword(parts[2])
            bot.reply_to(m, "Olib tashlandi." if ok else "Bunday so'z yo'q.")
        else:
            bot.reply_to(m, "Format: /kalit qo'sh <so'z> yoki /kalit olib-tasha <so'z>")
        return

    if handle_commitment_command(m, q) or handle_learning_command(m, q) or handle_doc_command(m, q):
        return

    # Hujjat bo'yicha savol: hujjat xabariga reply yoki faol hujjatga tegishli savol
    if m.reply_to_message and not q.startswith("/"):
        did = ustore.kv_get(f"docmsg:{m.reply_to_message.message_id}")
        if did and docs.get_doc(int(did)):
            answer_doc_question(m, int(did), q)
            return
    if m.reply_to_message:
        # "Sanani o'zgartir" so'roviga javob: yangi sana bilan yana tasdiq so'raladi (tugmasiz saqlanmaydi)
        cand = ustore.kv_get(f"cmdate:{m.reply_to_message.message_id}")
        if cand:
            ok, msg = commitments.set_candidate_date(int(cand), q)
            if ok:
                ustore.kv_del(f"cmdate:{m.reply_to_message.message_id}")
                bot.send_message(OWNER_ID, msg, reply_markup=_kb([[b] for b in commitments.confirm_buttons(int(cand))]))
            else:
                bot.reply_to(m, "⚠️ " + msg)
            return
        try:
            rep = ustore.get_report(m.reply_to_message.message_id)
            if rep:
                answer_contact(m, rep, q)
                return
        except Exception as e:
            bot.reply_to(m, f"⚠️ Javobingiz saqlanmadi: {e}")
            return

    if q == "/qidiruv-holat":
        bot.reply_to(m, searx.ping()[1])
        return
    if q == "/tanqid" or q.startswith("/tanqid "):
        bot.reply_to(m, tanqid_command(q[len("/tanqid"):].strip().lower()))
        return
    if q == "/trading" or q.startswith("/trading "):
        arg = q[len("/trading"):].strip().lower()
        if arg in ("on", "off"):
            trading.set_mode(arg == "on")
        elif arg:
            bot.reply_to(m, "Format: /trading on | /trading off")
            return
        state = "yoqilgan" if trading.is_on() else "o'chirilgan"
        bot.reply_to(m, f"Trading rejimi: {state}. "
                        "Grafik skrinshoti har doim avtomatik aniqlanadi; robot kodini (.py/.mq4/.mq5) fayl qilib tashlang.")
        return
    if q == "/risk" or q.startswith("/risk "):
        bot.reply_to(m, risk.command(q[len("/risk"):].strip()))
        return
    if q == "/qidir" or q.startswith("/qidir "):
        force_query = q[len("/qidir"):].strip()
        if not force_query:
            bot.reply_to(m, "Format: /qidir <so'z>")
            return
        owner_chat(m.chat.id, force_query, force_query=force_query)  # qo'lda qidiruv - so'ralmaydi
        return

    # "unga yoz ...", "... deb ayt" yoki bildirishnomadan keyingi javob -> tasdiq tugmasi
    if not q.startswith("/") and try_send_command(m.chat.id, q):
        return

    act = docs.active_doc()
    if act and not q.startswith("/") and not m.reply_to_message and docs.is_doc_question(act, q):
        answer_doc_question(m, act, q)
        return

    owner_chat(m.chat.id, q)


def run():
    require_data_dir()
    if not TELEGRAM_TOKEN or not OWNER_ID:
        raise SystemExit(".env da TELEGRAM_TOKEN va OWNER_TELEGRAM_ID to'ldirilmagan.")
    docs.cleanup_inbox()  # oldingi ishga tushirishdan qolgan fayllar
    threading.Thread(target=scheduler_loop, daemon=True).start()
    print("Radiuz Telegram boti ishga tushdi. To'xtatish: Ctrl+C")
    bot.infinity_polling(skip_pending=True)


if __name__ == "__main__":
    run()