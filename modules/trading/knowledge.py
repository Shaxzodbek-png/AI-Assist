# Trading rejimi (/trading on|off) va har trading javobiga KOD qo'shadigan eslatma.
from core.prompts import TRADING_PROMPT  # noqa: F401  (assistant shu yerdan oladi)

KV_KEY = "trading_mode"
DISCLAIMER = "⚠️ Bu moliyaviy maslahat emas, kafolat yo'q. Qaror va risk - sizniki."


def is_on():
    from userbot import store
    return (store.kv_get(KV_KEY) or "off") == "on"


def set_mode(on):
    from userbot import store
    store.kv_set(KV_KEY, "on" if on else "off")


def with_disclaimer(text):
    text = (text or "").rstrip()
    return text if text.endswith(DISCLAIMER) else f"{text}\n\n{DISCLAIMER}"
