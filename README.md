# hh-job-watcher

Production-deployed AI-бот для поиска работы на HH.ru. Развёрнут на VPS (Timeweb / Ubuntu 22.04) с автозапуском через systemd, фильтрует вакансии через DeepSeek (5 измерений fit-score) и шлёт релевантные в Telegram с inline-кнопками. По клику «✅ Откликнуться» сразу генерирует tailored сопроводительное письмо под эту вакансию и присылает готовое к копированию.

## Что реально решает

Активный junior-поиск в IT = **5-10 откликов в день**. Без бота: 3-5 минут на каждую вакансию (открыть, прочитать, оценить, написать сопроводительное). С ботом: 30 секунд (открыть → копировать письмо → отправить). **Экономия ~30 минут в день.**

## Архитектура

```
┌──────────────────────────────────────────────────────┐
│  Production VPS (Ubuntu 22.04, Timeweb)              │
│                                                       │
│  cron */30 → src.main                                 │
│    ├─→ HH OAuth API (Client Credentials)              │
│    ├─→ DeepSeek scoring (5 dimensions × 0-100)        │
│    ├─→ SQLite (seen vacancies, no duplicates)         │
│    └─→ Telegram Bot API ───→ SOCKS5 proxy ────┐       │
│                                                ↓       │
│                            (обход блокировки api.tg)  │
│                                                ↓       │
│  systemd hh-listener.service (long-polling, 24/7)    │
│    Слушает inline-кнопки:                            │
│    ├─→ "✅ Откликнуться":                             │
│    │     • GET HH /vacancies/{id} (полный текст)     │
│    │     • DeepSeek генерирует cover letter           │
│    │     • Шлёт письмо reply'ем на карточку          │
│    └─→ "❌ Пропустить":                               │
│          • editMessageReplyMarkup → статус "пропущено"│
└──────────────────────────────────────────────────────┘
```

## Стек

- **Python 3.10+** · httpx · pydantic · openai SDK · python-dotenv · PyYAML
- **HH OAuth 2.0**: Client Credentials Grant (поиск) + Authorization Code Grant (юзер-данные)
- **DeepSeek API** (OpenAI-совместимый) для скоринга и генерации писем
- **Telegram Bot API**: sendMessage + inline-клавиатура + callback_query (long polling)
- **SQLite** для дедупликации (seen_vacancies + tg_offset)
- **SOCKS5 proxy** (px6.me) — точечно только для запросов к Telegram (HH/DeepSeek напрямую)
- **systemd** для always-on listener'а с авторестартом
- **cron** для расписания поиска

## Production deployment

### 1. Зарегистрировать приложение HH

https://dev.hh.ru/admin → создать приложение → получить `client_id` + `client_secret` + указать `redirect_uri=http://localhost:8000/callback`.

### 2. Клонировать на VPS и подготовить

```bash
git clone https://github.com/VZ52/hh-job-watcher.git
cd hh-job-watcher
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
pip install "httpx[socks]"           # для прокси

cp .env.example .env
nano .env                            # заполнить ключи
cp CANDIDATE.md.example CANDIDATE.md # заполнить профиль кандидата
```

`.env`:
```env
LLM_PROVIDER=deepseek
DEEPSEEK_API_KEY=sk-...
HH_CLIENT_ID=...
HH_CLIENT_SECRET=...
HH_USER_AGENT=hh-job-watcher/0.1 (your@email)
TELEGRAM_BOT_TOKEN=...
TELEGRAM_CHAT_ID=...
TELEGRAM_PROXY_URL=socks5://user:pass@host:port    # опционально, если хостер режет Telegram
DB_PATH=data/seen.db
HH_TOKEN_CACHE=data/hh-token.json
CONFIG_PATH=config/search-params.yml
```

### 3. Авторизоваться от лица пользователя (опционально, для будущих расширений)

```bash
python -m src.hh_user_auth
# откроется браузер → разрешить → токен сохранится в data/user-token.json
```

> ⚠️ HH с 2024 года закрыл `POST /negotiations` для не-модерированных приложений — автоматическая отправка откликов через API недоступна. Бот работает в полуавтомате: готовит письмо, ты вставляешь на сайте HH.

### 4. cron для поиска

```bash
crontab -e
```

```cron
*/30 * * * * cd /root/hh-job-watcher && /root/hh-job-watcher/venv/bin/python -m src.main >> /tmp/hh-watcher.log 2>&1
```

### 5. systemd для listener'а

```bash
sudo cat > /etc/systemd/system/hh-listener.service << 'EOF'
[Unit]
Description=hh-job-watcher Telegram listener
After=network.target

[Service]
Type=simple
WorkingDirectory=/root/hh-job-watcher
ExecStart=/root/hh-job-watcher/venv/bin/python -m src.listener
Restart=always
RestartSec=10
StandardOutput=append:/tmp/hh-listener.log
StandardError=append:/tmp/hh-listener.log
Environment="HOME=/root"

[Install]
WantedBy=multi-user.target
EOF

sudo systemctl daemon-reload
sudo systemctl enable --now hh-listener
sudo systemctl status hh-listener
```

## Структура

```
.
├── src/
│   ├── main.py             # cron entry — поиск, scoring, уведомления
│   ├── listener.py         # systemd — long polling Telegram, реакция на кнопки
│   ├── hh_auth.py          # OAuth Client Credentials (Application token)
│   ├── hh_user_auth.py     # OAuth Authorization Code Grant (User token)
│   ├── hh_client.py        # HH API клиент: поиск, чтение вакансий
│   ├── scorer.py           # LLM scoring: 5 измерений × 0-100
│   ├── cover_generator.py  # генерация tailored сопроводительного письма
│   ├── notifier.py         # Telegram Bot API + опциональный SOCKS5 прокси
│   ├── store.py            # SQLite для seen vacancies
│   └── gigachat_client.py  # альтернативный LLM (GigaChat от Сбера)
├── config/
│   └── search-params.yml   # фильтры поиска + threshold
├── data/                   # SQLite + JSON-токены (gitignored)
├── CANDIDATE.md            # профиль кандидата для AI (промпт)
├── .env.example
└── requirements.txt
```

## Поддерживаемые LLM-провайдеры

Переключаются через `LLM_PROVIDER` в `.env`:

| Провайдер | Особенности |
|---|---|
| `deepseek` | Доступен из РФ без VPN, очень дёшево (~$0.0005 за scoring) |
| `gigachat` | Бесплатно для физлиц от Сбера (1М токенов/мес), но нужен СберID |
| `openai` | Через VPN из РФ. Дороже |
| `anthropic-via-openai` | Через VPN из РФ. Качественнее, дороже |

## Стоимость production-эксплуатации

| Статья | $/мес |
|---|---|
| HH API | 0 |
| DeepSeek (~15 vacancies/day × $0.0005) | ~0.25 |
| Telegram Bot | 0 |
| VPS (Timeweb minimum) | ~2 |
| Прокси (px6.me) | ~2 |
| **Итого** | **~$4-5/мес** |

## Что бот НЕ делает

- ❌ **Не отправляет** отклик автоматически — HH закрыл API для этого с 2024. Полуавтомат: бот готовит письмо, ты копируешь и отправляешь сам (30 секунд)
- ❌ **Не использует** Selenium/эмуляцию браузера — это нарушает ToS HH
- ❌ **Не натягивает** опыт в сопроводительных — генерация по жёсткому промпту: production / pet / изучаю, без приукрашивания

## Observability (Prometheus + Grafana)

В `monitoring/` лежит Docker Compose со стеком `prometheus + pushgateway + grafana`. Pre-provisioned dashboard «hh-job-watcher» с 9 панелями: счётчики вакансий за 24ч, поток найдено/оценено/уведомлено, распределение fit-score, ошибки по типу, аптайм, длительность прогона.

```bash
cd monitoring
cp .env.example .env       # задать пароль Grafana
docker compose up -d
```

Метрики:

| Источник | Тип | Как |
|---|---|---|
| `src/main.py` (cron, живёт 1-2 мин) | push | `push_to_gateway` в Pushgateway после каждого прогона |
| `src/listener.py` (always-on) | pull | `start_http_server(9100)` — Prometheus скрейпит /metrics |

Доступ к Grafana снаружи — через SSH-tunnel (без открытия портов в интернет):
```bash
ssh -fNL 3000:localhost:3000 -L 9090:localhost:9090 user@vps
open http://localhost:3000
```

## Чему этот проект демонстрирует

С точки зрения DevOps-портфолио:

- **OAuth 2.0** обоих типов (Client Credentials + Authorization Code) с локальным callback-сервером
- **Production-deployment**: VPS + systemd + cron + журналирование
- **LLM-integration** с переключаемыми провайдерами и JSON-output mode
- **Обход блокировок** на сетевом уровне (SOCKS5-прокси точечно для одного домена)
- **Bot UX**: inline-клавиатура + long-polling + state machine
- **Конфигурация через ENV + YAML** без хардкода
- **Idempotent operations**: SQLite-дедупликация, кеш OAuth-токенов с TTL
- **Graceful degradation**: при падении одного шага — pipeline продолжается
- **Observability**: Prometheus метрики (push для batch + pull для daemon), Grafana дашборд, инструментированный Python-код (Counter / Gauge / Histogram)

## Автор

Зайцев Константин — https://github.com/VZ52 · https://vz52.github.io/portfolio/
