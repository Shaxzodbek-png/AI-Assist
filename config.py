import os
from dotenv import load_dotenv

load_dotenv()

# --- Ma'lumotlar papkasi (HDD). Loyiha (OneDrive) ichida yozishmalar qolmasin. ---
PROJECT_DIR = os.path.dirname(os.path.abspath(__file__))
LEGACY_DATA_DIR = os.path.join(PROJECT_DIR, "data")
_data_env = os.getenv("RADIUZ_DATA_DIR", "").strip()
DATA_DIR = os.path.abspath(os.path.expanduser(_data_env)) if _data_env else LEGACY_DATA_DIR
DATA_DIR_SET = bool(_data_env)

DB_PATH = os.path.join(DATA_DIR, "radiuz.db")
USERBOT_SESSION = os.path.join(DATA_DIR, "userbot")          # Telethon .session qo'shadi
STYLE_FILE = os.path.join(DATA_DIR, "style_examples.json")
KEYWORDS_FILE = os.path.join(DATA_DIR, "keywords.txt")
PAUSE_FILE = os.path.join(DATA_DIR, "userbot.pause")
LOG_DIR = os.path.join(DATA_DIR, "logs")

# Saqlash muddati: joriy oy + 2 oldingi oy. Eskisi (important=0, maybe=0) o'chiriladi.
RETENTION_MONTHS = 3
PURGE_HOUR = 3       # har kuni 03:00 da tozalash
REVIEW_HOUR = 20     # oyning oxirgi kuni 20:00 da "maybe" xabarlar ko'rigi


def require_data_dir():
    """Bot/userbot ishga tushishidan oldin: DATA_DIR .env da berilgan va OneDrive'dan tashqarida bo'lsin."""
    if not DATA_DIR_SET:
        raise SystemExit(".env da RADIUZ_DATA_DIR berilmagan (masalan D:\\RadiuzData). "
                         "Keyin: python -m scripts.move_data")
    if "onedrive" in DATA_DIR.lower() or DATA_DIR.startswith(PROJECT_DIR):
        raise SystemExit(f"RADIUZ_DATA_DIR OneDrive/loyiha ichida bo'lmasin: {DATA_DIR}")
    os.makedirs(LOG_DIR, exist_ok=True)

OLLAMA_URL = os.getenv("OLLAMA_URL", "http://localhost:11434")
SEARXNG_URL = os.getenv("SEARXNG_URL", "http://localhost:8080")
SEARCH_TIMEOUT = 10                 # soniya
SEARCH_RESULTS = 5                  # javobga beriladigan natijalar soni
GITHUB_TOKEN = os.getenv("GITHUB_TOKEN", "")   # ixtiyoriy: GitHub API cheklovi 60 -> 5000/soat
# Bot suhbatida avtomatik qidiruvdan oldin "Qidiraymi?" tugmasi (/qidir qo'lda yozilsa so'ralmaydi).
# O'chirish: .env da SEARCH_CONFIRM=0
SEARCH_CONFIRM = os.getenv("SEARCH_CONFIRM", "1").strip().lower() in ("1", "true", "on", "yes", "ha")
SEND_CONTEXT_WINDOW = 30 * 60   # bildirishnomadan keyin shu vaqt ichida "yubor/yoz" o'sha odamga
TELEGRAM_TOKEN = os.getenv("TELEGRAM_TOKEN", "")
OWNER_ID = int(os.getenv("OWNER_TELEGRAM_ID", "0") or 0)

# Userbot (Telethon)
TG_API_ID = int(os.getenv("TG_API_ID", "0") or 0)
TG_API_HASH = os.getenv("TG_API_HASH", "")
USERBOT_DELAY = (3, 8)          # javobdan oldin kutish, soniya
OWNER_ACTIVE_WINDOW = 15 * 60   # egasi chatda yozgan bo'lsa, shuncha vaqt aralashmaydi
CONTACT_RESET = 24 * 3600       # shuncha vaqt jim bo'lgan kontakt keyingi xabarda yangidan boshlanadi
SOFT_REPORT_TURNS = 7           # maqsad aniq bo'lmasa ham shuncha almashinuvdan keyin hisobot
# Xavfsizlik: "test" rejimida faqat TEST_USER_IDS dagilarga javob beriladi, "hammaga" - hammaga
USERBOT_MODE = os.getenv("USERBOT_MODE", "test").strip().lower()
# Egasining o'zi yozgan javoblaridan o'rganish (odam xabari -> egasi javobi namuna bo'ladi). O'chirish: LEARN_FROM_OWNER=0
LEARN_FROM_OWNER = os.getenv("LEARN_FROM_OWNER", "1").strip().lower() in ("1", "true", "on", "yes", "ha")
TEST_USER_IDS = {int(x) for x in os.getenv("TEST_USER_IDS", "").replace(" ", "").split(",") if x}

# Modellar (1070 8 GB uchun: kichik tez, katta aniq)
MODEL_MAIN = "gemma3:12b"
MODEL_FAST = "qwen2.5:7b"
MODEL_CODE = "qwen2.5:14b"      # robot/kod tahlili (o'rnatilgan, kod bo'yicha kuchliroq)
MODEL_VISION = "gemma3:12b"

NUM_CTX = 4096          # 8192 da gemma3:12b 8 GB kartada 500 xato berdi
KEEP_ALIVE = "30m"      # model xotirada shuncha turadi
