# Userbot 1-qadam: faqat o'qish. Shaxsiy chatlardagi kiruvchi xabarlarni konsolga chiqaradi.
# Hech narsa yubormaydi. Ishga tushirish (radiuz papkasidan): python -m userbot.client
# Birinchi marta telefon raqam va Telegram kodini so'raydi, sessiya DATA_DIR/userbot.session da saqlanadi.

from telethon import TelegramClient, events

from config import TG_API_ID, TG_API_HASH, USERBOT_SESSION, require_data_dir


async def on_message(event):
    if not event.is_private:  # guruh va kanallar o'tkazib yuboriladi
        return
    s = await event.get_sender()
    name = " ".join(filter(None, [getattr(s, "first_name", None),
                                  getattr(s, "last_name", None)])) or "-"
    uname = f"@{s.username}" if getattr(s, "username", None) else "-"
    text = event.raw_text or "(matnsiz xabar: media/stiker)"
    print(f"[{event.date:%H:%M:%S}] {name} | {uname} | id {event.sender_id}: {text}", flush=True)


def run():
    require_data_dir()
    if not TG_API_ID or not TG_API_HASH:
        raise SystemExit(".env da TG_API_ID va TG_API_HASH to'ldirilmagan (my.telegram.org).")
    client = TelegramClient(USERBOT_SESSION, TG_API_ID, TG_API_HASH)
    client.add_event_handler(on_message, events.NewMessage(incoming=True))
    client.start()
    me = client.loop.run_until_complete(client.get_me())
    print(f"Ulandi: {me.first_name} (id {me.id}). Faqat tinglayapman. To'xtatish: Ctrl+C", flush=True)
    client.run_until_disconnected()


if __name__ == "__main__":
    run()
