from config import SEARCH_CONFIRM
from core import router
from core.assistant import respond
from core.prompts import SYSTEM_PROMPT
from search import searx
from core import verifier
from modules.trading import risk, knowledge as trading
from core.guest import handle_guest, reset_guest
from memory import db


def build_system():
    facts = db.list_facts()
    if not facts:
        return SYSTEM_PROMPT
    lines = "\n".join("- " + t for _, t in facts)
    return SYSTEM_PROMPT + "\n\nShahzodbek haqida ma'lum faktlar:\n" + lines


history = db.recent_messages(20)
print("Radiuz tayyor. Buyruqlar: /eslab, /faktlar, /unut, /qidir <so'z>, /qidiruv-holat, /tanqid on|off, /trading on|off, /risk, "
      "/mehmon <xabar>, /mehmon-tozala, exit")

while True:
    q = input("\nSiz: ").strip()
    if not q:
        continue
    if q.lower() in ("exit", "chiqish"):
        break

    if q == "/mehmon-tozala":
        reset_guest("test")
        print("Begona suhbati tozalandi.")
        continue
    if q.startswith("/mehmon "):
        r = handle_guest("test", q[8:].strip())
        print(f"[kategoriya: {r['category']}]")
        print("Begonaga javob:", r["reply"])
        if r["notify"]:
            print("Sizga xabar:", r["notify"])
        continue

    if q.startswith("/eslab "):
        ok = db.add_fact(q[7:].strip())
        print("Saqlandi." if ok else "Saqlanmadi (takror yoki maxfiy ma'lumot).")
        continue
    if q == "/faktlar":
        for i, t in db.list_facts():
            print(f"{i}. {t}")
        continue
    if q.startswith("/unut "):
        try:
            db.delete_fact(int(q[6:].strip()))
            print("O'chirildi.")
        except ValueError:
            print("Raqam yozing: /unut 3")
        continue

    if q == "/qidiruv-holat":
        print(searx.ping()[1])
        continue
    if q in ("/tanqid on", "/tanqid off", "/tanqid"):
        if q != "/tanqid":
            verifier.set_critic(q.endswith("on"))
        print("Tanqidchi:", "yoqilgan" if verifier.critic_enabled() else "o'chirilgan")
        continue
    if q in ("/trading on", "/trading off", "/trading"):
        if q != "/trading":
            trading.set_mode(q.endswith("on"))
        print("Trading rejimi:", "yoqilgan" if trading.is_on() else "o'chirilgan")
        continue
    if q == "/risk" or q.startswith("/risk "):
        print(risk.command(q[len("/risk"):].strip()))
        continue
    force_query = q[len("/qidir"):].strip() if q.startswith("/qidir ") else None
    question, route = force_query or q, None

    print("Radiuz o'ylayapti...", flush=True)
    try:
        if not force_query:
            route = router.decide(q)
            if route["search"] and SEARCH_CONFIRM:
                if input(f"Qidiraymi: '{route['query']}'? (ha/yo'q): ").strip().lower().startswith("h"):
                    force_query, route = route["query"], None
                else:
                    route = {"search": False, "query": "", "why": "egasi qidiruvni rad etdi"}
        answer, _ = respond(build_system(), history, question, force_query, trading=trading.is_on(), route=route)
    except Exception as e:
        print("Model ishlamadi:", e)
        continue
    print("Radiuz:", answer)
    history.append({"role": "user", "content": q})
    db.save_message("user", q)

    history.append({"role": "assistant", "content": answer})
    db.save_message("assistant", answer)
    history = history[-20:]