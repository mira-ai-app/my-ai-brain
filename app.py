import requests
import random
from flask import Flask, request, jsonify

app = Flask(__name__)

AI_HORDE_OAI = "https://oai.aihorde.net/v1"
API_KEY = "0000000000"  # при наличии личного ключа замени

def get_headers():
    return {
        "Authorization": f"Bearer {API_KEY}",
        "Content-Type": "application/json",
        "X-Title": "my-ai-brain"
    }

def get_live_models():
    """Возвращает список моделей, которые прямо сейчас обслуживаются."""
    try:
        r = requests.get(f"{AI_HORDE_OAI}/models", headers=get_headers(), timeout=15)
        if r.status_code == 200:
            data = r.json().get("data", [])
            return [m["id"] for m in data if m.get("id")]
    except Exception:
        pass
    return []

@app.route("/chat", methods=["POST"])
def chat():
    data = request.json or {}
    user_msg = data.get("message", "")
    history = data.get("history", [])
    modes = data.get("modes", [])
    files_info = data.get("files", [])

    if not user_msg and not files_info:
        return jsonify({"error": "Пустое сообщение"}), 400

    sys_parts = ["Ты полезный ИИ-ассистент. Отвечай чётко, по делу, на языке пользователя."]
    if "reason" in modes:
        sys_parts.append("Режим Рассуждение: думай пошагово.")
    if "expert" in modes:
        sys_parts.append("Режим Эксперт: давай глубокий профессиональный ответ.")
    if files_info:
        names = ", ".join([f.get("name", "файл") for f in files_info])
        sys_parts.append(f"Пользователь прикрепил файлы: {names}. (Анализ файлов будет добавлен позже).")

    messages = [{"role": "system", "content": " ".join(sys_parts)}]
    for h in history[-10:]:
        role = h.get("role", "user")
        content = h.get("content", "")
        if role in ("user", "assistant"):
            messages.append({"role": role, "content": content})

    final_user = user_msg
    if files_info:
        final_user += "\n[Прикреплены файлы: " + ", ".join(f.get("name", "") for f in files_info) + "]"
    messages.append({"role": "user", "content": final_user})

    live_models = get_live_models()
    selected_model = random.choice(live_models) if live_models else None

    payload = {
        "messages": messages,
        "max_tokens": 700,
        "temperature": 0.7,
        "top_p": 0.9
    }
    if selected_model:
        payload["model"] = selected_model

    # Пробуем несколько раз, если воркер занят
    last_error = ""
    for attempt in range(3):
        try:
            r = requests.post(f"{AI_HORDE_OAI}/chat/completions", json=payload, headers=get_headers(), timeout=90)
        except Exception as e:
            last_error = f"Сетевая ошибка: {e}"
            continue

        if r.status_code == 200:
            try:
                reply = r.json()["choices"][0]["message"]["content"].strip()
                return jsonify({"reply": reply})
            except Exception as e:
                last_error = f"Ошибка разбора ответа: {e}"

        elif r.status_code == 503:
            # Если модель занята — перевыбираем и пробуем снова
            last_error = f"Модель {selected_model or 'auto'} сейчас занята. Пробую другую..."
            live_models = get_live_models()
            selected_model = random.choice(live_models) if live_models else None
            if selected_model:
                payload["model"] = selected_model
            else:
                payload.pop("model", None)
            continue

        else:
            last_error = f"AI Horde {r.status_code}: {r.text[:300]}"
            break

    return jsonify({"error": last_error or "Не удалось получить ответ"}), 500


# ... (блок HTML оставь без изменений, как в прошлом сообщении) ...

@app.route("/")
def index():
    return HTML

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=10000)
