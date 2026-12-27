import time
import requests
from flask import Flask, request, jsonify

app = Flask(__name__)

AI_HORDE_API = "https://aihorde.net/api/v2"
API_KEY = "0000000000"  # анонимный ключ (позже можно заменить на твой личный)

HEADERS = {
    "apikey": API_KEY,
    "Content-Type": "application/json",
    "Client-Agent": "my-ai-brain:1.0:local"
}

# Память чата (пока в оперативной памяти сервера)
chat_history = []

def pick_uncensored_model():
    """Ищем безцензурную модель в AI Horde"""
    try:
        r = requests.get(f"{AI_HORDE_API}/status/models?type=text", timeout=10)
        models = r.json()
        keywords = ["heretic", "uncens", "abliter", "nsfw", "unfilter"]
        for m in models:
            name = m.get("name", "").lower()
            if any(k in name for k in keywords):
                return [m["name"]]
    except Exception:
        pass
    return []  # если не нашли — пусть выберет любую доступную

def ask_ai_horde(prompt):
    models = pick_uncensored_model()
    payload = {
        "prompt": prompt,
        "params": {
            "max_length": 500,
            "max_context_length": 4096,
            "temperature": 0.8,
            "top_p": 0.9,
        },
        "nsfw": True,
        "trusted_workers": False,
        "slow_workers": True
    }
    if models:
        payload["models"] = models

    # Отправляем задачу
    r = requests.post(f"{AI_HORDE_API}/generate/text/async", json=payload, headers=HEADERS, timeout=20)
    if r.status_code not in (200, 202):
        return f"Ошибка запуска: {r.status_code} {r.text}"

    job_id = r.json().get("id")
    if not job_id:
        return f"Нет ID задачи: {r.text}"

    # Ждём ответ (до 75 секунд)
    for _ in range(35):
        time.sleep(2)
        st = requests.get(f"{AI_HORDE_API}/generate/text/status/{job_id}", headers=HEADERS, timeout=15).json()
        if st.get("faulted"):
            return f"Ошибка генерации: {st.get('message', 'unknown')}"
        if st.get("finished"):
            gens = st.get("generations", [])
            if gens:
                return gens[0].get("text", "").strip()
            return "Пустой ответ от модели."

    return "Модель слишком долго думает (очередь занята). Попробуй ещё раз."

# Страница чата
HTML = """
<!DOCTYPE html>
<html lang="ru">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>My AI Brain</title>
<style>
  body { background: #121212; color: #eee; font-family: sans-serif; margin: 0; padding: 15px; display: flex; flex-direction: column; height: 95vh; }
  #chat { flex: 1; overflow-y: auto; border: 1px solid #333; padding: 10px; border-radius: 10px; margin-bottom: 10px; white-space: pre-wrap; }
  .msg { margin: 8px 0; padding: 8px 12px; border-radius: 10px; max-width: 85%; }
  .user { background: #1e3a5f; align-self: flex-end; margin-left: auto; }
  .bot { background: #2a2a2a; align-self: flex-start; }
  #inputRow { display: flex; gap: 8px; }
  input { flex: 1; padding: 12px; border-radius: 8px; border: 1px solid #444; background: #1e1e1e; color: #fff; font-size: 16px; }
  button { padding: 12px 16px; border: none; border-radius: 8px; background: #4a90e2; color: white; font-size: 16px; cursor: pointer; }
  button:disabled { background: #555; }
  #clearBtn { background: #b33; margin-bottom: 8px; width: 100%; }
</style>
</head>
<body>
  <button id="clearBtn" onclick="clearMemory()">Очистить память</button>
  <div id="chat"></div>
  <div id="inputRow">
    <input id="msg" placeholder="Напиши сообщение..." onkeydown="if(event.key==='Enter') send()">
    <button id="sendBtn" onclick="send()">Отправить</button>
  </div>
<script>
let history = [];
function addMsg(text, cls) {
  const div = document.createElement('div');
  div.className = 'msg ' + cls;
  div.innerText = text;
  document.getElementById('chat').appendChild(div);
  div.scrollIntoView();
}
async function send() {
  const input = document.getElementById('msg');
  const text = input.value.trim();
  if (!text) return;
  addMsg(text, 'user');
  input.value = '';
  document.getElementById('sendBtn').disabled = true;
  addMsg('Думаю...', 'bot');
  const chatBox = document.getElementById('chat');
  const thinkingDiv = chatBox.lastChild;

  try {
    const res = await fetch('/chat', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({ message: text, history: history })
    });
    const data = await res.json();
    thinkingDiv.remove();
    if (data.reply) {
      addMsg(data.reply, 'bot');
      history.push({role: 'user', content: text});
      history.push({role: 'assistant', content: data.reply});
      if (history.length > 20) history = history.slice(-20);
    } else {
      addMsg('Ошибка: ' + (data.error || 'неизвестно'), 'bot');
    }
  } catch (e) {
    thinkingDiv.remove();
    addMsg('Сетевая ошибка: ' + e, 'bot');
  }
  document.getElementById('sendBtn').disabled = false;
}
function clearMemory() {
  history = [];
  document.getElementById('chat').innerHTML = '';
  fetch('/clear', {method: 'POST'});
}
</script>
</body>
</html>
"""

@app.route("/")
def index():
    return HTML

@app.route("/chat", methods=["POST"])
def chat():
    data = request.json or {}
    user_msg = data.get("message", "")
    history = data.get("history", [])
    if not user_msg:
        return jsonify({"error": "Пустое сообщение"}), 400

    # Собираем контекст из истории
    context_parts = []
    for h in history[-10:]:
        role = "Пользователь" if h.get("role") == "user" else "Ассистент"
        context_parts.append(f"{role}: {h.get('content','')}")

    context_parts.append(f"Пользователь: {user_msg}\nАссистент:")
    full_prompt = "\n".join(context_parts)

    reply = ask_ai_horde(full_prompt)
    return jsonify({"reply": reply})

@app.route("/clear", methods=["POST"])
def clear():
    chat_history.clear()
    return jsonify({"status": "cleared"})

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=10000)
