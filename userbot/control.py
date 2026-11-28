# Userbot va Telegram bot o'rtasida umumiy holat (fayllar orqali, ikki jarayon uchun).
import os
from config import KEYWORDS_FILE, PAUSE_FILE  # ikkalasi DATA_DIR ichida
from core.guest import normalize


def _clean(word):
    return normalize(word).strip().lower()


def load_keywords():
    if not os.path.exists(KEYWORDS_FILE):
        return []
    with open(KEYWORDS_FILE, encoding="utf-8") as f:
        return [w for w in (_clean(l) for l in f) if w and not w.startswith("#")]


def _raw_lines():
    if not os.path.exists(KEYWORDS_FILE):
        return []
    with open(KEYWORDS_FILE, encoding="utf-8") as f:
        return [l.rstrip("\n") for l in f]


def _write_lines(lines):
    os.makedirs(os.path.dirname(KEYWORDS_FILE), exist_ok=True)
    with open(KEYWORDS_FILE, "w", encoding="utf-8") as f:
        f.write("".join(l + "\n" for l in lines))


def add_keyword(word):
    w = _clean(word)
    if not w or w.startswith("#") or w in load_keywords():
        return False
    _write_lines(_raw_lines() + [w])
    return True


def remove_keyword(word):
    w = _clean(word)
    if w not in load_keywords():
        return False
    _write_lines([l for l in _raw_lines() if _clean(l) != w])  # izohlar saqlanadi
    return True


def find_keyword(text):
    t = _clean(text)
    return next((w for w in load_keywords() if w in t), None)


def is_paused():
    return os.path.exists(PAUSE_FILE)


def set_paused(paused):
    if paused:
        os.makedirs(os.path.dirname(PAUSE_FILE), exist_ok=True)
        open(PAUSE_FILE, "w").close()
    elif os.path.exists(PAUSE_FILE):
        os.remove(PAUSE_FILE)
