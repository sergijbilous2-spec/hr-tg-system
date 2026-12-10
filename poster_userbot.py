from telethon.sessions import StringSession
import asyncio
import json
import os
import random
from datetime import datetime
from dotenv import load_dotenv
from telethon import TelegramClient
from telethon.errors import FloodWaitError, ChatWriteForbiddenError

load_dotenv()

API_ID = int(os.getenv("TG_API_ID", "0"))
API_HASH = os.getenv("TG_API_HASH", "")
SESSION_STRING = os.getenv("TG_SESSION_STRING", "").strip()

CHATS_FILE = "chats.json"
LABELS_FILE = "chat_labels.json"
SCHEDULE_FILE = "schedule_jobs.json"
LAST_REPORT_FILE = "last_report.json"
HISTORY_FILE = "send_history.json"
QUEUE_FILE = "command_queue.json"
RESULT_FILE = "bot_result.json"

client = TelegramClient(StringSession(SESSION_STRING), API_ID, API_HASH)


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


def notify_bot(html_text: str, target_user_ids: list[int] | None = None):
    save_json(RESULT_FILE, {
        "message": html_text,
        "target_user_ids": target_user_ids,
        "delivered": False,
        "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    })


def resolve_target(chat_ref):
    s = str(chat_ref).strip()
    return int(s) if s.lstrip("-").isdigit() else s


async def sync_chat_titles(requesting_user_id: int | None = None, silent: bool = False):
    """Підтягує назви чатів з Telegram-акаунта HR у chat_labels.json (не затираючи ручні помітки)."""
    chats = load_json(CHATS_FILE, [])
    labels = load_json(LABELS_FILE, {})
    if not isinstance(labels, dict):
        labels = {}

    updated = 0
    for c in chats:
        key = str(c)
        # Якщо вже є ручна помітка (позначена manual=True), не чіпаємо
        if isinstance(labels.get(key), dict) and labels[key].get("manual"):
            continue
        try:
            entity = await client.get_entity(resolve_target(c))
            title = getattr(entity, "title", None) or getattr(entity, "username", None) or key
            labels[key] = {"title": title, "manual": False}
            updated += 1
        except Exception:
            if key not in labels:
                labels[key] = {"title": key, "manual": False}

    save_json(LABELS_FILE, labels)
    if not silent:
        notify_bot(f"🔄 Оновлено назви чатів: <b>{updated}</b>.", [requesting_user_id] if requesting_user_id else None)


def extract_reactions(msg):
    if not getattr(msg, "reactions", None) or not getattr(msg.reactions, "results", None):
        return 0, "немає"
    total = 0
    parts = []
    for r in msg.reactions.results:
        cnt = getattr(r, "count", 0) or 0
        total += cnt
        emo = getattr(r.reaction, "emoticon", None) or "реакція"
        parts.append(f"{emo} {cnt}")
    return total, ", ".join(parts) if parts else "немає"


def load_user_catalog(owner_user_id: int) -> list[dict]:
    path = f"catalog_{owner_user_id}.json"
    if not os.path.exists(path) and os.path.exists("catalog.json"):
        path = "catalog.json"
    return load_json(path, [])


def append_history(owner_user_id: int, ok_count: int, fail_count: int, posts_count: int, chats_count: int):
    history = load_json(HISTORY_FILE, [])
    now = datetime.now()
    history.append({
        "owner_user_id": owner_user_id,
        "date": now.strftime("%Y-%m-%d"),
        "time": now.strftime("%H:%M:%S"),
        "ok": ok_count,
        "fail": fail_count,
        "posts": posts_count,
        "chats": chats_count,
    })
    save_json(HISTORY_FILE, history[-500:])


async def send_selected(owner_user_id: int, chats: list, post_ids: list[str], min_delay: int = 25, max_delay: int = 45):
    catalog = load_user_catalog(owner_user_id)
    by_id = {x["id"]: x for x in catalog}
    selected_posts = [by_id[pid] for pid in post_ids if pid in by_id]

    if not chats or not selected_posts:
        notify_bot("⚠️ Не обрано чатів або постів.", [owner_user_id])
        return

    records = []
    ok_count = 0
    fail_count = 0

    for post in selected_posts:
        img_path = post.get("image")
        text = (post.get("text") or "").strip()
        if not img_path or not os.path.exists(img_path):
            fail_count += 1
            continue

        for idx, chat in enumerate(chats):
            target = resolve_target(chat)
            try:
                sent_msg = await client.send_file(target, img_path, caption=text if text else None)
                records.append({"chat": chat, "post_id": post["id"], "msg_id": getattr(sent_msg, "id", None), "status": "sent"})
                ok_count += 1
            except FloodWaitError as e:
                records.append({"chat": chat, "post_id": post["id"], "msg_id": None, "status": f"flood_{e.seconds}s"})
                fail_count += 1
            except ChatWriteForbiddenError:
                records.append({"chat": chat, "post_id": post["id"], "msg_id": None, "status": "forbidden"})
                fail_count += 1
            except Exception as e:
                records.append({"chat": chat, "post_id": post["id"], "msg_id": None, "status": f"error: {e}"})
                fail_count += 1

            if idx < len(chats) - 1:
                await asyncio.sleep(random.randint(min_delay, max_delay))

    append_history(owner_user_id, ok_count, fail_count, len(selected_posts), len(chats))

    save_json(LAST_REPORT_FILE, {
        "owner_user_id": owner_user_id,
        "sent_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "records": records,
    })
    notify_bot(f"Відправлено: <b>{ok_count}</b> публікацій (помилок: <b>{fail_count}</b>).", [owner_user_id])


async def collect_stats(requesting_user_id: int | None = None):
    report = load_json(LAST_REPORT_FILE, None)
    if not report or not report.get("records"):
        notify_bot("Даних для звіту немає.", [requesting_user_id] if requesting_user_id else None)
        return

    total_views = 0
    views_available = False
    total_reactions = 0
    total_replies = 0
    lines = []

    for row in report["records"]:
        chat = row.get("chat")
        pid = row.get("post_id", "")
        msg_id = row.get("msg_id")
        if not msg_id:
            lines.append(f"• <code>{chat}</code> (<code>{pid}</code>): {row.get('status')}")
            continue
        try:
            msg = await client.get_messages(resolve_target(chat), ids=msg_id)
            if not msg:
                continue
            views = getattr(msg, "views", None)
            if views is not None:
                views_available = True
                total_views += views
                v_str = str(views)
            else:
                v_str = "н/д"
            r_cnt, r_detail = extract_reactions(msg)
            total_reactions += r_cnt
            replies_cnt = getattr(msg.replies, "replies", 0) if getattr(msg, "replies", None) else 0
            total_replies += replies_cnt
            lines.append(f"• <code>{chat}</code> (<code>{pid}</code>): перегляди <b>{v_str}</b> | реакції <b>{r_cnt}</b> ({r_detail}) | відп. <b>{replies_cnt}</b>")
        except Exception as e:
            lines.append(f"• <code>{chat}</code>: помилка ({e})")

    v_tot = str(total_views) if views_available else "н/д"
    notify_bot(
        "<b>Звіт:</b>\n" + "\n".join(lines) + f"\n\nРазом: перегляди <b>{v_tot}</b> | реакції <b>{total_reactions}</b> | відп. <b>{total_replies}</b>",
        [requesting_user_id] if requesting_user_id else None,
    )


async def worker_loop():
    fired_stamps = set()
    print("Фоновий воркер запущено.")
    await sync_chat_titles(silent=True)

    while True:
        queue = load_json(QUEUE_FILE, [])
        if queue:
            save_json(QUEUE_FILE, [])
            for cmd in queue:
                action = cmd.get("action")
                owner_id = cmd.get("owner_user_id")
                if action == "send_custom" and owner_id:
                    await send_selected(owner_id, cmd.get("chats") or [], cmd.get("posts") or [])
                elif action == "report":
                    await collect_stats(requesting_user_id=owner_id)
                elif action == "sync_chats":
                    await sync_chat_titles(requesting_user_id=owner_id, silent=False)

        jobs = load_json(SCHEDULE_FILE, [])
        now = datetime.now()
        hm = now.strftime("%H:%M")
        stamp = now.strftime("%Y-%m-%d %H:%M")

        for idx, job in enumerate(jobs):
            if not job.get("enabled", True):
                continue
            if job.get("time") == hm:
                key = f"{idx}_{stamp}"
                if key not in fired_stamps:
                    fired_stamps.add(key)
                    await send_selected(
                        owner_user_id=job.get("owner_user_id"),
                        chats=job.get("chats") or [],
                        post_ids=job.get("posts") or [],
                    )

        await asyncio.sleep(2)


async def main():
    await client.start()
    await worker_loop()


if __name__ == "__main__":
    asyncio.run(main())