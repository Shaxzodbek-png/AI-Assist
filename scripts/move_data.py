# Loyiha ichidagi data/ (va userbot/keywords.txt) ni RADIUZ_DATA_DIR ga NUSXALAYDI.
# Eski fayllar o'chirilmaydi: tekshirib bo'lgach o'zingiz o'chirasiz.
# Ishga tushirish (radiuz papkasidan, bot va userbot TO'XTATILGAN holda):
#   .venv\Scripts\python.exe -m scripts.move_data
import hashlib
import os
import shutil
import sqlite3
import sys

from config import DATA_DIR, LEGACY_DATA_DIR, PROJECT_DIR, LOG_DIR, require_data_dir

SQLITE_EXT = (".db", ".session")
SKIP = (".gitkeep",)


def sources():
    out = []
    if os.path.isdir(LEGACY_DATA_DIR):
        for name in sorted(os.listdir(LEGACY_DATA_DIR)):
            p = os.path.join(LEGACY_DATA_DIR, name)
            if os.path.isfile(p) and name not in SKIP and not name.endswith("-journal"):
                out.append((p, name))
    kw = os.path.join(PROJECT_DIR, "userbot", "keywords.txt")
    if os.path.isfile(kw):
        out.append((kw, "keywords.txt"))
    return out


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def is_locked(path):
    """Bot/userbot bazani ishlatayotgan bo'lsa True."""
    try:
        c = sqlite3.connect(path, timeout=1)
        c.execute("BEGIN EXCLUSIVE")
        c.rollback()
        c.close()
        return False
    except sqlite3.OperationalError:
        return True


def table_counts(path):
    c = sqlite3.connect(path)
    try:
        tables = [r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")]
        return {t: c.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0] for t in tables}
    finally:
        c.close()


def copy_sqlite(src, dst):
    """SQLite backup API: ochiq jurnal bo'lsa ham izchil nusxa. Tekshiruv: integrity + qatorlar soni."""
    s, d = sqlite3.connect(src), sqlite3.connect(dst)
    try:
        s.backup(d)
    finally:
        s.close()
        d.close()
    c = sqlite3.connect(dst)
    try:
        ok = c.execute("PRAGMA integrity_check").fetchone()[0]
    finally:
        c.close()
    if ok != "ok":
        raise RuntimeError(f"integrity_check: {ok}")
    if table_counts(src) != table_counts(dst):
        raise RuntimeError("jadvallardagi qatorlar soni mos emas")
    return "integrity ok, qatorlar soni mos"


def copy_plain(src, dst):
    shutil.copy2(src, dst)
    if sha256(src) != sha256(dst):
        raise RuntimeError("SHA256 mos emas")
    return "SHA256 mos"


def main():
    require_data_dir()  # .env da RADIUZ_DATA_DIR bor va OneDrive'dan tashqarida
    os.makedirs(DATA_DIR, exist_ok=True)
    os.makedirs(LOG_DIR, exist_ok=True)
    items = sources()
    print(f"Manba: {LEGACY_DATA_DIR}\nManzil: {DATA_DIR}\n")
    if not items:
        print("Ko'chiradigan fayl yo'q.")
        return 0

    locked = [n for p, n in items if n.endswith(SQLITE_EXT) and is_locked(p)]
    if locked:
        print(f"TO'XTATILDI: {', '.join(locked)} band. Bot va userbot'ni to'xtatib, qayta ishga tushiring.")
        return 1

    copied, skipped, failed = [], [], []
    for src, name in items:
        dst = os.path.join(DATA_DIR, name)
        if os.path.exists(dst):
            skipped.append(name)
            print(f"  O'TKAZIB YUBORILDI {name}: manzilda allaqachon bor (ustidan yozilmaydi)")
            continue
        try:
            how = copy_sqlite(src, dst) if name.endswith(SQLITE_EXT) else copy_plain(src, dst)
            copied.append(src)
            print(f"  OK  {name} ({os.path.getsize(src)} bayt) - {how}")
        except Exception as e:
            failed.append(name)
            if os.path.exists(dst):
                os.remove(dst)  # chala nusxa qolmasin
            print(f"  XATO {name}: {e}")

    print(f"\nNusxalandi: {len(copied)}, o'tkazildi: {len(skipped)}, xato: {len(failed)}")
    print("\nESKI FAYLLAR O'CHIRILMADI. Bot va userbot yangi joydan ishlashini tekshirib,")
    print("keyin shularni o'zingiz o'chiring:")
    for p in copied:
        print(f"  {p}")
    print("\nDIQQAT: OneDrive o'chirilgan fayllarni korzina va versiyalar tarixida ~30 kun saqlaydi.")
    print("onedrive.live.com -> Recycle bin dan ham tozalang.")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
