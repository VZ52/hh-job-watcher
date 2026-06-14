"""
Точка входа: один проход поиска и уведомлений.
Запускается через cron / systemd-timer / launchd.

Использование:
    python -m src.main
"""
import os
import sys
import time
import logging
from pathlib import Path

import yaml
from dotenv import load_dotenv

# Чтобы запускать как из src/, так и как пакет
sys.path.insert(0, str(Path(__file__).parent.parent))
from src.hh_client import search_vacancies, get_vacancy_full
from src.scorer import score_vacancy
from src.store import get_conn, already_seen, mark_seen
from src.notifier import send_vacancy_notification
from src import metrics


def setup_logging():
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )


def load_candidate_profile(path: str) -> str:
    p = Path(path)
    if not p.is_absolute():
        p = Path(__file__).parent.parent / path
    return p.read_text(encoding="utf-8")


def main() -> int:
    setup_logging()
    log = logging.getLogger(__name__)

    load_dotenv()
    provider = os.environ.get("LLM_PROVIDER", "deepseek")
    tg_token = os.environ["TELEGRAM_BOT_TOKEN"]
    tg_chat = os.environ["TELEGRAM_CHAT_ID"]
    db_path = os.environ.get("DB_PATH", "data/seen.db")
    config_path = os.environ.get("CONFIG_PATH", "config/search-params.yml")

    config = yaml.safe_load(Path(config_path).read_text(encoding="utf-8"))
    profile = load_candidate_profile(config["candidate_profile_file"])
    threshold = int(config["notify_threshold"])

    log.info("Профиль загружен (%d символов), порог уведомления: %d, LLM: %s",
             len(profile), threshold, provider)

    conn = get_conn(db_path)

    new_total = 0
    scored = 0
    notified = 0
    run_started = time.time()

    for vacancy in search_vacancies(config["search"]):
        vid = vacancy["id"]

        if already_seen(conn, vid):
            continue

        new_total += 1
        metrics.vacancies_found.inc()

        try:
            full = get_vacancy_full(vid)
        except Exception as e:
            log.warning("Не получил полную вакансию %s: %s", vid, e)
            metrics.run_errors.labels(type="hh_api").inc()
            continue

        try:
            score = score_vacancy(provider, profile, full)
        except Exception as e:
            log.warning("Ошибка scoring вакансии %s: %s", vid, e)
            metrics.run_errors.labels(type="deepseek").inc()
            continue

        scored += 1
        metrics.vacancies_scored.inc()
        metrics.score_histogram.observe(score.total)

        log.info(
            "%s | %s | %s | score=%d (%s)",
            vid,
            (full.get("employer") or {}).get("name", "?"),
            full.get("name", "?"),
            score.total,
            score.recommendation,
        )

        should_notify = score.total >= threshold
        if should_notify:
            ok = send_vacancy_notification(tg_token, tg_chat, full, score)
            if ok:
                notified += 1
                metrics.notifications_sent.inc()
                log.info("Уведомление отправлено: %s (%d)", vid, score.total)
            else:
                metrics.run_errors.labels(type="telegram").inc()
                log.warning("Не удалось отправить уведомление: %s", vid)

        mark_seen(
            conn,
            vid,
            (full.get("employer") or {}).get("name", ""),
            full.get("name", ""),
            score.total,
            score.recommendation,
            should_notify,
        )

    duration = time.time() - run_started
    metrics.run_duration.observe(duration)
    metrics.last_run_timestamp.set_to_current_time()
    metrics.push_main_metrics()

    log.info("Итог: новых=%d, оценено=%d, уведомлено=%d, длительность=%.1fс",
             new_total, scored, notified, duration)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
