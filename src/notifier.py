"""Уведомления в Telegram через Bot API."""
import httpx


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
        f"<i>{score.summary}</i>\n"
        f"\n"
        f"🔗 {vacancy.get('alternate_url', '')}"
    )

    r = httpx.post(
        f"https://api.telegram.org/bot{token}/sendMessage",
        json={
            "chat_id": chat_id,
            "text": text,
            "parse_mode": "HTML",
            "disable_web_page_preview": False,
        },
        timeout=15,
    )
    return r.status_code == 200
