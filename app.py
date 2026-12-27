import requests
from flask import Flask, request, jsonify

app = Flask(__name__)

AI_HORDE_OAI = "https://oai.aihorde.net/v1"
AI_HORDE_V2 = "https://aihorde.net/api/v2"

# Анонимный ключ. Если получишь личный на aihorde.net/register — вставь сюда, будет быстрее и умнее.
API_KEY = "g4VxV9w0qMtKp1CtziWJlg"

HEADERS = {
    "apikey": API_KEY,
    "Content-Type": "application/json",
    "Client-Agent": "my-ai-brain:2.0:render"
}

# Выбираем активную текстовую модель с воркерами
def pick_model():
    try:
        r = requests.get(f"{AI_HORDE_V2}/status/models?type=text", timeout=10)
        models = r.json()
        # Сортируем по числу воркеров, берём живые
        active = [m for m in models if m.get("count", 0) > 0 and m.get("name")]
        active.sort(key=lambda x: x.get("count", 0), reverse=True)
        if active:
            return active[0]["name"]
    except Exception:
        pass
    return ""

@app.route("/chat", methods=["POST"])
def chat():
    data = request.json or {}
    user_msg = data.get("message", "")
    history = data.get("history", [])
    modes = data.get("modes", [])
    files_info = data.get("files", [])

    if not user_msg and not files_info:
        return jsonify({"error": "Пустое сообщение"}), 400

    # Системный промпт с учётом режимов
    sys_parts = ["Ты полезный ИИ-ассистент. Отвечай чётко, по делу, на языке пользователя."]
    if "reason" in modes:
        sys_parts.append("Режим Рассуждение: думай пошагово, проверяй логику.")
    if "expert" in modes:
        sys_parts.append("Режим Эксперт: давай глубокий, профессиональный ответ.")
    if "search" in modes:
        sys_parts.append("Режим Поиск: если не хватает свежих данных — отметь, что нужен веб-поиск (подключим на следующем шаге).")
    if files_info:
        names = ", ".join([f.get("name", "файл") for f in files_info])
        sys_parts.append(f"Пользователь прикрепил файлы: {names}. Пока анализ файлов подключается следующим шагом.")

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

    model = pick_model()
    payload = {
        "model": model,
        "messages": messages,
        "max_tokens": 700,
        "temperature": 0.7,
        "top_p": 0.9
    }

    try:
        r = requests.post(f"{AI_HORDE_OAI}/chat/completions", json=payload, headers=HEADERS, timeout=90)
    except Exception as e:
        return jsonify({"error": f"Сетевая ошибка: {e}"}), 500

    if r.status_code != 200:
        return jsonify({"error": f"AI Horde {r.status_code}: {r.text[:300]}"}), 500

    try:
        reply = r.json()["choices"][0]["message"]["content"].strip()
    except Exception as e:
        return jsonify({"error": f"Ошибка разбора ответа: {e}"}), 500

    return jsonify({"reply": reply})


HTML = r"""
<!DOCTYPE html>
<html lang="ru">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=no">
<meta name="theme-color" content="#0f1115">
<meta name="apple-mobile-web-app-capable" content="yes">
<title>Mira AI</title>
<style>
  * { box-sizing: border-box; }
  body {
    margin: 0; background: #0f1115; color: #eaeaea;
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
    display: flex; flex-direction: column; height: 100dvh; overflow: hidden;
  }
  header {
    display: flex; align-items: center; gap: 8px; padding: 10px 12px;
    background: #161a22; border-bottom: 1px solid #262b36;
  }
  header h1 { font-size: 17px; margin: 0; flex: 1; font-weight: 600; }
  .top-btn {
    background: #232a36; color: #ddd; border: none; padding: 8px 10px;
    border-radius: 8px; font-size: 13px; cursor: pointer;
  }
  #modes {
    display: flex; gap: 6px; padding: 8px 12px; background: #12161e;
    border-bottom: 1px solid #222733; overflow-x: auto;
  }
  .mode-chip {
    border: 1px solid #333c4d; background: transparent; color: #aab4c5;
    padding: 6px 12px; border-radius: 18px; font-size: 13px; white-space: nowrap; cursor: pointer;
  }
  .mode-chip.active { background: #2f6fed; border-color: #2f6fed; color: #fff; }
  #chat {
    flex: 1; overflow-y: auto; padding: 14px 12px; display: flex; flex-direction: column; gap: 10px;
  }
  .msg {
    max-width: 88%; padding: 10px 13px; border-radius: 16px; line-height: 1.45;
    font-size: 15px; white-space: pre-wrap; word-break: break-word;
  }
  .user { align-self: flex-end; background: #2f6fed; color: #fff; border-bottom-right-radius: 4px; }
  .bot { align-self: flex-start; background: #1c222e; color: #e8e8e8; border-bottom-left-radius: 4px; }
  .actions {
    display: flex; gap: 10px; margin-top: 6px; font-size: 12px; color: #7f8ba0; flex-wrap: wrap;
  }
  .actions span { cursor: pointer; }
  .actions span:hover { color: #fff; }
  #filesPreview {
    display: none; padding: 6px 12px; background: #161a22; border-top: 1px solid #262b36;
    font-size: 13px; color: #9fb0c9; gap: 8px; align-items: center;
  }
  footer {
    display: flex; gap: 8px; padding: 10px 12px; background: #161a22;
    border-top: 1px solid #262b36; align-items: center;
  }
  #attachBtn {
    background: #232a36; color: #fff; border: none; width: 42px; height: 42px;
    border-radius: 50%; font-size: 20px; cursor: pointer; flex-shrink: 0;
  }
  #msgInput {
    flex: 1; background: #0f1115; color: #fff; border: 1px solid #2c3444;
    border-radius: 22px; padding: 11px 14px; font-size: 15px; outline: none;
  }
  #sendBtn {
    background: #2f6fed; color: #fff; border: none; border-radius: 50%;
    width: 42px; height: 42px; font-size: 18px; cursor: pointer; flex-shrink: 0;
  }
  #sendBtn:disabled { opacity: 0.5; }
</style>
</head>
<body>

<header>
  <h1>Mira AI</h1>
  <button class="top-btn" onclick="newChat()">Новый чат</button>
  <button class="top-btn" onclick="clearMemory()">Очистить память</button>
</header>

<div id="modes">
  <button class="mode-chip" data-mode="reason" onclick="toggleMode(this)">Рассуждение</button>
  <button class="mode-chip" data-mode="search" onclick="toggleMode(this)">Поиск</button>
  <button class="mode-chip" data-mode="expert" onclick="toggleMode(this)">Эксперт</button>
</div>

<div id="chat"></div>

<div id="filesPreview"></div>

<footer>
  <input type="file" id="fileInput" multiple style="display:none" onchange="onFilesPicked(event)">
  <button id="attachBtn" onclick="document.getElementById('fileInput').click()">📎</button>
  <input id="msgInput" placeholder="Напиши сообщение..." onkeydown="if(event.key==='Enter') send()">
  <button id="sendBtn" onclick="send()">➤</button>
</footer>

<script>
let history = JSON.parse(localStorage.getItem('mira_history') || '[]');
let selectedFiles = [];

function saveHistory() {
  localStorage.setItem('mira_history', JSON.stringify(history.slice(-50)));
}

function renderHistory() {
  const chat = document.getElementById('chat');
  chat.innerHTML = '';
  history.forEach(item => renderMsg(item.role, item.content, false));
}

function renderMsg(role, text, save = true) {
  const chat = document.getElementById('chat');
  const wrap = document.createElement('div');
  wrap.style.display = 'flex';
  wrap.style.flexDirection = 'column';
  wrap.style.alignItems = role === 'user' ? 'flex-end' : 'flex-start';

  const div = document.createElement('div');
  div.className = 'msg ' + (role === 'user' ? 'user' : 'bot');
  div.innerText = text;
  wrap.appendChild(div);

  if (role === 'assistant') {
    const actions = document.createElement('div');
    actions.className = 'actions';
    actions.innerHTML = `
      <span onclick="copyText(this)">Копировать</span>
      <span onclick="speakText(this)">Озвучить</span>
      <span onclick="shareText(this)">Поделиться</span>
      <span onclick="retry()">Повторить</span>
    `;
    wrap.appendChild(actions);
  }

  chat.appendChild(wrap);
  chat.scrollTop = chat.scrollHeight;

  if (save) {
    history.push({ role, content: text });
    saveHistory();
  }
}

function toggleMode(btn) {
  btn.classList.toggle('active');
}

function getActiveModes() {
  return Array.from(document.querySelectorAll('.mode-chip.active')).map(b => b.dataset.mode);
}

function onFilesPicked(e) {
  selectedFiles = Array.from(e.target.files);
  const preview = document.getElementById('filesPreview');
  if (selectedFiles.length) {
    preview.style.display = 'flex';
    preview.innerText = 'Прикреплено: ' + selectedFiles.map(f => f.name).join(', ');
  } else {
    preview.style.display = 'none';
  }
}

async function send() {
  const input = document.getElementById('msgInput');
  const text = input.value.trim();
  if (!text && !selectedFiles.length) return;

  const filesPayload = selectedFiles.map(f => ({ name: f.name, type: f.type, size: f.size }));

  renderMsg('user', text + (filesPayload.length ? '\n📎 ' + filesPayload.map(f => f.name).join(', ') : ''));
  input.value = '';
  selectedFiles = [];
  document.getElementById('filesPreview').style.display = 'none';

  const sendBtn = document.getElementById('sendBtn');
  sendBtn.disabled = true;

  renderMsg('assistant', 'Думаю...');

  try {
    const res = await fetch('/chat', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({
        message: text,
        history: history.slice(-11, -1),
        modes: getActiveModes(),
        files: filesPayload
      })
    });
    const data = await res.json();

    const chat = document.getElementById('chat');
    chat.lastChild.remove();
    history.pop();

    if (data.reply) {
      renderMsg('assistant', data.reply);
    } else {
      renderMsg('assistant', 'Ошибка: ' + (data.error || 'неизвестно'));
    }
  } catch (err) {
    const chat = document.getElementById('chat');
    chat.lastChild.remove();
    history.pop();
    renderMsg('assistant', 'Сетевая ошибка: ' + err);
  }

  sendBtn.disabled = false;
}

function newChat() {
  history = [];
  saveHistory();
  document.getElementById('chat').innerHTML = '';
}

function clearMemory() {
  newChat();
}

function copyText(el) {
  const text = el.closest('div').previousSibling.innerText;
  navigator.clipboard.writeText(text);
}

function speakText(el) {
  const text = el.closest('div').previousSibling.innerText;
  const utt = new SpeechSynthesisUtterance(text);
  utt.lang = 'ru-RU';
  speechSynthesis.speak(utt);
}

function shareText(el) {
  const text = el.closest('div').previousSibling.innerText;
  if (navigator.share) navigator.share({ text });
  else navigator.clipboard.writeText(text);
}

function retry() {
  const lastUser = [...history].reverse().find(m => m.role === 'user');
  if (lastUser) {
    const input = document.getElementById('msgInput');
    input.value = lastUser.content;
    send();
  }
}

renderHistory();
</script>
</body>
</html>
"""

@app.route("/")
def index():
    return HTML

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=10000)
