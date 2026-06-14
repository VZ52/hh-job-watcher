"""Уведомления в Telegram через Bot API с inline-кнопками.

Поддерживает прокси для Telegram через ENV `TELEGRAM_PROXY_URL`
(формат socks5://user:pass@host:port). Полезно если хостер блокирует
маршрут до api.telegram.org (типично для российских VPS).
"""
import os
import httpx


def _tg_client(timeout: int = 15) -> httpx.Client:
    """httpx.Client с (опциональным) прокси из ENV для Telegram-запросов."""
    proxy = os.environ.get("TELEGRAM_PROXY_URL")
    if proxy:
        return httpx.Client(proxy=proxy, timeout=timeout)
    return httpx.Client(timeout=timeout)


def send_vacancy_notification(
    token: str,
    chat_id: str,
    vacancy: dict,
    score,  # FitScore
) -> bool:
    employer = vacancy.get("employer", {}) or {}
    area = vacancy.get("area", {}) or {}
    salary = vacancy.get("salary")
    salary_str = ""
    if salary:
        f = salary.get("from")
        t = salary.get("to")
        cur = salary.get("currency", "RUR")
        if f and t:
            salary_str = f"\n💰 {f}-{t} {cur}"
        elif f:
            salary_str = f"\n💰 от {f} {cur}"

    matched = ", ".join(score.matched_skills[:6]) or "—"
    gaps = ", ".join(score.gap_skills[:4]) or "нет"

    emoji = {"strong": "🎯", "moderate": "👌", "weak": "⚠️"}.get(score.recommendation, "•")

    vacancy_id = str(vacancy.get("id", ""))
    vacancy_url = vacancy.get("alternate_url", "")

    text = (
        f"{emoji} <b>{vacancy.get('name', '')}</b>\n"
        f"🏢 {employer.get('name', 'не указана')}\n"
        f"📍 {area.get('name', '')}"
        f"{salary_str}\n"
        f"\n"
        f"<b>Score: {score.total}/100</b> ({score.recommendation})\n"
        f"skills {score.skills} · exp {score.experience} · "
        f"culture {score.culture} · career {score.career} · practical {score.practical}\n"
        f"\n"
        f"✅ {matched}\n"
        f"⚠️ {gaps}\n"
        f"\n"
        f"<i>{score.summary}</i>"
    )

    keyboard = {
        "inline_keyboard": [
            [{"text": "🔗 Открыть на HH", "url": vacancy_url}],
            [
                {"text": "✅ Откликнуться", "callback_data": f"apply:{vacancy_id}"},
                {"text": "❌ Пропустить", "callback_data": f"skip:{vacancy_id}"},
            ],
        ]
    }

    with _tg_client() as client:
        r = client.post(
            f"https://api.telegram.org/bot{token}/sendMessage",
            json={
                "chat_id": chat_id,
                "text": text,
                "parse_mode": "HTML",
                "disable_web_page_preview": True,
                "reply_markup": keyboard,
            },
        )
    return r.status_code == 200


def edit_message_after_action(
    token: str,
    chat_id: str,
    message_id: int,
    new_text_suffix: str,
) -> bool:
    """Заменить кнопки на статус после клика — 'отправлено' или 'пропущено'."""
    with _tg_client() as client:
        r = client.post(
            f"https://api.telegram.org/bot{token}/editMessageReplyMarkup",
            json={
                "chat_id": chat_id,
                "message_id": message_id,
                "reply_markup": {
                    "inline_keyboard": [[
                        {"text": new_text_suffix, "callback_data": "noop"}
                    ]]
                },
            },
        )
    return r.status_code == 200


def answer_callback(token: str, callback_id: str, text: str = "") -> bool:
    """Отвечает Telegram'у на callback (убирает 'часики' на кнопке)."""
    with _tg_client(timeout=10) as client:
        r = client.post(
            f"https://api.telegram.org/bot{token}/answerCallbackQuery",
            json={
                "callback_query_id": callback_id,
                "text": text,
                "show_alert": False,
            },
        )
    return r.status_code == 200
