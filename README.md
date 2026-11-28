# Radiuz

Shaxsiy AI yordamchi (Ollama + Telegram). Bosqichma-bosqich quriladi.

## Papkalar
- core/         router, xavfsizlik, tanqidchi, LLM
- memory/       SQLite xotira
- search/       SearXNG qidiruv va filtr
- modules/      bilim modullari (trading, linux, code, documents, vision)
- telegram_bot/ Telegram ulanishi
- lab/          VirtualBox laboratoriya yozuvlari
- data/         (eski joy) endi hamma ma'lumot .env dagi RADIUZ_DATA_DIR da; ko'chirish: python -m scripts.move_data

## Bosqichlar
1. Skelet (shu)            <- hozir
2. Konsolda suhbat (Ollama)
3. Xotira (SQLite)
4. Telegram (faqat egasi)
5. Qidiruv + filtr
6. Xavfsizlik + tanqidchi
7. Modullar: trading, linux, code
8. Begonalarga javob (tasdiqlash bilan)
