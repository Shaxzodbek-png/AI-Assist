# Jurnal: konsolga chiqaradi va DATA_DIR/logs/<nom>-YYYY-MM.log ga yozadi.
# Loglarda xabar matni bor, shuning uchun ular ham muddat bilan o'chiriladi (core/retention.py).
import os
import time

from config import LOG_DIR, DATA_DIR_SET


def write(line, name="userbot"):
    print(line, flush=True)
    if not DATA_DIR_SET:  # DATA_DIR berilmagan bo'lsa loyiha ichiga yozmaymiz
        return
    try:
        os.makedirs(LOG_DIR, exist_ok=True)
        path = os.path.join(LOG_DIR, f"{name}-{time.strftime('%Y-%m')}.log")
        with open(path, "a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%Y-%m-%d')} {line}\n")
    except OSError as e:
        print("Log yozilmadi:", e, flush=True)
