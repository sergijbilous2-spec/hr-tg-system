import hashlib
import hmac
import json
import os
import re
import shutil
from datetime import datetime
from typing import List

from dotenv import load_dotenv
from fastapi import FastAPI, Request, Form, UploadFile, File
from fastapi.responses import HTMLResponse, RedirectResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

load_dotenv()

ACCESS_PASSWORD = os.getenv("BOT_ACCESS_PASSWORD", "1234")
SESSION_SECRET = os.getenv("WEB_SECRET", ACCESS_PASSWORD + "_hr_panel_secret")

CHATS_FILE = "chats.json"
LABELS_FILE = "chat_labels.json"
SCHEDULE_FILE = "schedule_jobs.json"
HISTORY_FILE = "send_history.json"
LAST_REPORT_FILE = "last_report.json"
QUEUE_FILE = "command_queue.json"
RESULT_FILE = "bot_result.json"

app = FastAPI(title="HR Telegram Dashboard")


def load_json(path: str, default):
    if not os.path.exists(path):
        with open(path, "w", encoding="utf-8") as f:
            json.dump(default, f, ensure_ascii=False, indent=2)
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def save_json(path: str, data):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def make_cookie_token(user_id: int) -> str:
    raw = str(user_id).encode("utf-8")
    sig = hmac.new(SESSION_SECRET.encode("utf-8"), raw, hashlib.sha256).hexdigest()[:24]
    return f"{user_id}:{sig}"


def parse_cookie_user(request: Request) -> int | None:
    token = request.cookies.get("hr_auth")
    if not token or ":" not in token:
        return None
    uid_str, sig = token.split(":", 1)
    if not uid_str.isdigit():
        return None
    expected = make_cookie_token(int(uid_str)).split(":", 1)[1]
    if hmac.compare_digest(sig, expected):
        return int(uid_str)
    return None


def user_images_dir(user_id: int) -> str:
    path = f"images_{user_id}"
    os.makedirs(path, exist_ok=True)
    return path


def user_catalog_path(user_id: int) -> str:
    p = f"catalog_{user_id}.json"
    if not os.path.exists(p):
        if os.path.exists("catalog.json"):
            shutil.copyfile("catalog.json", p)
        else:
            save_json(p, [])
    return p


def load_catalog(user_id: int) -> list[dict]:
    return load_json(user_catalog_path(user_id), [])


def save_catalog(user_id: int, items: list[dict]):
    save_json(user_catalog_path(user_id), items)


def make_unique_post_id(title: str, existing_ids: set[str]) -> str:
    clean = re.sub(r"\s+", " ", (title or "").strip())
    if not clean:
        clean = f"Пост {datetime.now().strftime('%H:%M:%S')}"
    clean = clean[:40]
    candidate = clean
    idx = 2
    while candidate in existing_ids:
        candidate = f"{clean} ({idx})"
        idx += 1
    return candidate


def safe_filename_part(post_id: str) -> str:
    return re.sub(r"[^a-zA-Z0-9а-яА-ЯіїєґІЇЄҐ_-]+", "_", post_id).strip("_") or "post"


def get_chat_name(chat_ref) -> str:
    key = str(chat_ref)
    labels = load_json(LABELS_FILE, {})
    if isinstance(labels, dict) and key in labels:
        val = labels[key]
        if isinstance(val, dict) and val.get("title"):
            return str(val["title"])
        if isinstance(val, str) and val.strip():
            return val.strip()
    return key


def push_command(action: str, owner_user_id: int, extra: dict | None = None):
    queue = load_json(QUEUE_FILE, [])
    entry = {
        "action": action,
        "owner_user_id": owner_user_id,
        "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }
    if extra:
        entry.update(extra)
    queue.append(entry)
    save_json(QUEUE_FILE, queue)


def esc(val) -> str:
    s = str(val or "")
    return (
        s.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


@app.get("/health")
async def health():
    return JSONResponse({"status": "ok", "time": datetime.now().isoformat()})


@app.get("/media/{user_id}/{filename}")
async def serve_media(user_id: int, filename: str):
    from fastapi.responses import FileResponse
    safe_name = os.path.basename(filename)
    path = os.path.join(f"images_{user_id}", safe_name)
    if os.path.exists(path):
        return FileResponse(path)
    return JSONResponse({"error": "not found"}, status_code=404)


def layout_html(title: str, body: str, active: str = "", uid: int | None = None) -> str:
    nav = ""
    if uid is not None:
        links = [
            ("/", "posts", "🖼 Мої пости"),
            ("/schedule", "schedule", "🕒 Розклад"),
            ("/chats", "chats", "💬 Чати"),
            ("/report", "report", "📊 Звіт і Профіль"),
        ]
        nav_items = "".join(
            f'<a href="{href}" class="nav-link {"active" if active == key else ""}">{label}</a>'
            for href, key, label in links
        )
        nav = f"""
        <header class="topbar">
            <div class="brand">HR Автопостинг</div>
            <nav class="nav">{nav_items}</nav>
            <div class="user-box">ID: <code>{uid}</code> · <a href="/logout" class="logout">Вийти</a></div>
        </header>
        """
    return f"""<!DOCTYPE html>
<html lang="uk">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>{esc(title)}</title>
<style>
  :root {{
    --bg: #0f172a;
    --card: #1e293b;
    --card2: #263349;
    --text: #f1f5f9;
    --muted: #94a3b8;
    --accent: #3b82f6;
    --accent-hover: #2563eb;
    --green: #10b981;
    --red: #ef4444;
    --border: #334155;
  }}
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0;
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
    background: var(--bg);
    color: var(--text);
  }}
  .topbar {{
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
    padding: 14px 24px;
    background: var(--card);
    border-bottom: 1px solid var(--border);
  }}
  .brand {{ font-weight: 700; font-size: 18px; }}
  .nav {{ display: flex; flex-wrap: wrap; gap: 8px; }}
  .nav-link {{
    color: var(--muted);
    text-decoration: none;
    padding: 8px 14px;
    border-radius: 8px;
    font-weight: 500;
  }}
  .nav-link:hover, .nav-link.active {{
    background: var(--accent);
    color: #fff;
  }}
  .user-box {{ font-size: 13px; color: var(--muted); }}
  .logout {{ color: #fca5a5; text-decoration: none; margin-left: 6px; }}
  .container {{ max-width: 1100px; margin: 24px auto; padding: 0 16px; }}
  .card {{
    background: var(--card);
    border: 1px solid var(--border);
    border-radius: 14px;
    padding: 18px;
    margin-bottom: 20px;
  }}
  h1, h2, h3 {{ margin-top: 0; }}
  .grid {{
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(280px, 1fr));
    gap: 16px;
  }}
  .post-card {{
    background: var(--card2);
    border: 1px solid var(--border);
    border-radius: 12px;
    overflow: hidden;
    display: flex;
    flex-direction: column;
  }}
  .post-card img {{
    width: 100%;
    height: 190px;
    object-fit: cover;
    background: #0b1120;
  }}
  .post-body {{ padding: 14px; flex: 1; display: flex; flex-direction: column; gap: 10px; }}
  input[type="text"], input[type="time"], input[type="password"], input[type="number"], textarea {{
    width: 100%;
    padding: 10px 12px;
    border-radius: 8px;
    border: 1px solid var(--border);
    background: #0f172a;
    color: var(--text);
    font-size: 14px;
  }}
  textarea {{ min-height: 70px; resize: vertical; }}
  .btn {{
    display: inline-block;
    border: none;
    border-radius: 8px;
    padding: 9px 14px;
    font-size: 14px;
    font-weight: 600;
    cursor: pointer;
    background: var(--accent);
    color: #fff;
    text-decoration: none;
  }}
  .btn:hover {{ background: var(--accent-hover); }}
  .btn-green {{ background: var(--green); }}
  .btn-red {{ background: var(--red); }}
  .btn-gray {{ background: #475569; }}
  .row {{ display: flex; flex-wrap: wrap; gap: 10px; align-items: center; }}
  .split-2 {{ display: grid; grid-template-columns: 1fr 1fr; gap: 16px; }}
  @media (max-width: 720px) {{ .split-2 {{ grid-template-columns: 1fr; }} }}
  .check-item {{
    display: flex;
    align-items: center;
    gap: 8px;
    padding: 8px 10px;
    background: #0f172a;
    border: 1px solid var(--border);
    border-radius: 8px;
    margin-bottom: 6px;
    cursor: pointer;
  }}
  .badge {{
    display: inline-block;
    padding: 3px 8px;
    border-radius: 999px;
    font-size: 12px;
    background: #334155;
  }}
  .stat-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: 12px; }}
  .stat-box {{ background: #0f172a; border: 1px solid var(--border); border-radius: 10px; padding: 14px; }}
  .stat-num {{ font-size: 24px; font-weight: 700; margin-top: 4px; }}
</style>
</head>
<body>
{nav}
<div class="container">
{body}
</div>
</body>
</html>"""


@app.get("/login", response_class=HTMLResponse)
async def login_page(err: str = ""):
    err_html = f'<p style="color:#fca5a5;">{esc(err)}</p>' if err else ""
    body = f"""
    <div class="card" style="max-width:420px;margin:60px auto;">
      <h2>🔐 Вхід у HR-панель</h2>
      {err_html}
      <form method="post" action="/login">
        <p><label>Ваш числовий Telegram ID (для власної бази постів)</label>
        <input type="number" name="user_id" placeholder="Наприклад: 123456789" required></p>
        <p><label>Загальний пароль доступу</label>
        <input type="password" name="password" placeholder="Пароль" required></p>
        <button class="btn" type="submit" style="width:100%;">Увійти</button>
      </form>
    </div>
    """
    return layout_html("Вхід", body)


@app.post("/login")
async def login_submit(user_id: int = Form(...), password: str = Form(...)):
    if password.strip() != ACCESS_PASSWORD:
        return RedirectResponse("/login?err=Невірний+пароль", status_code=303)
    user_catalog_path(user_id)
    resp = RedirectResponse("/", status_code=303)
    resp.set_cookie("hr_auth", make_cookie_token(user_id), httponly=True, max_age=60 * 60 * 24 * 30)
    return resp


@app.get("/logout")
async def logout():
    resp = RedirectResponse("/login", status_code=303)
    resp.delete_cookie("hr_auth")
    return resp


@app.get("/", response_class=HTMLResponse)
async def home_posts(request: Request, msg: str = ""):
    uid = parse_cookie_user(request)
    if uid is None:
        return RedirectResponse("/login", status_code=303)

    items = load_catalog(uid)
    notice = f'<div class="card" style="border-color:#10b981;">✅ {esc(msg)}</div>' if msg else ""

    cards = []
    for it in items:
        pid = it["id"]
        txt = it.get("text") or ""
        img_rel = it.get("image") or ""
        fname = os.path.basename(img_rel)
        img_url = f"/media/{uid}/{fname}" if fname else ""
        cards.append(f"""
        <div class="post-card">
          {f'<img src="{esc(img_url)}" alt="post">' if img_url else ''}
          <div class="post-body">
            <div><strong>{esc(pid)}</strong></div>
            <form method="post" action="/posts/update">
              <input type="hidden" name="post_id" value="{esc(pid)}">
              <textarea name="text" placeholder="Без тексту (лише картинка)">{esc(txt)}</textarea>
              <div class="row" style="margin-top:8px;">
                <button class="btn" type="submit">💾 Зберегти текст</button>
              </div>
            </form>
            <div class="row">
              <form method="post" action="/posts/send_now">
                <input type="hidden" name="post_id" value="{esc(pid)}">
                <button class="btn btn-green" type="submit">🚀 Надіслати зараз</button>
              </form>
              <form method="post" action="/posts/delete" onsubmit="return confirm('Видалити пост?');">
                <input type="hidden" name="post_id" value="{esc(pid)}">
                <button class="btn btn-red" type="submit">🗑 Видалити</button>
              </form>
            </div>
          </div>
        </div>
        """)

    grid_html = f'<div class="grid">{"".join(cards)}</div>' if cards else "<p>Постів поки немає. Додайте перший вище.</p>"

    body = f"""
    {notice}
    <div class="card">
      <h2>➕ Додати новий пост</h2>
      <form method="post" action="/posts/add" enctype="multipart/form-data">
        <div class="split-2">
          <div>
            <label>Назва посту (обов'язково, щоб не плутатись)</label>
            <input type="text" name="title" placeholder="Наприклад: Менеджер з продажу" required>
          </div>
          <div>
            <label>Картинка</label>
            <input type="file" name="photo" accept="image/*" required>
          </div>
        </div>
        <p><label>Текст посту (необов'язково — залиш порожнім, якщо потрібна лише картинка)</label>
        <textarea name="text" placeholder="Текст вакансії або оголошення..."></textarea></p>
        <button class="btn btn-green" type="submit">➕ Додати до моєї бази</button>
      </form>
    </div>

    <div class="card">
      <div class="row" style="justify-content:space-between;margin-bottom:12px;">
        <h2 style="margin:0;">🖼 Мої пости ({len(items)})</h2>
        <form method="post" action="/posts/clone" class="row">
          <input type="number" name="source_uid" placeholder="ID колеги" style="width:160px;" required>
          <button class="btn btn-gray" type="submit">📥 Підтягнути базу колеги</button>
        </form>
      </div>
      {grid_html}
    </div>
    """
    return layout_html("Мої пости", body, active="posts", uid=uid)


@app.post("/posts/add")
async def add_post(
    request: Request,
    title: str = Form(...),
    text: str = Form(""),
    photo: UploadFile = File(...),
):
    uid = parse_cookie_user(request)
    if uid is None:
        return RedirectResponse("/login", status_code=303)

    items = load_catalog(uid)
    existing_ids = {x["id"] for x in items}
    post_id = make_unique_post_id(title, existing_ids)

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    fname = f"{safe_filename_part(post_id)}_{stamp}.jpg"
    rel_path = os.path.join(user_images_dir(uid), fname).replace("\\", "/")

    content = await photo.read()
    with open(rel_path, "wb") as f:
        f.write(content)

    items.append({
        "id": post_id,
        "image": rel_path,
        "text": text.strip(),
    })
    save_catalog(uid, items)
    return RedirectResponse("/?msg=Пост+додано", status_code=303)


@app.post("/posts/update")
async def update_post(request: Request, post_id: str = Form(...), text: str = Form("")):
    uid = parse_cookie_user(request)
    if uid is None:
        return RedirectResponse("/login", status_code=303)
    items = load_catalog(uid)
    for it in items:
        if it["id"] == post_id:
            it["text"] = text.strip()
    save_catalog(uid, items)
    return RedirectResponse("/?msg=Текст+оновлено", status_code=303)


@app.post("/posts/delete")
async def delete_post(request: Request, post_id: str = Form(...)):
    uid = parse_cookie_user(request)
    if uid is None:
        return RedirectResponse("/login", status_code=303)
    items = [x for x in load_catalog(uid) if x["id"] != post_id]
    save_catalog(uid, items)
    return RedirectResponse("/?msg=Пост+видалено", status_code=303)


@app.post("/posts/send_now")
async def send_post_now(request: Request, post_id: str = Form(...)):
    uid = parse_cookie_user(request)
    if uid is None:
        return RedirectResponse("/login", status_code=303)
    chats = load_json(CHATS_FILE, [])
    push_command("send_custom", owner_user_id=uid, extra={"chats": chats, "posts": [post_id]})
    return RedirectResponse("/?msg=Відправку+поставлено+в+чергу", status_code=303)


@app.post("/posts/clone")
async def clone_posts(request: Request, source_uid: int = Form(...)):
    uid = parse_cookie_user(request)
    if uid is None:
        return RedirectResponse("/login", status_code=303)
    src_items = load_catalog(source_uid)
    if not src_items:
        return RedirectResponse("/?msg=У+колеги+немає+постів", status_code=303)

    dst_dir = user_images_dir(uid)
    dst_items = load_catalog(uid)
    existing_ids = {x["id"] for x in dst_items}
    count = 0
    for s in src_items:
        nid = make_unique_post_id(f"{s['id']} (від {source_uid})", existing_ids)
        existing_ids.add(nid)
        npath = os.path.join(dst_dir, f"{safe_filename_part(nid)}_{count}.jpg").replace("\\", "/")
        if s.get("image") and os.path.exists(s["image"]):
            shutil.copyfile(s["image"], npath)
        dst_items.append({"id": nid, "image": npath, "text": s.get("text", "")})
        count += 1
    save_catalog(uid, dst_items)
    return RedirectResponse(f"/?msg=Підтягнуто+постів:+{count}", status_code=303)


@app.get("/schedule", response_class=HTMLResponse)
async def schedule_page(request: Request, msg: str = ""):
    uid = parse_cookie_user(request)
    if uid is None:
        return RedirectResponse("/login", status_code=303)

    chats = load_json(CHATS_FILE, [])
    posts = load_catalog(uid)
    jobs = load_json(SCHEDULE_FILE, [])
    notice = f'<div class="card" style="border-color:#10b981;">✅ {esc(msg)}</div>' if msg else ""

    chat_checks = "".join(
        f'<label class="check-item"><input type="checkbox" name="chats" value="{esc(c)}"> 💬 <strong>{esc(get_chat_name(c))}</strong> <span class="badge">{esc(c)}</span></label>'
        for c in chats
    ) or "<p>Чатів поки немає.</p>"

    post_checks = "".join(
        f'<label class="check-item"><input type="checkbox" name="posts" value="{esc(p["id"])}"> 🗂 <strong>{esc(p["id"])}</strong> <span style="color:#94a3b8;font-size:12px;">({esc((p.get("text") or "без тексту")[:30])})</span></label>'
        for p in posts
    ) or "<p>Постів поки немає.</p>"

    job_rows = []
    for idx, j in enumerate(jobs):
        c_names = ", ".join(get_chat_name(x) for x in j.get("chats", []))
        p_names = ", ".join(j.get("posts", []))
        enabled = j.get("enabled", True)
        status_badge = "🟢 Активний" if enabled else "⏸ Пауза"
        job_rows.append(f"""
        <div class="card" style="background:#0f172a;margin-bottom:10px;">
          <div class="row" style="justify-content:space-between;">
            <div>
              <strong style="font-size:18px;">⏰ {esc(j.get("time"))}</strong> · <span>{status_badge}</span><br>
              <span style="color:#94a3b8;">💬 Чати:</span> <strong>{esc(c_names)}</strong><br>
              <span style="color:#94a3b8;">🗂 Пости:</span> <strong>{esc(p_names)}</strong>
            </div>
            <div class="row">
              <form method="post" action="/schedule/toggle">
                <input type="hidden" name="idx" value="{idx}">
                <button class="btn btn-gray" type="submit">⏯ Пауза / Старт</button>
              </form>
              <form method="post" action="/schedule/delete">
                <input type="hidden" name="idx" value="{idx}">
                <button class="btn btn-red" type="submit">🗑</button>
              </form>
            </div>
          </div>
        </div>
        """)

    body = f"""
    {notice}
    <div class="card">
      <h2>🕒 Нове правило розкладу (Час → Чати → Пости)</h2>
      <form method="post" action="/schedule/add">
        <p style="max-width:220px;"><label>Час відправки</label>
        <input type="time" name="time_str" value="10:00" required></p>
        <div class="split-2">
          <div>
            <h3>📥 1. Оберіть чати</h3>
            {chat_checks}
          </div>
          <div>
            <h3>🖼 2. Оберіть пости</h3>
            {post_checks}
          </div>
        </div>
        <p><button class="btn btn-green" type="submit">💾 Зберегти правило розкладу</button></p>
      </form>
    </div>

    <div class="card">
      <h2>📋 Активні розклади ({len(jobs)})</h2>
      {"".join(job_rows) if job_rows else "<p>Розкладів поки немає.</p>"}
    </div>
    """
    return layout_html("Розклад", body, active="schedule", uid=uid)


@app.post("/schedule/add")
async def schedule_add(
    request: Request,
    time_str: str = Form(...),
    chats: List[str] = Form([]),
    posts: List[str] = Form([]),
):
    uid = parse_cookie_user(request)
    if uid is None:
        return RedirectResponse("/login", status_code=303)
    if not chats or not posts:
        return RedirectResponse("/schedule?msg=Оберіть+хоча+б+один+чат+і+один+пост", status_code=303)

    jobs = load_json(SCHEDULE_FILE, [])
    jobs.append({
        "owner_user_id": uid,
        "time": time_str.strip(),
        "chats": chats,
        "posts": posts,
        "enabled": True,
    })
    save_json(SCHEDULE_FILE, jobs)
    return RedirectResponse("/schedule?msg=Правило+збережено", status_code=303)


@app.post("/schedule/toggle")
async def schedule_toggle(request: Request, idx: int = Form(...)):
    uid = parse_cookie_user(request)
    if uid is None:
        return RedirectResponse("/login", status_code=303)
    jobs = load_json(SCHEDULE_FILE, [])
    if 0 <= idx < len(jobs):
        jobs[idx]["enabled"] = not jobs[idx].get("enabled", True)
        save_json(SCHEDULE_FILE, jobs)
    return RedirectResponse("/schedule", status_code=303)


@app.post("/schedule/delete")
async def schedule_delete(request: Request, idx: int = Form(...)):
    uid = parse_cookie_user(request)
    if uid is None:
        return RedirectResponse("/login", status_code=303)
    jobs = load_json(SCHEDULE_FILE, [])
    if 0 <= idx < len(jobs):
        jobs.pop(idx)
        save_json(SCHEDULE_FILE, jobs)
    return RedirectResponse("/schedule?msg=Видалено", status_code=303)


@app.get("/chats", response_class=HTMLResponse)
async def chats_page(request: Request, msg: str = ""):
    uid = parse_cookie_user(request)
    if uid is None:
        return RedirectResponse("/login", status_code=303)

    chats = load_json(CHATS_FILE, [])
    notice = f'<div class="card" style="border-color:#10b981;">✅ {esc(msg)}</div>' if msg else ""

    rows = []
    for c in chats:
        ckey = str(c)
        cname = get_chat_name(c)
        rows.append(f"""
        <div class="card" style="background:#0f172a;margin-bottom:10px;">
          <div class="row" style="justify-content:space-between;">
            <div>
              <strong>💬 {esc(cname)}</strong><br>
              <code>{esc(ckey)}</code>
            </div>
            <form method="post" action="/chats/label" class="row">
              <input type="hidden" name="chat_key" value="{esc(ckey)}">
              <input type="text" name="label" value="{esc(cname)}" placeholder="Назва / помітка" style="width:220px;" required>
              <button class="btn" type="submit">✏️ Зберегти</button>
            </form>
          </div>
        </div>
        """)

    body = f"""
    {notice}
    <div class="card">
      <div class="row" style="justify-content:space-between;margin-bottom:14px;">
        <h2 style="margin:0;">💬 Чати для розсилки ({len(chats)})</h2>
        <form method="post" action="/chats/sync">
          <button class="btn btn-green" type="submit">🔄 Підтягнути назви з Telegram</button>
        </form>
      </div>
      <form method="post" action="/chats/add" class="row" style="margin-bottom:16px;">
        <input type="text" name="new_chat" placeholder="ID чату (напр. -100...) або @username" style="max-width:320px;" required>
        <button class="btn" type="submit">➕ Додати чат</button>
      </form>
      {"".join(rows) if rows else "<p>Список чатів порожній.</p>"}
    </div>
    """
    return layout_html("Чати", body, active="chats", uid=uid)


@app.post("/chats/sync")
async def chats_sync(request: Request):
    uid = parse_cookie_user(request)
    if uid is None:
        return RedirectResponse("/login", status_code=303)
    push_command("sync_chats", owner_user_id=uid)
    return RedirectResponse("/chats?msg=Запит+на+оновлення+назв+відправлено", status_code=303)


@app.post("/chats/label")
async def chats_label(request: Request, chat_key: str = Form(...), label: str = Form(...)):
    uid = parse_cookie_user(request)
    if uid is None:
        return RedirectResponse("/login", status_code=303)
    labels = load_json(LABELS_FILE, {})
    if not isinstance(labels, dict):
        labels = {}
    labels[chat_key] = {"title": label.strip(), "manual": True}
    save_json(LABELS_FILE, labels)
    return RedirectResponse("/chats?msg=Помітку+збережено", status_code=303)


@app.post("/chats/add")
async def chats_add(request: Request, new_chat: str = Form(...)):
    uid = parse_cookie_user(request)
    if uid is None:
        return RedirectResponse("/login", status_code=303)
    chats = load_json(CHATS_FILE, [])
    val = new_chat.strip()
    parsed = int(val) if val.lstrip("-").isdigit() else val
    if parsed not in chats:
        chats.append(parsed)
        save_json(CHATS_FILE, chats)
    return RedirectResponse("/chats?msg=Чат+додано", status_code=303)


@app.get("/report", response_class=HTMLResponse)
async def report_page(request: Request, msg: str = ""):
    uid = parse_cookie_user(request)
    if uid is None:
        return RedirectResponse("/login", status_code=303)

    today = datetime.now().strftime("%Y-%m-%d")
    history = load_json(HISTORY_FILE, [])
    posts = load_catalog(uid)
    jobs = load_json(SCHEDULE_FILE, [])
    res = load_json(RESULT_FILE, {})

    today_runs = [h for h in history if h.get("date") == today]
    my_today_ok = sum(h.get("ok", 0) for h in today_runs if h.get("owner_user_id") == uid)
    all_today_ok = sum(h.get("ok", 0) for h in today_runs)
    all_today_fail = sum(h.get("fail", 0) for h in today_runs)
    my_total_ok = sum(h.get("ok", 0) for h in history if h.get("owner_user_id") == uid)

    notice = f'<div class="card" style="border-color:#10b981;">✅ {esc(msg)}</div>' if msg else ""
    last_bot_msg = res.get("message", "Даних останнього звіту ще немає.")

    body = f"""
    {notice}
    <div class="card">
      <h2>👤 Мій профіль і статистика за сьогодні ({today})</h2>
      <div class="stat-grid">
        <div class="stat-box"><div style="color:#94a3b8;">Мої відправки сьогодні</div><div class="stat-num">{my_today_ok}</div></div>
        <div class="stat-box"><div style="color:#94a3b8;">Всього по системі сьогодні</div><div class="stat-num">{all_today_ok}</div></div>
        <div class="stat-box"><div style="color:#94a3b8;">Помилок сьогодні</div><div class="stat-num">{all_today_fail}</div></div>
        <div class="stat-box"><div style="color:#94a3b8;">Постів у моїй базі</div><div class="stat-num">{len(posts)}</div></div>
        <div class="stat-box"><div style="color:#94a3b8;">Моїх відправок за весь час</div><div class="stat-num">{my_total_ok}</div></div>
        <div class="stat-box"><div style="color:#94a3b8;">Правил у розкладі</div><div class="stat-num">{len(jobs)}</div></div>
      </div>
    </div>

    <div class="card">
      <div class="row" style="justify-content:space-between;margin-bottom:12px;">
        <h2 style="margin:0;">📊 Звіт по реакціях / переглядах</h2>
        <form method="post" action="/report/refresh">
          <button class="btn" type="submit">🔄 Оновити звіт з Telegram</button>
        </form>
      </div>
      <div class="card" style="background:#0f172a;">{last_bot_msg}</div>
    </div>
    """
    return layout_html("Звіт і Профіль", body, active="report", uid=uid)


@app.post("/report/refresh")
async def report_refresh(request: Request):
    uid = parse_cookie_user(request)
    if uid is None:
        return RedirectResponse("/login", status_code=303)
    push_command("report", owner_user_id=uid)
    return RedirectResponse("/report?msg=Запит+на+оновлення+звіту+відправлено.+Оновіть+сторінку+через+3-5+секунд", status_code=303)