# 1-bosqich: Ollama ishlayotganini tekshiradi.
from core.llm import ping

if __name__ == "__main__":
    ok, info = ping()
    print("Ollama:", "ISHLAYDI" if ok else "ULANMADI")
    print(info)
