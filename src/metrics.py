"""
Метрики Prometheus для hh-job-watcher.

Два режима:
- push: для main.py (cron-задача, живёт 1-2 минуты) — push в Pushgateway после прогона
- pull: для listener.py (always-on) — экспонирует HTTP /metrics на :9100

Переменные ENV:
- METRICS_PUSHGATEWAY_URL   (опц.) — куда пушить, например http://localhost:9091
- METRICS_LISTENER_PORT     (опц.) — порт для /metrics в listener, default 9100
"""
import os
from prometheus_client import Counter, Gauge, Histogram, CollectorRegistry, push_to_gateway, start_http_server


# --- main.py (cron) ---
# Свой registry, чтобы pushgateway получал только наши метрики, без default'ных process_*
main_registry = CollectorRegistry()

vacancies_found = Counter(
    "hh_vacancies_found_total",
    "Сколько новых вакансий найдено за прогон",
    registry=main_registry,
)
vacancies_scored = Counter(
    "hh_vacancies_scored_total",
    "Сколько вакансий прошли scoring",
    registry=main_registry,
)
notifications_sent = Counter(
    "hh_notifications_sent_total",
    "Сколько уведомлений отправлено в Telegram",
    registry=main_registry,
)
run_errors = Counter(
    "hh_run_errors_total",
    "Ошибки во время прогона",
    ["type"],  # hh_api / deepseek / telegram / unknown
    registry=main_registry,
)
score_histogram = Histogram(
    "hh_vacancy_score",
    "Распределение fit-score вакансий",
    buckets=[0, 10, 20, 30, 40, 50, 60, 65, 70, 75, 80, 85, 90, 95, 100],
    registry=main_registry,
)
run_duration = Histogram(
    "hh_run_duration_seconds",
    "Длительность одного прогона main.py",
    buckets=[10, 30, 60, 120, 180, 300, 600],
    registry=main_registry,
)
last_run_timestamp = Gauge(
    "hh_last_run_timestamp_seconds",
    "Unix-timestamp последнего успешного прогона main.py",
    registry=main_registry,
)


def push_main_metrics(job: str = "hh_main") -> None:
    """Пушим метрики из main.py в Pushgateway."""
    url = os.environ.get("METRICS_PUSHGATEWAY_URL")
    if not url:
        return
    try:
        push_to_gateway(url, job=job, registry=main_registry)
    except Exception:
        # метрики не должны валить основной pipeline
        pass


# --- listener.py (always-on) ---
# Используем default global registry — у нас отдельный процесс
apply_clicks = Counter(
    "hh_apply_clicks_total",
    "Сколько раз нажали ✅ Откликнуться",
)
skip_clicks = Counter(
    "hh_skip_clicks_total",
    "Сколько раз нажали ❌ Пропустить",
)
cover_generation_duration = Histogram(
    "hh_cover_generation_duration_seconds",
    "Сколько секунд генерировалось сопроводительное письмо",
    buckets=[1, 2, 3, 5, 7, 10, 15, 20, 30],
)
listener_errors = Counter(
    "hh_listener_errors_total",
    "Ошибки в listener",
    ["type"],  # vacancy_fetch / cover_gen / tg_send
)


def start_listener_metrics_server() -> None:
    """Поднимает HTTP /metrics на отдельном порту для скрейпа Prometheus'ом."""
    port = int(os.environ.get("METRICS_LISTENER_PORT", "9100"))
    start_http_server(port)
