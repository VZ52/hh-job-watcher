# Monitoring stack

Prometheus + Grafana + Pushgateway для мониторинга hh-job-watcher.

## Архитектура

```
src/main.py (cron) ──push──→ Pushgateway:9091 ──┐
                                                  ├─→ Prometheus:9090 ──→ Grafana:3000
src/listener.py (HTTP) ─/metrics:9100─ pull ─────┘
```

- `main.py` живёт ~1-2 минуты (cron), поэтому **push** в Pushgateway
- `listener.py` всегда работает (systemd), поэтому **pull** через HTTP-эндпоинт

## Запуск

```bash
cp .env.example .env
# поставить надёжный пароль для GRAFANA_PASSWORD
docker compose up -d
```

Все три сервиса биндятся только на `127.0.0.1` — наружу не торчат. Доступ через SSH-tunnel.

## Доступ снаружи

```bash
ssh -fNL 3000:localhost:3000 -L 9090:localhost:9090 -L 9091:localhost:9091 user@vps
open http://localhost:3000    # Grafana
```

Или через alias в `~/.zshrc`:
```bash
alias hh-grafana='ssh -fNL 3000:localhost:3000 ... && open http://localhost:3000'
alias hh-grafana-stop='pkill -f "ssh -fNL 3000:localhost:3000"'
```

## Дашборд

Auto-provisioned, лежит в `grafana/dashboards/hh-job-watcher.json`. После старта Grafana подхватывает автоматически. 9 панелей:

| Категория | Панели |
|---|---|
| KPI 24ч (stat) | вакансий найдено, уведомлений, кликов apply/skip |
| Поток (timeseries) | найдено / оценено / уведомлено по времени |
| Качество | гистограмма fit-score |
| Здоровье | ошибки по типу, минут с последнего прогона, длительность |

## Метрики

### main.py (push в Pushgateway)
```
hh_vacancies_found_total            Counter
hh_vacancies_scored_total           Counter
hh_notifications_sent_total         Counter
hh_run_errors_total{type}           Counter (hh_api / deepseek / telegram / unknown)
hh_vacancy_score                    Histogram (0-100, buckets каждые 5-10)
hh_run_duration_seconds             Histogram
hh_last_run_timestamp_seconds       Gauge
```

### listener.py (pull /metrics:9100)
```
hh_apply_clicks_total               Counter
hh_skip_clicks_total                Counter
hh_cover_generation_duration_seconds Histogram
hh_listener_errors_total{type}      Counter (vacancy_fetch / cover_gen / tg_send)
```

## Ретеншн

В `prometheus.yml`: 30 дней (`--storage.tsdb.retention.time=30d`). Достаточно для аналитики поиска работы; диск `prometheus-data` volume займёт ~50-100 МБ.

## Конфигурация ENV

В корневом `.env` приложения:
```env
METRICS_PUSHGATEWAY_URL=http://localhost:9091
METRICS_LISTENER_PORT=9100
```

Если переменные не заданы — код просто не пушит/не открывает порт, работает без метрик.
