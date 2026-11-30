# Radiuz: 1-bosqich. Loyiha skeletini yaratadi.
# Ishlatish: python setup_radiuz.py [papka_nomi]
# Mavjud fayllarni ustiga yozmaydi.

import os
import sys

ROOT = sys.argv[1] if len(sys.argv) > 1 else "radiuz"

FILES = {
    "README.md": """# Radiuz

Shaxsiy AI yordamchi (Ollama + Telegram). Bosqichma-bosqich quriladi.

## Papkalar
- core/         router, xavfsizlik, tanqidchi, LLM
- memory/       SQLite xotira
- search/       SearXNG qidiruv va filtr
- modules/      bilim modullari (trading, linux, code, documents, vision)
- telegram_bot/ Telegram ulanishi
- lab/          VirtualBox laboratoriya yozuvlari
- data/         bazalar va loglar (git'ga tushmaydi)

## Bosqichlar
1. Skelet (shu)            <- hozir
2. Konsolda suhbat (Ollama)
3. Xotira (SQLite)
4. Telegram (faqat egasi)
5. Qidiruv + filtr
6. Xavfsizlik + tanqidchi
7. Modullar: trading, linux, code
8. Begonalarga javob (tasdiqlash bilan)
""",
    ".gitignore": """.env
data/
__pycache__/
*.pyc
.venv/
""",
    ".env.example": """# Nusxa oling: .env va to'ldiring
TELEGRAM_TOKEN=
OWNER_TELEGRAM_ID=
OLLAMA_URL=http://localhost:11434
SEARXNG_URL=http://localhost:8080
""",
    "requirements.txt": """requests
python-dotenv
pyTelegramBotAPI
""",
    "config.py": """import os
from dotenv import load_dotenv

load_dotenv()

OLLAMA_URL = os.getenv("OLLAMA_URL", "http://localhost:11434")
SEARXNG_URL = os.getenv("SEARXNG_URL", "http://localhost:8080")
TELEGRAM_TOKEN = os.getenv("TELEGRAM_TOKEN", "")
OWNER_ID = int(os.getenv("OWNER_TELEGRAM_ID", "0") or 0)

# Modellar (1070 8 GB uchun: kichik tez, katta aniq)
MODEL_MAIN = "qwen2.5:14b"
MODEL_FAST = "qwen2.5:3b"
MODEL_CODE = "qwen2.5-coder:7b"
MODEL_VISION = "gemma3:12b"

NUM_CTX = 4096
DB_PATH = "data/radiuz.db"
""",
    "main.py": """# 1-bosqich: Ollama ishlayotganini tekshiradi.
from core.llm import ping

if __name__ == "__main__":
    ok, info = ping()
    print("Ollama:", "ISHLAYDI" if ok else "ULANMADI")
    print(info)
""",
    "core/__init__.py": "",
    "core/llm.py": """import requests
from config import OLLAMA_URL


def ping():
    try:
        r = requests.get(OLLAMA_URL + "/api/tags", timeout=5)
        names = [m["name"] for m in r.json().get("models", [])]
        return True, "Modellar: " + (", ".join(names) or "yo'q")
    except Exception as e:
        return False, str(e)
""",
    "core/router.py": "# Kim yozdi (egasi/begona) va nima so'radi. 4-bosqichda yoziladi.\n",
    "core/safety.py": "# Xavfsizlik darvozasi: past/o'rta/yuqori xavf. 6-bosqichda yoziladi.\n",
    "core/verifier.py": "# Tanqidchi va til qatlami. 6-bosqichda yoziladi.\n",
    "memory/__init__.py": "",
    "memory/db.py": "# SQLite xotira. 3-bosqichda yoziladi.\n",
    "search/__init__.py": "",
    "search/searx.py": "# SearXNG qidiruv. 5-bosqichda yoziladi.\n",
    "search/filter.py": "# Natijalarni filtrlash. 5-bosqichda yoziladi.\n",
    "telegram_bot/__init__.py": "",
    "telegram_bot/bot.py": "# Telegram bot. 4-bosqichda yoziladi.\n",
    "modules/__init__.py": "",
    "modules/trading/__init__.py": "",
    "modules/linux/__init__.py": "",
    "modules/code/__init__.py": "",
    "modules/documents/__init__.py": "",
    "modules/vision/__init__.py": "",
    "lab/README.md": "# VirtualBox laboratoriya\nKali + nishon mashinalar, alohida ichki tarmoq. Hamma sinov faqat shu yerda.\n",
    "data/.gitkeep": "",
    "tests/__init__.py": "",
}

created, skipped = 0, 0
for rel, content in FILES.items():
    path = os.path.join(ROOT, rel)
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    if os.path.exists(path):
        skipped += 1
        continue
    with open(path, "w", encoding="utf-8") as f:
        f.write(content)
    created += 1

print("Tayyor:", ROOT, "| yaratildi:", created, "| o'tkazib yuborildi:", skipped)
print("Keyingi qadam:")
print("  cd", ROOT)
print("  python -m venv .venv")
print("  .venv\\Scripts\\activate   (Windows)")
print("  pip install -r requirements.txt")
print("  python main.py")
