import os, sqlite3, hashlib, secrets, requests, time
from flask import Flask, request, jsonify, session, g, render_template_string

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", secrets.token_hex(32))
DB = os.environ.get("DB_PATH", "mira.db")

INFERWAY_BASE = "https://api.inferway.ai/v1"
INFERWAY_KEY = os.environ.get("INFERWAY_API_KEY", "")
INFERWAY_MODEL = "qwen/qwen4-35b-a3b-uncensored"

MUAPI_BASE = "https://api.muapi.ai"
MUAPI_KEY = os.environ.get("MUAPI_KEY", "")

# ---------- БАЗА ДАННЫХ ----------
def db():
    if "db" not in g:
        g.db = sqlite3.connect(DB)
        g.db.row_factory = sqlite3.Row
    return g.db

@app.teardown_appcontext
def close_db(e=None):
    d = g.pop("db", None)
    if d: d.close()

def init_db():
    with sqlite3.connect(DB) as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY, email TEXT UNIQUE, pw TEXT);
        CREATE TABLE IF NOT EXISTS settings(user_id INTEGER PRIMARY KEY, lang TEXT DEFAULT 'ru', theme TEXT DEFAULT 'dark', font_size INTEGER DEFAULT 15, voice TEXT DEFAULT 'ru-RU', limits TEXT DEFAULT '{}');
        CREATE TABLE IF NOT EXISTS chats(id INTEGER PRIMARY KEY, user_id INTEGER, title TEXT);
        CREATE TABLE IF NOT EXISTS messages(id INTEGER PRIMARY KEY, chat_id INTEGER, role TEXT, content TEXT);
        """)
init_db()

def hash_pw(pw, salt=None):
    salt = salt or secrets.token_hex(16)
    return salt + ":" + hashlib.sha256((salt + pw).encode()).hexdigest()

def check_pw(pw, stored):
    salt, h = stored.split(":", 1)
    return hashlib.sha256((salt + pw).encode()).hexdigest() == h

def me():
    uid = session.get("uid")
    if not uid: return None
    return db().execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()

# ---------- ВЫЗОВ МОДЕЛЕЙ ----------
def call_inferway(messages, modes):
    sys = "Ты полезный ассистент. Отвечай на языке пользователя."
    if "reason" in modes: sys += " Думай пошагово, проверяй логику."
    if "expert" in modes: sys += " Давай глубокий профессиональный ответ."
    if "search" in modes: sys += " Если нужны свежие данные, скажи, что веб-поиск пока не подключён."
    msgs = [{"role": "system", "content": sys}] + messages[-12:]

    if not INFERWAY_KEY:
        return "Inferway API-ключ не настроен. Добавьте INFERWAY_API_KEY в Environment Variables на Render."
    try:
        r = requests.post(
            f"{INFERWAY_BASE}/chat/completions",
            headers={
                "Authorization": f"Bearer {INFERWAY_KEY}",
                "Content-Type": "application/json"
            },
            json={
                "model": INFERWAY_MODEL,
                "messages": msgs,
                "max_tokens": 800,
                "temperature": 0.7
            },
            timeout=120
        )
    except Exception as e:
        return f"Сетевая ошибка Inferway: {e}"
    if r.status_code != 200:
        return f"Inferway {r.status_code}: {r.text[:300]}"
    try:
        return r.json()["choices"][0]["message"]["content"].strip()
    except Exception:
        return "Ошибка разбора ответа Inferway."

def generate_media(prompt, kind="image"):
    if not MUAPI_KEY:
        return {"error": "MuAPI-ключ не настроен. Добавьте MUAPI_KEY на Render."}

    if kind == "image":
        endpoint = "nano-banana-2"
    else:
        endpoint = "kling-video"

    headers = {
        "x-api-key": MUAPI_KEY,
        "Content-Type": "application/json"
    }
    payload = {
        "prompt": prompt,
        "aspect_ratio": "1:1" if kind == "image" else "16:9"
    }

    try:
        r = requests.post(f"{MUAPI_BASE}/api/v1/{endpoint}", json=payload, headers=headers, timeout=60)
    except Exception as e:
        return {"error": f"Сетевая ошибка MuAPI: {e}"}
    if r.status_code not in (200, 201, 202):
        return {"error": f"MuAPI {r.status_code}: {r.text[:300]}"}
    data = r.json()
    request_id = data.get("request_id") or data.get("id")
    if not request_id:
        return {"error": f"MuAPI не вернул request_id. Ответ: {str(data)[:200]}"}

    for _ in range(30):
        time.sleep(2)
        try:
            st = requests.get(f"{MUAPI_BASE}/api/v1/predictions/{request_id}/result", headers=headers, timeout=30).json()
        except Exception:
            continue
        status = st.get("status")
        if status == "completed":
            url = st.get("output", {}).get("url") or st.get("result", {}).get("url")
            return {"url": url}
        if status in ("failed", "error"):
            return {"error": f"Генерация не удалась: {st.get('error', 'unknown')}"}
    return {"error": "Превышено время ожидания генерации."}

# ---------- МАРШРУТЫ ----------
@app.route("/api/register", methods=["POST"])
def register():
    d = request.json or {}
    email, pw = d.get("email", "").strip().lower(), d.get("password", "")
    if not email or len(pw) < 6:
        return jsonify({"error": "Нужен email и пароль от 6 символов"}), 400
    try:
        c = db()
        c.execute("INSERT INTO users(email,pw) VALUES(?,?)", (email, hash_pw(pw)))
        c.commit()
        uid = c.execute("SELECT id FROM users WHERE email=?", (email,)).fetchone()["id"]
        c.execute("INSERT OR IGNORE INTO settings(user_id) VALUES(?)", (uid,))
        c.commit()
        session["uid"] = uid
        return jsonify({"ok": True})
    except sqlite3.IntegrityError:
        return jsonify({"error": "Такой email уже есть"}), 400

@app.route("/api/login", methods=["POST"])
def login():
    d = request.json or {}
    u = db().execute("SELECT * FROM users WHERE email=?", (d.get("email", "").strip().lower(),)).fetchone()
    if not u or not check_pw(d.get("password", ""), u["pw"]):
        return jsonify({"error": "Неверный email или пароль"}), 401
    session["uid"] = u["id"]
    return jsonify({"ok": True})

@app.route("/api/logout", methods=["POST"])
def logout():
    session.clear()
    return jsonify({"ok": True})

@app.route("/api/me")
def api_me():
    u = me()
    if not u: return jsonify({"user": None})
    s = db().execute("SELECT * FROM settings WHERE user_id=?", (u["id"],)).fetchone()
    return jsonify({"user": {"email": u["email"]}, "settings": dict(s) if s else {}})

@app.route("/api/settings", methods=["POST"])
def api_settings():
    u = me()
    if not u: return jsonify({"error": "auth"}), 401
    d = request.json or {}
    db().execute(
        "UPDATE settings SET lang=?, theme=?, font_size=?, voice=?, limits=? WHERE user_id=?",
        (d.get("lang", "ru"), d.get("theme", "dark"), int(d.get("font_size", 15)),
         d.get("voice", "ru-RU"), str(d.get("limits", "{}")), u["id"])
    )
    db().commit()
    return jsonify({"ok": True})

@app.route("/api/chats", methods=["GET", "POST"])
def api_chats():
    u = me()
    if not u: return jsonify({"error": "auth"}), 401
    if request.method == "POST":
        d = request.json or {}
        c = db()
        c.execute("INSERT INTO chats(user_id,title) VALUES(?,?)", (u["id"], d.get("title", "Новый чат")))
        c.commit()
        return jsonify({"id": c.execute("SELECT last_insert_rowid()").fetchone()[0]})
    rows = db().execute("SELECT id,title FROM chats WHERE user_id=? ORDER BY id DESC", (u["id"],)).fetchall()
    return jsonify({"chats": [dict(r) for r in rows]})

@app.route("/api/chat/<int:chat_id>")
def api_chat_get(chat_id):
    u = me()
    if not u: return jsonify({"error": "auth"}), 401
    rows = db().execute("SELECT role,content FROM messages WHERE chat_id=? ORDER BY id", (chat_id,)).fetchall()
    return jsonify({"messages": [dict(r) for r in rows]})

@app.route("/api/chat", methods=["POST"])
def api_chat():
    u = me()
    if not u: return jsonify({"error": "auth"}), 401
    d = request.json or {}
    chat_id = d.get("chat_id")
    text = d.get("message", "").strip()
    modes = d.get("modes", [])
    files = d.get("files", [])
    if not chat_id:
        c = db()
        c.execute("INSERT INTO chats(user_id,title) VALUES(?,?)", (u["id"], text[:30] or "Новый чат"))
        c.commit()
        chat_id = c.execute("SELECT last_insert_rowid()").fetchone()[0]
    if not text and not files:
        return jsonify({"error": "Пустое сообщение"}), 400

    c = db()
    c.execute(
        "INSERT INTO messages(chat_id,role,content) VALUES(?,?,?)",
        (chat_id, "user", text + (("\n[Файлы: " + ", ".join(f.get("name", "") for f in files) + "]") if files else ""))
    )
    c.commit()
    hist = c.execute("SELECT role,content FROM messages WHERE chat_id=? ORDER BY id DESC LIMIT 12", (chat_id,)).fetchall()
    msgs = [{"role": r["role"], "content": r["content"]} for r in reversed(hist)]
    reply = call_inferway(msgs, modes)
    c.execute("INSERT INTO messages(chat_id,role,content) VALUES(?,?,?)", (chat_id, "assistant", reply))
    c.commit()
    return jsonify({"reply": reply, "chat_id": chat_id})

@app.route("/api/generate", methods=["POST"])
def api_generate():
    u = me()
    if not u: return jsonify({"error": "auth"}), 401
    d = request.json or {}
    prompt = d.get("prompt", "").strip()
    kind = d.get("kind", "image")
    if not prompt:
        return jsonify({"error": "Нужен промпт"}), 400
    result = generate_media(prompt, kind)
    if "error" in result:
        return jsonify({"error": result["error"]}), 500
    return jsonify({"url": result.get("url")})

# ---------- ИНТЕРФЕЙС ----------
HTML = r"""
<!DOCTYPE html>
<html lang="ru">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=no">
<title>Mira AI</title>
<style>
:root{
  --bg:#0f1115; --panel:#161a22; --line:#262b36; --text:#eaeaea;
  --muted:#8b97aa; --blue:#2f6fed; --red:#c0392b;
}
body[data-theme="light"]{
  --bg:#f5f6fa; --panel:#ffffff; --line:#ddd; --text:#111; --muted:#666;
}
body[data-theme="beige"]{
  --bg:#f3ead8; --panel:#fff8ea; --line:#d8c7a8; --text:#2b2115; --muted:#7a6a55;
}
*{box-sizing:border-box}
body{
  margin:0; background:var(--bg); color:var(--text);
  font-family:system-ui,-apple-system,sans-serif;
  height:100dvh; display:flex; flex-direction:column; overflow:hidden;
}
.hidden{display:none!important}
input,button,select{font:inherit}
input,select{
  width:100%; padding:11px; margin:6px 0; border-radius:10px;
  border:1px solid var(--line); background:var(--bg); color:var(--text);
}
button{
  padding:10px 14px; border:0; border-radius:10px;
  background:var(--blue); color:#fff; cursor:pointer;
}
button.ghost{
  background:var(--panel); color:var(--text); border:1px solid var(--line);
}
#auth{
  max-width:360px; margin:60px auto; padding:20px;
  background:var(--panel); border:1px solid var(--line); border-radius:16px;
}
#app{display:flex;flex-direction:column;height:100dvh}
header{
  display:flex; gap:8px; align-items:center; padding:10px;
  background:var(--panel); border-bottom:1px solid var(--line);
}
header h1{font-size:17px;margin:0;flex:1}
#sidebar{
  position:fixed; inset:0 auto 0 0; width:280px; background:var(--panel);
  border-right:1px solid var(--line); padding:12px;
  transform:translateX(-100%); transition:.2s; z-index:10;
  display:flex; flex-direction:column; gap:8px;
}
#sidebar.open{transform:none}
#chatList{flex:1;overflow:auto;display:flex;flex-direction:column;gap:6px}
.chatItem{
  padding:9px; border:1px solid var(--line); border-radius:9px;
  cursor:pointer; font-size:14px;
}
#chat{
  flex:1; overflow:auto; padding:12px;
  display:flex; flex-direction:column; gap:8px;
}
.msg{
  max-width:88%; padding:9px 12px; border-radius:14px;
  white-space:pre-wrap; line-height:1.4;
}
.user{align-self:flex-end;background:var(--blue);color:#fff}
.bot{align-self:flex-start;background:var(--panel);border:1px solid var(--line)}
.actions{
  display:flex; gap:10px; font-size:12px; color:var(--muted); margin-top:4px;
}
.actions span{cursor:pointer}
#modes{
  display:flex; gap:6px; padding:8px 12px;
  background:var(--panel); border-top:1px solid var(--line); overflow:auto;
}
.chip{
  border:1px solid var(--line); background:transparent; color:var(--text);
  border-radius:18px; padding:6px 11px; font-size:13px; white-space:nowrap;
}
.chip.active{background:var(--blue);border-color:var(--blue);color:#fff}
footer{
  display:flex; gap:6px; padding:8px;
  background:var(--panel); border-top:1px solid var(--line); align-items:center;
}
footer input{flex:1;margin:0}
.icon{
  width:40px; height:40px; border-radius:50%; padding:0; font-size:18px; flex:0 0 auto;
}
#plusMenu{
  position:absolute; right:12px; bottom:62px; background:var(--panel);
  border:1px solid var(--line); border-radius:12px; padding:6px;
  display:none; z-index:20;
}
#plusMenu button{
  display:block; width:100%; margin:3px 0; background:transparent;
  color:var(--text); text-align:left;
}
#settings{
  position:fixed; inset:0; background:rgba(0,0,0,.5);
  display:none; align-items:center; justify-content:center; z-index:30;
}
#settings .box{
  width:90%; max-width:380px; background:var(--panel);
  border:1px solid var(--line); border-radius:16px; padding:16px;
}
#filesPreview{padding:6px 12px;font-size:13px;color:var(--muted)}
</style>
</head>
<body data-theme="dark">

<div id="auth">
  <h2>Mira AI</h2>
  <input id="email" placeholder="Email" autocomplete="email">
  <input id="password" type="password" placeholder="Пароль" autocomplete="current-password">
  <button onclick="register()">Регистрация</button>
  <button class="ghost" onclick="login()">Вход</button>
  <p id="authErr" style="color:#f66"></p>
</div>

<div id="app" class="hidden">
  <header>
    <button class="icon ghost" onclick="toggleSidebar()">☰</button>
    <h1>Mira AI</h1>
    <button class="ghost" onclick="openSettings()">⚙</button>
    <button class="ghost" onclick="logout()">Выйти</button>
  </header>

  <div id="sidebar">
    <b>Профиль</b>
    <div id="profileEmail" style="color:var(--muted);font-size:13px"></div>
    <button onclick="newChat()">+ Новый чат</button>
    <div id="chatList"></div>
    <button class="ghost" onclick="openSettings()">Настройки</button>
  </div>

  <div id="chat"></div>
  <div id="filesPreview"></div>

  <div id="modes">
    <button class="chip" data-mode="reason" onclick="toggleMode(this)">🧠 Рассуждение</button>
    <button class="chip" data-mode="search" onclick="toggleMode(this)">🔎 Поиск</button>
    <button class="chip" data-mode="expert" onclick="toggleMode(this)">🎓 Эксперт</button>
  </div>

  <footer>
    <input type="file" id="fileInput" multiple style="display:none" onchange="pickFiles(event)">
    <button class="icon ghost" onclick="document.getElementById('fileInput').click()">📎</button>
    <button class="icon ghost" onclick="togglePlus()">+</button>
    <input id="msgInput" placeholder="Введите текст" onkeydown="if(event.key==='Enter')send()">
    <button class="icon ghost" onclick="startVoice()">🎤</button>
    <button class="icon" onclick="send()">➤</button>
  </footer>

  <div id="plusMenu">
    <button onclick="promptGenerate('image')">Создать фото</button>
    <button onclick="promptGenerate('video')">Создать видео</button>
    <button onclick="alert('Создать презентацию: подключается отдельно')">Создать презентацию</button>
    <button onclick="alert('Создать файл: подключается отдельно')">Создать файл</button>
  </div>
</div>

<div id="settings">
  <div class="box">
    <h3>Настройки</h3>
    <label>Язык
      <select id="setLang">
        <option value="ru">Русский</option>
        <option value="en">English</option>
      </select>
    </label>
    <label>Тема
      <select id="setTheme">
        <option value="dark">Тёмная</option>
        <option value="light">Светлая</option>
        <option value="beige">Бежевая</option>
      </select>
    </label>
    <label>Размер шрифта
      <input id="setFont" type="number" min="12" max="22" value="15">
    </label>
    <label>Голос
      <select id="setVoice">
        <option value="ru-RU">Mira (ru-RU)</option>
        <option value="en-US">Echo (en-US)</option>
      </select>
    </label>
    <button onclick="saveSettings()">Сохранить</button>
    <button class="ghost" onclick="closeSettings()">Назад</button>
  </div>
</div>

<script>
let currentChat = null;
let selectedFiles = [];
let recognition = null;

async function api(url, opt = {}) {
  const r = await fetch(url, {
    headers: {'Content-Type': 'application/json'},
    ...opt
  });
  return r.json();
}

async function register() {
  const r = await api('/api/register', {
    method: 'POST',
    body: JSON.stringify({email: email.value, password: password.value})
  });
  if (r.error) authErr.innerText = r.error;
  else init();
}

async function login() {
  const r = await api('/api/login', {
    method: 'POST',
    body: JSON.stringify({email: email.value, password: password.value})
  });
  if (r.error) authErr.innerText = r.error;
  else init();
}

async function logout() {
  await api('/api/logout', {method: 'POST'});
  location.reload();
}

async function init() {
  const r = await api('/api/me');
  if (!r.user) return;
  auth.classList.add('hidden');
  app.classList.remove('hidden');
  profileEmail.innerText = r.user.email;
  applySettings(r.settings);
  loadChats();
}

function applySettings(s) {
  if (!s) return;
  document.body.dataset.theme = s.theme || 'dark';
  document.getElementById('chat').style.fontSize = (s.font_size || 15) + 'px';
  setLang.value = s.lang || 'ru';
  setTheme.value = s.theme || 'dark';
  setFont.value = s.font_size || 15;
  setVoice.value = s.voice || 'ru-RU';
}

function openSettings() { settings.style.display = 'flex'; }
function closeSettings() { settings.style.display = 'none'; }

async function saveSettings() {
  await api('/api/settings', {
    method: 'POST',
    body: JSON.stringify({
      lang: setLang.value,
      theme: setTheme.value,
      font_size: setFont.value,
      voice: setVoice.value,
      limits: '{}'
    })
  });
  closeSettings();
  init();
}

function toggleSidebar() { sidebar.classList.toggle('open'); }

async function loadChats() {
  const r = await api('/api/chats');
  chatList.innerHTML = '';
  r.chats.forEach(c => {
    const d = document.createElement('div');
    d.className = 'chatItem';
    d.innerText = c.title;
    d.onclick = () => openChat(c.id);
    chatList.appendChild(d);
  });
}

async function newChat() {
  const r = await api('/api/chats', {
    method: 'POST',
    body: JSON.stringify({title: 'Новый чат'})
  });
  currentChat = r.id;
  chat.innerHTML = '';
  loadChats();
  sidebar.classList.remove('open');
}

async function openChat(id) {
  currentChat = id;
  const r = await api('/api/chat/' + id);
  chat.innerHTML = '';
  r.messages.forEach(m => addMsg(m.role, m.content, false));
  sidebar.classList.remove('open');
}

function addMsg(role, text, save = true) {
  const w = document.createElement('div');
  w.style.display = 'flex';
  w.style.flexDirection = 'column';
  w.style.alignItems = role === 'user' ? 'flex-end' : 'flex-start';

  const d = document.createElement('div');
  d.className = 'msg ' + (role === 'user' ? 'user' : 'bot');
  d.innerText = text;
  w.appendChild(d);

  if (role === 'assistant') {
    const a = document.createElement('div');
    a.className = 'actions';
    a.innerHTML = '<span onclick="copyT(this)">Копировать</span>' +
                  '<span onclick="speakT(this)">Озвучить</span>' +
                  '<span onclick="shareT(this)">Поделиться</span>';
    w.appendChild(a);
  }

  chat.appendChild(w);
  chat.scrollTop = chat.scrollHeight;
}

function toggleMode(b) { b.classList.toggle('active'); }

function getModes() {
  return [...document.querySelectorAll('.chip.active')].map(b => b.dataset.mode);
}

function pickFiles(e) {
  selectedFiles = [...e.target.files];
  filesPreview.innerText = selectedFiles.length
    ? 'Прикреплено: ' + selectedFiles.map(f => f.name).join(', ')
    : '';
}

async function send() {
  const t = msgInput.value.trim();
  if (!t && !selectedFiles.length) return;

  addMsg('user', t + (selectedFiles.length ? '\n📎 ' + selectedFiles.map(f => f.name).join(', ') : ''));
  msgInput.value = '';
  let filesMeta = selectedFiles.map(f => ({name: f.name, type: f.type, size: f.size}));
  selectedFiles = [];
  filesPreview.innerText = '';

  addMsg('assistant', 'Думаю...');
  const r = await api('/api/chat', {
    method: 'POST',
    body: JSON.stringify({
      chat_id: currentChat,
      message: t,
      modes: getModes(),
      files: filesMeta
    })
  });
  chat.lastChild.remove();
  addMsg('assistant', r.reply || ('Ошибка: ' + (r.error || '?')));
  if (!currentChat && r.chat_id) {
    currentChat = r.chat_id;
    loadChats();
  }
}

function copyT(el) {
  navigator.clipboard.writeText(el.closest('div').previousSibling.innerText);
}

function speakT(el) {
  const u = new SpeechSynthesisUtterance(el.closest('div').previousSibling.innerText);
  u.lang = setVoice.value;
  speechSynthesis.speak(u);
}

function shareT(el) {
  const t = el.closest('div').previousSibling.innerText;
  if (navigator.share) navigator.share({text: t});
  else navigator.clipboard.writeText(t);
}

function togglePlus() {
  plusMenu.style.display = plusMenu.style.display === 'block' ? 'none' : 'block';
}

function promptGenerate(kind) {
  plusMenu.style.display = 'none';
  const p = prompt(kind === 'image' ? 'Опишите картинку:' : 'Опишите видео:');
  if (!p) return;
  addMsg('assistant', 'Генерирую...');
  api('/api/generate', {
    method: 'POST',
    body: JSON.stringify({prompt: p, kind})
  }).then(r => {
    chat.lastChild.remove();
    if (r.url) {
      const w = document.createElement('div');
      w.className = 'msg bot';
      w.innerHTML = '<a href="' + r.url + '" target="_blank">Открыть результат</a>';
      chat.appendChild(w);
      chat.scrollTop = chat.scrollHeight;
    } else {
      addMsg('assistant', 'Ошибка генерации: ' + (r.error || '?'));
    }
  });
}

function startVoice() {
  const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (!SR) return alert('Голосовой ввод не поддерживается этим браузером.');
  recognition = new SR();
  recognition.lang = setVoice.value;
  recognition.onresult = e => { msgInput.value = e.results[0][0].transcript; };
  recognition.start();
}

init();
</script>
</body>
</html>
"""

@app.route("/")
def index():
    return render_template_string(HTML)

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 10000)))
