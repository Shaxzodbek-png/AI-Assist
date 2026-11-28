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


def chat(messages, model=MODEL_MAIN, fmt=None):
    payload = {
        "model": model,
        "messages": messages,
        "stream": True,
        "options": {"num_ctx": NUM_CTX},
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