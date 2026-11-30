import json
import requests
from config import OLLAMA_URL, MODEL_MAIN, NUM_CTX, KEEP_ALIVE


def ping():
    try:
        r = requests.get(OLLAMA_URL + "/api/tags", timeout=5)
        names = [m["name"] for m in r.json().get("models", [])]
        return True, "Modellar: " + (", ".join(names) or "yo'q")
    except Exception as e:
        return False, str(e)


# Namuna olish sozlamalari. gemma3 ning standart temperaturasi 1.0 - suhbat uchun juda "erkin".
TEMP_CHAT = 0.6      # egasi va begonalar bilan suhbat: jonli, lekin chalkashmaydi
TEMP_PRECISE = 0.2   # JSON, hujjat, OCR, tahlil: aniqlik muhim


def chat(messages, model=MODEL_MAIN, fmt=None, temperature=None):
    """temperature berilmasa: TEMP_PRECISE (aniq vazifalar). Suhbat chaqiruvlari TEMP_CHAT beradi."""
    payload = {
        "model": model,
        "messages": messages,
        "stream": True,
        "options": {"num_ctx": NUM_CTX,
                    "temperature": TEMP_PRECISE if temperature is None else temperature,
                    "top_p": 0.9,
                    "repeat_penalty": 1.1},
        "keep_alive": KEEP_ALIVE,
    }
    if fmt:
        payload["format"] = fmt  # masalan "json"
    r = requests.post(OLLAMA_URL + "/api/chat", json=payload, stream=True, timeout=600)
    r.raise_for_status()
    for line in r.iter_lines():
        if line:
            data = json.loads(line)
            yield data.get("message", {}).get("content", "")
            if data.get("done"):
                break