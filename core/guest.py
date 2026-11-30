import re
import time
from core.llm import chat, TEMP_CHAT
from core.prompts import GUEST_PROMPT
from config import MODEL_MAIN

AI_RE = re.compile(
    r"(\b(ai|bot|gpt)(mi|misan|misiz|san|siz|sanmi|mas|masmi)?\b|robot|chatgpt|sun'?iy intellekt|neyroset|odammisan|odam emas|"
    r"haqiqiy odam|jonli odam|kim yozyapti|o'zing yozyapsan|"
    r"insonmisan|inson emas|o'zingmi|o'zingmisan|haqiqiymi|tirikmisan|"
    r"avtomatik|avtojavob|бот|робот|нейросет|искусственн)",
    re.I,
)
PERSONAL_RE = re.compile(
    r"(manzil|qayerda yashay|uying|telefon raqam|raqaming|nomering|karta|"
    r"parol|oilang|xotining|rafiqang|ota-ona|ish joying|qayerda ishla|"
    r"pasport|passport)",
    re.I,
)
# Egasining qarori kerak bo'lgan masalalar (pul, summa, qarz, uchrashuv, vaqt, va'da)
DECISION_RE = re.compile(
    r"(pul|qarz|dollar|\$|so'm\b|\bsom\b|rubl|usd|\d+\s?(ming|mln|million|k)\b|"
    r"berib tur|bera olas|o'tkazib ber|tashlab ber|to'lov|tolov|"
    r"uchrash|ko'rishamiz|ko'rishsak|soat nech|soat \d|qachon (kel|ko'rish|uchrash|bo'sh)|"
    r"va'da|kafolat)",
    re.I,
)
AMOUNT_RE = re.compile(
    r"(\$\s?\d[\d\s.,]*|\d[\d\s.,]*\s?(\$|dollar|so'm|som|ming|mln|million|rubl|usd|k\b))", re.I)
# Model o'zi rad javob yozib qo'ysa ushlab qolish uchun
REFUSAL_RE = re.compile(
    r"(yordam bera olmayman|bera olmayman|imkonim yo'q|qila olmayman|rad et|afsuski|"
    r"kechirasiz,? (lekin|ammo|yo'q)|yo'q,? (bera|qila)ol)",
    re.I,
)


def needs_decision(text):
    return bool(DECISION_RE.search(normalize(text)))


def find_amount(text):
    m = AMOUNT_RE.search(normalize(text))
    return m.group(0).strip() if m else ""


def is_refusal(text):
    return bool(REFUSAL_RE.search(normalize(text or "")))
# O'ta shaxsiy (userbot red): bunga odamga umuman javob yozilmaydi
VERY_PERSONAL_RE = re.compile(
    r"(karta|parol|pasport|passport|sms ?kod|kodni ayt|tasdiqlash kodi|cvv|login|"
    r"пароль|паспорт|код из смс)",
    re.I,
)
IMPORTANT_RE = re.compile(
    r"(uchrash|ko'rish|shartnoma|to'lov|tolov|o'tkaz|taklif|kelishamiz|kelishdik|hamkorlik|"
    r"buyurtma|zudlik|shoshilinch|muhim|pul|qarz|maosh|oylik|narx|necha so'm|dollar|"
    r"\bish\b|vakansiya|loyiha|zakaz)",
    re.I,
)

TEMPLATES = {
    "ai_savol": "Ha, men Shahzodbekning AI yordamchisiman. U hozir band, xabaringizni unga yetkazaman.",
    "shaxsiy": "Bu haqda ma'lumot bera olmayman. Men Shahzodbekning AI yordamchisiman, u hozir band. Xabaringizni unga yetkazaman.",
    "muhim": "Bu masalada o'zim qaror qila olmayman. Men Shahzodbekning AI yordamchisiman, u hozir band. Xabaringizni yetkazaman, u o'zi javob beradi.",
}
ACK = "Xabaringiz Shahzodbekka yetkazildi."

DISCLOSE_TTL = 30 * 60  # soniya

_state = {}


APOS_RE = re.compile(r"[‘’ʻʼ`´]")


def normalize(text):
    return APOS_RE.sub("'", text)


def is_very_personal(text):
    return bool(VERY_PERSONAL_RE.search(normalize(text)))


def classify(text):
    text = normalize(text)
    if AI_RE.search(text):
        return "ai_savol"
    if PERSONAL_RE.search(text):
        return "shaxsiy"
    if IMPORTANT_RE.search(text):
        return "muhim"
    return "oddiy"


def reset_guest(guest_id):
    _state.pop(guest_id, None)


def handle_guest(guest_id, text):
    st = _state.get(guest_id)
    if st and st["disclosed"] and time.time() - st["disclosed_at"] > DISCLOSE_TTL:
        reset_guest(guest_id)
    st = _state.setdefault(guest_id, {"history": [], "disclosed": False})
    notify = f"Begona ({guest_id}) yozdi: {text}"

    if st["disclosed"]:
        cat = classify(text)
        tag = cat if cat != "oddiy" else "yetkazildi"
        if cat == "ai_savol":
            return {"reply": TEMPLATES["ai_savol"], "category": "ai_savol", "notify": notify}
        if not st.get("acked"):
            st["acked"] = True
            return {"reply": ACK, "category": tag, "notify": notify}
        return {"reply": None, "category": tag, "notify": notify}

    cat = classify(text)
    if cat != "oddiy":
        st["disclosed"] = True
        st["disclosed_at"] = time.time()
        return {"reply": TEMPLATES[cat], "category": cat, "notify": notify}

    st["history"].append({"role": "user", "content": text})
    messages = [{"role": "system", "content": GUEST_PROMPT}] + st["history"][-10:]
    reply = "".join(chat(messages, model=MODEL_MAIN, temperature=TEMP_CHAT)).strip()
    st["history"].append({"role": "assistant", "content": reply})
    return {"reply": reply, "category": "oddiy", "notify": None}