# hh-job-watcher

Бот-помощник для поиска работы: каждый запуск тянет свежие вакансии с HH.ru API, оценивает соответствие профилю кандидата через Claude API и шлёт подходящие в Telegram.

Идея: рекрутерам отвечать всё равно лично, но **тратить 0 времени на поиск и фильтрацию**. Все вакансии с fit-score выше порога — сразу в Telegram с разбором, что совпадает и где gap'ы.

## Что делает

```
cron (каждые 30 минут)
    │
    ▼
HH API → новые вакансии по фильтру (Junior DevOps, удалёнка, МСК+НН)
    │
    ▼
для каждой ещё-не-виденной:
    │
    ▼
Claude API → fit-score (5 измерений × 0-100) + аннотация
    │
    ▼
если total >= 65 → Telegram уведомление с разбором
    │
    ▼
SQLite — сохранить как seen
```

## Стек

- **Python 3.11+** + httpx + anthropic SDK + pydantic
- **HH API** (`api.hh.ru`) — публичный, без авторизации
- **Anthropic Claude API** — для скоринга
- **Telegram Bot API** — уведомления
- **SQLite** — хранение seen-vacancies

## Запуск

### 1. Установка

```bash
git clone https://github.com/VZ52/hh-job-watcher.git
cd hh-job-watcher
python3 -m venv venv && source venv/bin/activate
pip install -r requirements.txt
```

### 2. Конфигурация

```bash
cp .env.example .env
# заполнить ANTHROPIC_API_KEY, TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID
```

Параметры поиска (регионы, опыт, формат работы) — в `config/search-params.yml`.
Профиль кандидата для скоринга — в `../job-search-toolkit/CLAUDE.md` (см. [job-search-toolkit](https://github.com/VZ52/job-search-toolkit)).

### 3. Тестовый прогон

```bash
python -m src.main
```

Проверь, что:
- Получил вакансии с HH
- Прошла оценка через Claude
- Подходящие пришли в Telegram

### 4. Поставить на расписание

#### macOS (launchd):

```bash
# создать ~/Library/LaunchAgents/com.vz52.hh-job-watcher.plist (см. ниже)
launchctl load ~/Library/LaunchAgents/com.vz52.hh-job-watcher.plist
```

#### Linux (systemd-timer):

```bash
sudo cp deploy/hh-job-watcher.service /etc/systemd/system/
sudo cp deploy/hh-job-watcher.timer /etc/systemd/system/
sudo systemctl enable --now hh-job-watcher.timer
```

#### Cron (универсально):

```cron
*/30 * * * * cd /path/to/hh-job-watcher && /path/to/venv/bin/python -m src.main
```

## Структура

```
.
├── src/
│   ├── main.py            # точка входа
│   ├── hh_client.py       # HH API клиент
│   ├── scorer.py          # Claude API скоринг
│   ├── notifier.py        # Telegram отправка
│   └── store.py           # SQLite store
├── config/
│   └── search-params.yml  # параметры поиска
├── data/                  # SQLite база (gitignored)
├── .env.example
├── requirements.txt
└── README.md
```

## Стоимость

| Компонент | Цена |
|---|---|
| HH API | бесплатно |
| Claude API (~30 вакансий/день × $0.01) | ~$10/месяц |
| Telegram Bot | бесплатно |
| Hosting (Mac или VPS) | $0-10/месяц |

**Итого: $10-20 в месяц активного поиска.**

## Безопасность

- `.env` с API-ключами в `.gitignore`, в репо только `.env.example` с плейсхолдерами
- HH-аккаунт **не используется** — поиск идёт через публичный API без авторизации
- Никакой автоматической отправки откликов — только уведомления тебе

## Автор

Зайцев Константин — https://github.com/VZ52
