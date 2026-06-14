"""
Telegram long-polling listener.

Бесконечный цикл, который ждёт callback_query от inline-кнопок и реагирует:
  - apply:<vacancy_id>  → достать вакансию, сгенерировать сопроводительное,
                          прислать готовое к копированию + ссылку на HH
  - skip:<vacancy_id>   → отредактировать сообщение, заменить кнопки на «пропущено»

Запуск:
  cd ~/hh-job-watcher
  source venv/bin/activate
  python -m src.listener

Для фоновой работы — запускать через nohup или launchd:
  nohup python -m src.listener >> /tmp/hh-listener.log 2>&1 &
"""
import json
import logging
import os
import sqlite3
import sys
import time
from pathlib import Path

import httpx
from dotenv import load_dotenv

sys.path.insert(0, str(Path(__file__).parent.parent))
from src.hh_client import get_vacancy_full
from src.cover_generator import generate_cover
from src.notifier import edit_message_after_action, answer_callback, _tg_client
from src import metrics


def setup_logging():
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )


# Простой персистентный offset для long polling — чтоб не повторять обработанное
def _get_offset(db_path: str) -> int:
    conn = sqlite3.connect(db_path)
    conn.execute("CREATE TABLE IF NOT EXISTS listener_state (key TEXT PRIMARY KEY, value TEXT)")
    cur = conn.execute("SELECT value FROM listener_state WHERE key='tg_offset'")
    row = cur.fetchone()
    conn.close()
    return int(row[0]) if row else 0


def _set_offset(db_path: str, offset: int) -> None:
    conn = sqlite3.connect(db_path)
    conn.execute("INSERT OR REPLACE INTO listener_state (key, value) VALUES ('tg_offset', ?)", (str(offset),))
    conn.commit()
    conn.close()


def _send_long_text(token: str, chat_id: str, text: str, reply_to: int = None) -> bool:
    """Шлёт длинный текст, при необходимости разбивая на куски (лимит TG ~4096)."""
    # Telegram: 4096 символов на сообщение
    MAX = 3800  # с запасом

    parts = []
    if len(text) <= MAX:
        parts = [text]
    else:
        # Разбить по абзацам
        chunks = []
        buf = ""
        for para in text.split("\n\n"):
            if len(buf) + len(para) + 2 > MAX:
                if buf:
                    chunks.append(buf)
                buf = para
            else:
                buf = buf + "\n\n" + para if buf else para
        if buf:
            chunks.append(buf)
        parts = chunks

    last_ok = True
    with _tg_client(timeout=20) as client:
        for i, part in enumerate(parts):
            payload = {
                "chat_id": chat_id,
                "text": part,
                "disable_web_page_preview": True,
            }
            if i == 0 and reply_to:
                payload["reply_to_message_id"] = reply_to
            r = client.post(f"https://api.telegram.org/bot{token}/sendMessage", json=payload)
            last_ok = last_ok and (r.status_code == 200)
    return last_ok


def handle_callback(tg_token: str, tg_chat: str, cb: dict, log) -> None:
    cb_id = cb["id"]
    data = cb.get("data", "")
    msg = cb.get("message", {}) or {}
    msg_id = msg.get("message_id")

    if data.startswith("apply:"):
        vid = data.split(":", 1)[1]
        log.info("CALLBACK apply: %s", vid)
        metrics.apply_clicks.inc()

        # Сначала отвечаем Telegram чтобы убрать "часики"
        answer_callback(tg_token, cb_id, "Готовлю сопроводительное...")

        try:
            vacancy = get_vacancy_full(vid)
        except Exception as e:
            log.warning("Не получил вакансию %s: %s", vid, e)
            metrics.listener_errors.labels(type="vacancy_fetch").inc()
            _send_long_text(tg_token, tg_chat,
                f"❌ Не удалось получить данные вакансии {vid}: {e}",
                reply_to=msg_id)
            return

        cover_start = time.time()
        try:
            cover = generate_cover(vacancy)
            metrics.cover_generation_duration.observe(time.time() - cover_start)
        except Exception as e:
            log.warning("Ошибка генерации письма для %s: %s", vid, e)
            metrics.listener_errors.labels(type="cover_gen").inc()
            _send_long_text(tg_token, tg_chat,
                f"❌ Не удалось сгенерировать письмо: {e}",
                reply_to=msg_id)
            return

        # Меняем кнопки на статус
        edit_message_after_action(tg_token, tg_chat, msg_id, "✉️ Письмо сгенерировано")

        # Шлём готовое письмо отдельным сообщением (reply на карточку)
        url = vacancy.get("alternate_url", "")
        header = f"📝 СОПРОВОДИТЕЛЬНОЕ ДЛЯ:\n{vacancy.get('name', '')} · {(vacancy.get('employer') or {}).get('name', '')}\n\n🔗 {url}\n\n— — — — — — — — — — — — —\n\n"
        footer = "\n\n— — — — — — — — — — — — —\nКопируй текст, открой вакансию по ссылке выше, нажми «Откликнуться» на HH, вставь и отправь."
        _send_long_text(tg_token, tg_chat, header + cover + footer, reply_to=msg_id)
        log.info("Письмо отправлено для %s", vid)

    elif data.startswith("skip:"):
        vid = data.split(":", 1)[1]
        log.info("CALLBACK skip: %s", vid)
        metrics.skip_clicks.inc()
        answer_callback(tg_token, cb_id, "Пропущено")
        edit_message_after_action(tg_token, tg_chat, msg_id, "❌ Пропущено")

    else:
        # неизвестная команда
        answer_callback(tg_token, cb_id, "")


def main() -> int:
    setup_logging()
    log = logging.getLogger("listener")
    load_dotenv()

    tg_token = os.environ["TELEGRAM_BOT_TOKEN"]
    tg_chat = os.environ["TELEGRAM_CHAT_ID"]
    db_path = os.environ.get("DB_PATH", "data/seen.db")

    Path(db_path).parent.mkdir(parents=True, exist_ok=True)

    offset = _get_offset(db_path)
    metrics.start_listener_metrics_server()
    log.info("Listener запущен. Стартовый offset=%d, чат=%s, метрики на :%s/metrics",
             offset, tg_chat, os.environ.get("METRICS_LISTENER_PORT", "9100"))

    while True:
        try:
            with _tg_client(timeout=30) as client:
                r = client.get(
                    f"https://api.telegram.org/bot{tg_token}/getUpdates",
                    params={
                        "offset": offset,
                        "timeout": 25,  # long polling
                        "allowed_updates": json.dumps(["callback_query"]),
                    },
                )
            data = r.json()
            if not data.get("ok"):
                log.warning("getUpdates not ok: %s", data)
                time.sleep(5)
                continue

            for update in data.get("result", []):
                offset = max(offset, update["update_id"] + 1)
                if "callback_query" in update:
                    try:
                        handle_callback(tg_token, tg_chat, update["callback_query"], log)
                    except Exception as e:
                        log.exception("Ошибка обработки callback: %s", e)
            _set_offset(db_path, offset)

        except httpx.ReadTimeout:
            # Норма для long polling — продолжаем
            pass
        except Exception as e:
            log.exception("Ошибка в основном цикле: %s", e)
            time.sleep(5)


if __name__ == "__main__":
    raise SystemExit(main())
