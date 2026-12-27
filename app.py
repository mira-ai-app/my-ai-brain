import os, sqlite3, hashlib, secrets, requests, time, json, base64
from flask import Flask, request, jsonify, session, g, render_template_string
from bs4 import BeautifulSoup

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", secrets.token_hex(32))
DB = os.environ.get("DB_PATH", "mira.db")

# ---------- КОНФИГУРАЦИЯ (ключи: из Environment Variables, с fallback) ----------
INFERWAY_BASE = "https://api.inferway.ai/v1"
INFERWAY_KEY = os.environ.get("INFERWAY_API_KEY", "inferway_live_1279546b8da51ebb_1M3y-o5WXU5uiH1kD8dS4x8rTLrFsfbpSL0U9vjB9hM")
INFERWAY_MODEL = "qwen/qwen4-35b-a3b-uncensored"

DEEPSEEK_KEY = os.environ.get("DEEPSEEK_API_KEY", "")
DEEPSEEK_BASE = "https://api.deepseek.com"

QWEN_KEY = os.environ.get("QWEN_API_KEY", "")
QWEN_BASE = "https://dashscope.aliyuncs.com/compatible-mode/v1"

GEMINI_KEY = os.environ.get("GEMINI_API_KEY", "")
GEMINI_BASE = "https://generativelanguage.googleapis.com/v1beta"

AI_HORDE_IMAGE_API = "https://aihorde.net/api/v2"
AI_HORDE_KEY = os.environ.get("AI_HORDE_KEY", "g4VxV9w0qMtKp1CtziWJlg")

MUAPI_BASE = "https://api.muapi.ai/api/v1"
MUAPI_KEY = os.environ.get("MUAPI_KEY", "a82c15b833a73a5a2622d85c609f221d743ce858d1195772a1119ed25e865cfb")

ACEMUSIC_BASE = "https://api.acemusic.ai/v1"
ACEMUSIC_KEY = os.environ.get("ACEMUSIC_KEY", "acem_live_tppaDV_2vdNM1Ve8qu9f9CuqJaXLuD6P3xaz7f09Uc8")

PRESENTON_BASE = "https://api.presenton.ai/api/v3"
PRESENTON_KEY = os.environ.get("PRESENTON_KEY", "")  # если есть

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
        CREATE TABLE IF NOT EXISTS messages(id INTEGER PRIMARY KEY, chat_id INTEGER, role TEXT, content TEXT, reasoning TEXT, sources TEXT);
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
def call_deepseek(messages, model="deepseek-chat", reasoning=False):
    if not DEEPSEEK_KEY:
        return {"content": "DeepSeek API-ключ не настроен.", "reasoning": ""}
    m = "deepseek-reasoner" if reasoning else model
    try:
        r = requests.post(
            f"{DEEPSEEK_BASE}/chat/completions",
            headers={"Authorization": f"Bearer {DEEPSEEK_KEY}", "Content-Type": "application/json"},
            json={"model": m, "messages": messages, "max_tokens": 1500, "temperature": 0.7},
            timeout=120
        )
    except Exception as e:
        return {"content": f"Сетевая ошибка DeepSeek: {e}", "reasoning": ""}
    if r.status_code != 200:
        return {"content": f"DeepSeek {r.status_code}: {r.text[:200]}", "reasoning": ""}
    data = r.json()
    msg = data["choices"][0]["message"]
    return {"content": msg.get("content", "").strip(), "reasoning": msg.get("reasoning_content", "").strip()}

def call_qwen(messages):
    if not QWEN_KEY:
        return {"content": "Qwen API-ключ не настроен.", "reasoning": ""}
    try:
        r = requests.post(
            f"{QWEN_BASE}/chat/completions",
            headers={"Authorization": f"Bearer {QWEN_KEY}", "Content-Type": "application/json"},
            json={"model": "qwen-plus", "messages": messages, "max_tokens": 1500, "temperature": 0.7},
            timeout=120
        )
    except Exception as e:
        return {"content": f"Сетевая ошибка Qwen: {e}", "reasoning": ""}
    if r.status_code != 200:
        return {"content": f"Qwen {r.status_code}: {r.text[:200]}", "reasoning": ""}
    msg = r.json()["choices"][0]["message"]
    return {"content": msg.get("content", "").strip(), "reasoning": msg.get("reasoning_content", "").strip()}

def call_gemini(messages, files=None):
    if not GEMINI_KEY:
        return {"content": "Gemini API-ключ не настроен.", "reasoning": ""}
    # Используем OpenAI-совместимый эндпоинт для текста
    if not files:
        try:
            r = requests.post(
                f"{GEMINI_BASE}/openai/chat/completions",
                headers={"Authorization": f"Bearer {GEMINI_KEY}", "Content-Type": "application/json"},
                json={"model": "gemini-2.0-flash", "messages": messages, "max_tokens": 1500},
                timeout=120
            )
        except Exception as e:
            return {"content": f"Сетевая ошибка Gemini: {e}", "reasoning": ""}
        if r.status_code != 200:
            return {"content": f"Gemini {r.status_code}: {r.text[:200]}", "reasoning": ""}
        return {"content": r.json()["choices"][0]["message"]["content"].strip(), "reasoning": ""}
    # Для файлов используем нативный REST (упрощённо: только изображения)
    return {"content": "Анализ файлов через Gemini пока не реализован в этой версии.", "reasoning": ""}

def call_inferway(messages):
    if not INFERWAY_KEY:
        return {"content": "Inferway API-ключ не настроен.", "reasoning": ""}
    try:
        r = requests.post(
            f"{INFERWAY_BASE}/chat/completions",
            headers={"Authorization": f"Bearer {INFERWAY_KEY}", "Content-Type": "application/json"},
            json={"model": INFERWAY_MODEL, "messages": messages, "max_tokens": 1200, "temperature": 0.7},
            timeout=120
        )
    except Exception as e:
        return {"content": f"Сетевая ошибка Inferway: {e}", "reasoning": ""}
    if r.status_code != 200:
        return {"content": f"Inferway {r.status_code}: {r.text[:200]}", "reasoning": ""}
    msg = r.json()["choices"][0]["message"]
    return {"content": msg.get("content", "").strip(), "reasoning": msg.get("reasoning_content", "").strip()}

# ---------- ВЕБ-ПОИСК (DuckDuckGo HTML) ----------
def web_search(query, max_results=5):
    try:
        r = requests.post(
            "https://html.duckduckgo.com/html/",
            data={"q": query},
            headers={"User-Agent": "Mozilla/5.0"},
            timeout=15
        )
    except Exception:
        return []
    soup = BeautifulSoup(r.text, "html.parser")
    results = []
    for res in soup.select(".result"):
        a = res.select_one(".result__a")
        if not a: continue
        title = a.get_text(strip=True)
        href = a.get("href", "")
        snippet = res.select_one(".result__snippet")
        snippet_text = snippet.get_text(strip=True) if snippet else ""
        if href.startswith("//duckduckgo.com/l/?uddg="):
            import urllib.parse
            href = urllib.parse.unquote(href.split("uddg=")[1].split("&")[0])
        results.append({"title": title, "url": href, "snippet": snippet_text})
        if len(results) >= max_results:
            break
    return results

# ---------- ГЕНЕРАЦИЯ ----------
def generate_image_ai_horde(prompt):
    headers = {"apikey": AI_HORDE_KEY, "Content-Type": "application/json", "Client-Agent": "mira:1.0:render"}
    payload = {
        "prompt": prompt,
        "models": ["Deliberate", "DreamShaper", "Realistic Vision", "wai-nsfw-illustrious-sdxl"],
        "params": {"width": 512, "height": 512, "steps": 20},
        "nsfw": True,
        "censor_nsfw": False
    }
    try:
        r = requests.post(f"{AI_HORDE_IMAGE_API}/generate/async", json=payload, headers=headers, timeout=30)
    except Exception as e:
        return {"error": f"AI Horde: {e}"}
    if r.status_code not in (200, 202):
        return {"error": f"AI Horde {r.status_code}: {r.text[:200]}"}
    job_id = r.json().get("id")
    for _ in range(30):
        time.sleep(2)
        try:
            check = requests.get(f"{AI_HORDE_IMAGE_API}/generate/check/{job_id}", headers=headers, timeout=15).json()
            if check.get("finished"):
                st = requests.get(f"{AI_HORDE_IMAGE_API}/generate/status/{job_id}", headers=headers, timeout=15).json()
                gens = st.get("generations", [])
                if gens: return {"url": gens[0].get("img")}
        except Exception:
            continue
    return {"error": "AI Horde: превышено время ожидания."}

def generate_video_muapi(prompt):
    headers = {"x-api-key": MUAPI_KEY, "Content-Type": "application/json"}
    endpoint = "kling-4.0-text-to-video"
    payload = {"prompt": prompt, "aspect_ratio": "16:9", "duration": 5}
    try:
        r = requests.post(f"{MUAPI_BASE}/{endpoint}", json=payload, headers=headers, timeout=60)
    except Exception as e:
        return {"error": f"MuAPI: {e}"}
    if r.status_code not in (200, 201, 202):
        return {"error": f"MuAPI {r.status_code}: {r.text[:200]}"}
    data = r.json()
    req_id = data.get("request_id") or data.get("id")
    if not req_id: return {"error": "MuAPI: нет request_id."}
    for _ in range(60):
        time.sleep(3)
        try:
            st = requests.get(f"{MUAPI_BASE}/predictions/{req_id}/result", headers=headers, timeout=30).json()
            if st.get("status") == "completed":
                return {"url": st.get("outputs", [{}])[0].get("url") or st.get("output", {}).get("url")}
            if st.get("status") in ("failed", "error"):
                return {"error": f"MuAPI: {st.get('error', 'unknown')}"}
        except Exception:
            continue
    return {"error": "MuAPI: превышено время ожидания."}

def generate_music_ace(prompt):
    headers = {"Authorization": f"Bearer {ACEMUSIC_KEY}", "Content-Type": "application/json"}
    payload = {
        "capability": "song_generate",
        "params": {
            "model": "acemusic1.0",
            "caption": prompt[:2000],
            "instrumental": False
        }
    }
    try:
        r = requests.post(f"{ACEMUSIC_BASE}/tasks", json=payload, headers=headers, timeout=60)
    except Exception as e:
        return {"error": f"AceMusic: {e}"}
    if r.status_code not in (200, 201, 202):
        return {"error": f"AceMusic {r.status_code}: {r.text[:200]}"}
    data = r.json()
    task_id = data.get("task_id") or data.get("id")
    if not task_id: return {"error": f"AceMusic: нет task_id. {str(data)[:200]}"}
    for _ in range(60):
        time.sleep(3)
        try:
            st = requests.get(f"{ACEMUSIC_BASE}/tasks/{task_id}", headers=headers, timeout=30).json()
            if st.get("status") == "completed":
                songs = st.get("songs", [])
                if songs:
                    return {"url": songs[0].get("audio_url") or songs[0].get("url")}
            if st.get("status") in ("failed", "error"):
                return {"error": f"AceMusic: {st.get('error', 'unknown')}"}
        except Exception:
            continue
    return {"error": "AceMusic: превышено время ожидания."}

def generate_presentation_presenton(content):
    if not PRESENTON_KEY:
        return {"error": "Presenton API-ключ не настроен. Добавьте PRESENTON_KEY в Environment Variables."}
    headers = {"Authorization": f"Bearer {PRESENTON_KEY}", "Content-Type": "application/json"}
    payload = {"content": content}
    try:
        r = requests.post(f"{PRESENTON_BASE}/presentation/generate", json=payload, headers=headers, timeout=120)
    except Exception as e:
        return {"error": f"Presenton: {e}"}
    if r.status_code != 200:
        return {"error": f"Presenton {r.status_code}: {r.text[:200]}"}
    data = r.json()
    path = data.get("path") or data.get("presentation_url")
    if not path: return {"error": f"Presenton: нет ссылки. {str(data)[:200]}"}
    return {"url": path}

# ---------- МАРШРУТИЗАЦИЯ (РЕЖИМЫ) ----------
def route_message(messages, modes, files):
    # Эксперт: текст -> DeepSeek/Qwen, файлы -> Gemini
    if "expert" in modes:
        if files:
            return call_gemini(messages, files)
        # Для текста выбираем DeepSeek, если есть ключ, иначе Qwen, иначе Inferway
        if DEEPSEEK_KEY:
            return call_deepseek(messages, reasoning=("reason" in modes))
        if QWEN_KEY:
            return call_qwen(messages)
        return call_inferway(messages)
    # Рассуждение: DeepSeek reasoner, если есть ключ
    if "reason" in modes and DEEPSEEK_KEY:
        return call_deepseek(messages, reasoning=True)
    # Обычный режим: Inferway (безцензурная Qwen)
    return call_inferway(messages)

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
    rows = db().execute("SELECT role,content,reasoning,sources FROM messages WHERE chat_id=? ORDER BY id", (chat_id,)).fetchall()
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
    c.execute("INSERT INTO messages(chat_id,role,content) VALUES(?,?,?)",
              (chat_id, "user", text + (("\n[Файлы: " + ", ".join(f.get("name","") for f in files) + "]") if files else "")))
    c.commit()

    # Поиск в интернете, если включён режим
    sources = []
    if "search" in modes and text:
        sources = web_search(text, 5)

    hist = c.execute("SELECT role,content FROM messages WHERE chat_id=? ORDER BY id DESC LIMIT 12", (chat_id,)).fetchall()
    msgs = [{"role": r["role"], "content": r["content"]} for r in reversed(hist)]
    if sources:
        ctx = "\n".join([f"- {s['title']}: {s['snippet']} ({s['url']})" for s in sources])
        msgs.insert(0, {"role": "system", "content": f"Вот результаты веб-поиска по запросу пользователя:\n{ctx}\nИспользуй их, если они релевантны."})

    result = route_message(msgs, modes, files)
    reply = result.get("content", "")
    reasoning = result.get("reasoning", "")
    c.execute("INSERT INTO messages(chat_id,role,content,reasoning,sources) VALUES(?,?,?,?,?)",
              (chat_id, "assistant", reply, reasoning, json.dumps(sources, ensure_ascii=False)))
    c.commit()
    return jsonify({"reply": reply, "reasoning": reasoning, "sources": sources, "chat_id": chat_id})

@app.route("/api/generate", methods=["POST"])
def api_generate():
    u = me()
    if not u: return jsonify({"error": "auth"}), 401
    d = request.json or {}
    kind = d.get("kind", "image")
    prompt = d.get("prompt", "").strip()
    if not prompt: return jsonify({"error": "Нужен промпт"}), 400
    if kind == "image":
        res = generate_image_ai_horde(prompt)
    elif kind == "video":
        res = generate_video_muapi(prompt)
    elif kind == "music":
        res = generate_music_ace(prompt)
    elif kind == "presentation":
        res = generate_presentation_presenton(prompt)
    else:
        res = {"error": "Неизвестный тип генерации."}
    if "error" in res:
        return jsonify({"error": res["error"]}), 500
    return jsonify({"url": res.get("url")})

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
  --muted:#8b97aa; --blue:#2f6fed;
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
  align-items:center;
}
.actions svg{width:18px;height:18px;stroke:currentColor;fill:none;cursor:pointer;vertical-align:middle}
.reasoning-box, .sources-box{
  align-self:flex-start; max-width:88%; border:1px dashed var(--line);
  border-radius:10px; padding:6px 10px; margin-top:4px; font-size:13px; color:var(--muted);
  cursor:pointer;
}
.reasoning-box summary, .sources-box summary{list-style:none;display:flex;align-items:center;gap:6px}
.reasoning-box summary::-webkit-details-marker, .sources-box summary::-webkit-details-marker{display:none}
.reasoning-box pre, .sources-box pre{white-space:pre-wrap;margin:6px 0 0;color:var(--text);font-size:13px}
.sources-box a{color:var(--blue);display:block;margin:4px 0}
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
  background:transparent; border:1px solid var(--line); color:var(--text);
  display:flex;align-items:center;justify-content:center;cursor:pointer;
}
.icon svg{width:20px;height:20px;stroke:currentColor;fill:none}
#plusMenu{
  position:absolute; right:12px; bottom:62px; background:var(--panel);
  border:1px solid var(--line); border-radius:12px; padding:6px;
  display:none; z-index:20;
}
#plusMenu button{
  display:block; width:100%; margin:3px 0; background:transparent;
  color:var(--text); text-align:left; border:none; cursor:pointer;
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
    <button class="icon ghost" onclick="toggleSidebar()">
      <svg viewBox="0 0 24 24"><line x1="3" y1="6" x2="21" y2="6"/><line x1="3" y1="12" x2="21" y2="12"/><line x1="3" y1="18" x2="21" y2="18"/></svg>
    </button>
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
    <button class="icon" onclick="document.getElementById('fileInput').click()">
      <svg viewBox="0 0 24 24"><path d="M21.44 11.05l-9.19 9.19a6 6 0 01-8.49-8.49l9.19-9.19a4 4 0 015.66 5.66l-9.2 9.19a2 2 0 01-2.83-2.83l8.49-8.48"/></svg>
    </button>
    <button class="icon" onclick="togglePlus()">
      <svg viewBox="0 0 24 24"><line x1="12" y1="5" x2="12" y2="19"/><line x1="5" y1="12" x2="19" y2="12"/></svg>
    </button>
    <input id="msgInput" placeholder="Введите текст" onkeydown="if(event.key==='Enter')send()">
    <button class="icon" onclick="startVoice()">
      <svg viewBox="0 0 24 24"><path d="M12 1a3 3 0 00-3 3v8a3 3 0 006 0V4a3 3 0 00-3-3z"/><path d="M19 10v2a7 7 0 01-14 0v-2"/><line x1="12" y1="19" x2="12" y2="23"/><line x1="8" y1="23" x2="16" y2="23"/></svg>
    </button>
    <button class="icon" onclick="send()">
      <svg viewBox="0 0 24 24"><line x1="22" y1="2" x2="11" y2="13"/><polygon points="22 2 15 22 11 13 2 9 22 2"/></svg>
    </button>
  </footer>

  <div id="plusMenu">
    <button onclick="promptGenerate('image')">Создать фото</button>
    <button onclick="promptGenerate('video')">Создать видео</button>
    <button onclick="promptGenerate('music')">Создать музыку</button>
    <button onclick="promptGenerate('presentation')">Создать презентацию</button>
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
  const r = await fetch(url, {headers: {'Content-Type': 'application/json'}, ...opt});
  return r.json();
}

async function register() {
  const r = await api('/api/register', {method:'POST', body: JSON.stringify({email: email.value, password: password.value})});
  if (r.error) authErr.innerText = r.error; else init();
}
async function login() {
  const r = await api('/api/login', {method:'POST', body: JSON.stringify({email: email.value, password: password.value})});
  if (r.error) authErr.innerText = r.error; else init();
}
async function logout() { await api('/api/logout', {method:'POST'}); location.reload(); }

async function init() {
  const r = await api('/api/me');
  if (!r.user) return;
  auth.classList.add('hidden'); app.classList.remove('hidden');
  profileEmail.innerText = r.user.email; applySettings(r.settings); loadChats();
}
function applySettings(s) {
  if (!s) return;
  document.body.dataset.theme = s.theme || 'dark';
  document.getElementById('chat').style.fontSize = (s.font_size || 15) + 'px';
  setLang.value = s.lang || 'ru'; setTheme.value = s.theme || 'dark';
  setFont.value = s.font_size || 15; setVoice.value = s.voice || 'ru-RU';
}
function openSettings() { settings.style.display = 'flex'; }
function closeSettings() { settings.style.display = 'none'; }
async function saveSettings() {
  await api('/api/settings', {method:'POST', body: JSON.stringify({lang: setLang.value, theme: setTheme.value, font_size: setFont.value, voice: setVoice.value, limits: '{}'})});
  closeSettings(); init();
}
function toggleSidebar() { sidebar.classList.toggle('open'); }

async function loadChats() {
  const r = await api('/api/chats');
  chatList.innerHTML = '';
  r.chats.forEach(c => {
    const d = document.createElement('div'); d.className = 'chatItem';
    d.innerText = c.title; d.onclick = () => openChat(c.id); chatList.appendChild(d);
  });
}
async function newChat() {
  const r = await api('/api/chats', {method:'POST', body: JSON.stringify({title: 'Новый чат'})});
  currentChat = r.id; chat.innerHTML = ''; loadChats(); sidebar.classList.remove('open');
}
async function openChat(id) {
  currentChat = id; const r = await api('/api/chat/' + id);
  chat.innerHTML = '';
  r.messages.forEach(m => addMsg(m.role, m.content, false, m.reasoning, m.sources));
  sidebar.classList.remove('open');
}

function addMsg(role, text, save = true, reasoning = '', sources = null) {
  const w = document.createElement('div');
  w.style.display = 'flex'; w.style.flexDirection = 'column';
  w.style.alignItems = role === 'user' ? 'flex-end' : 'flex-start';
  const d = document.createElement('div');
  d.className = 'msg ' + (role === 'user' ? 'user' : 'bot');
  d.innerText = text; w.appendChild(d);

  if (role === 'assistant') {
    // Блок рассуждения (если есть)
    if (reasoning) {
      const det = document.createElement('details');
      det.className = 'reasoning-box';
      det.innerHTML = '<summary>🧠 Рассуждение <span style="font-size:10px">▼</span></summary><pre>' + escapeHtml(reasoning) + '</pre>';
      w.appendChild(det);
    }
    // Блок источников (если есть)
    if (sources && sources.length) {
      const det = document.createElement('details');
      det.className = 'sources-box';
      const list = sources.map(s => '<a href="' + s.url + '" target="_blank">' + escapeHtml(s.title) + '</a>').join('');
      det.innerHTML = '<summary>🌐 Веб-сайты (' + sources.length + ') <span style="font-size:10px">▼</span></summary>' + list;
      w.appendChild(det);
    }
    // Иконки действий (монохромные SVG)
    const actions = document.createElement('div');
    actions.className = 'actions';
    actions.innerHTML = `
      <svg onclick="copyT(this)" viewBox="0 0 24 24"><rect x="9" y="9" width="13" height="13" rx="2"/><path d="M5 15H4a2 2 0 01-2-2V4a2 2 0 012-2h9a2 2 0 012 2v1"/></svg>
      <svg onclick="speakT(this)" viewBox="0 0 24 24"><polygon points="11 5 6 9 2 9 2 15 6 15 11 19 11 5"/><path d="M15.54 8.46a5 5 0 010 7.07"/><path d="M19.07 4.93a10 10 0 010 14.14"/></svg>
      <svg onclick="shareT(this)" viewBox="0 0 24 24"><circle cx="18" cy="5" r="3"/><circle cx="6" cy="12" r="3"/><circle cx="18" cy="19" r="3"/><line x1="8.59" y1="13.51" x2="15.42" y2="17.49"/><line x1="15.41" y1="6.51" x2="8.59" y2="10.49"/></svg>
    `;
    w.appendChild(actions);
  }
  chat.appendChild(w); chat.scrollTop = chat.scrollHeight;
}
function escapeHtml(t) {
  return t.replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;');
}
function toggleMode(b) { b.classList.toggle('active'); }
function getModes() { return [...document.querySelectorAll('.chip.active')].map(b => b.dataset.mode); }
function pickFiles(e) {
  selectedFiles = [...e.target.files];
  filesPreview.innerText = selectedFiles.length ? 'Прикреплено: ' + selectedFiles.map(f => f.name).join(', ') : '';
}

async function send() {
  const t = msgInput.value.trim();
  if (!t && !selectedFiles.length) return;
  addMsg('user', t + (selectedFiles.length ? '\n📎 ' + selectedFiles.map(f => f.name).join(', ') : ''));
  msgInput.value = ''; let filesMeta = selectedFiles.map(f => ({name:f.name,type:f.type,size:f.size}));
  selectedFiles = []; filesPreview.innerText = '';
  addMsg('assistant', 'Думаю...');
  const r = await api('/api/chat', {method:'POST', body: JSON.stringify({chat_id: currentChat, message: t, modes: getModes(), files: filesMeta})});
  chat.lastChild.remove();
  addMsg('assistant', r.reply || ('Ошибка: ' + (r.error || '?')), true, r.reasoning || '', r.sources || null);
  if (!currentChat && r.chat_id) { currentChat = r.chat_id; loadChats(); }
}

function copyT(el) { const t = el.closest('div').parentElement.querySelector('.msg').innerText; navigator.clipboard.writeText(t); }
function speakT(el) { const t = el.closest('div').parentElement.querySelector('.msg').innerText; const u = new SpeechSynthesisUtterance(t); u.lang = setVoice.value; speechSynthesis.speak(u); }
function shareT(el) { const t = el.closest('div').parentElement.querySelector('.msg').innerText; if (navigator.share) navigator.share({text: t}); else navigator.clipboard.writeText(t); }

function togglePlus() { plusMenu.style.display = plusMenu.style.display === 'block' ? 'none' : 'block'; }
function promptGenerate(kind) {
  plusMenu.style.display = 'none';
  const labels = {image:'Опишите картинку:', video:'Опишите видео:', music:'Опишите музыку:', presentation:'Опишите презентацию:'};
  const p = prompt(labels[kind] || 'Введите промпт:');
  if (!p) return;
  addMsg('assistant', 'Генерирую (' + kind + ')...');
  api('/api/generate', {method:'POST', body: JSON.stringify({prompt: p, kind})}).then(r => {
    chat.lastChild.remove();
    if (r.url) {
      const w = document.createElement('div'); w.className = 'msg bot';
      w.innerHTML = '<a href="' + r.url + '" target="_blank">Открыть результат</a>';
      chat.appendChild(w); chat.scrollTop = chat.scrollHeight;
    } else { addMsg('assistant', 'Ошибка генерации: ' + (r.error || '?')); }
  });
}
function startVoice() {
  const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (!SR) return alert('Голосовой ввод не поддерживается.');
  recognition = new SR(); recognition.lang = setVoice.value;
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
