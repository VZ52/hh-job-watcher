"""
Генерация сопроводительного письма под вакансию через LLM (DeepSeek по умолчанию).

Использует профиль кандидата (CLAUDE.md из job-search-toolkit, либо CANDIDATE.md
рядом с этим репо) + текст вакансии → возвращает готовое письмо на русском.

Стиль писем — тот же, что мы выработали в чате (4 абзаца, без канцелярита,
честный разбор production / pet / изучаю).
"""
import os
import re
from pathlib import Path
from openai import OpenAI


# Дефолтный путь к профилю — соседний job-search-toolkit
DEFAULT_PROFILE_PATHS = [
    "../job-search-toolkit/CLAUDE.md",
    "./CANDIDATE.md",
    "../job-search-toolkit/candidate-profile.md",
]


COVER_PROMPT = """Ты пишешь сопроводительное письмо для отклика на вакансию HH.ru.

ПРОФИЛЬ КАНДИДАТА:
{profile}

ВАКАНСИЯ:
Компания: {company}
Должность: {role}
Город: {city}
Формат работы: {schedule}
Опыт: {experience}
Зарплата: {salary}

ОПИСАНИЕ И ТРЕБОВАНИЯ:
{description}

ЗАДАЧА: написать сопроводительное письмо на русском языке. Жёсткие правила:

1. Структура — 4 абзаца:
   а) Первая строка: «Откликаюсь на вакансию [роль] в [компания]» + 1 предложение
      что именно зацепило в их описании (конкретно, не общо).
   б) Кто я: цифры из работы (33 площадки, ~900 ПК, ~1500 пользователей)
      + 1 предложение про основной стек.
   в) Разбор по их стеку — формат «production / pet / изучаю»:
      - что есть в production (Linux, AD, MikroTik, Zabbix, Python, PowerShell, Bash)
      - что в pet-проектах (Docker, Docker Compose, Ansible, GitHub Actions)
      - что изучаю (Kubernetes, и др. из вакансии чего нет).
   г) Закрытие: готовность к удалёнке + 3 строки контактов (портфолио, GitHub, Telegram)
      + подпись «Константин Зайцев».

2. Стиль:
   - Без канцелярита («являюсь», «осуществляю» — нельзя).
   - Без клише («коммуникабельный», «стрессоустойчивый», «нацелен на результат»).
   - Без извинений за отсутствие опыта.
   - Не врать про опыт. Если K8s в требованиях, а у кандидата его нет —
     прямо написать «изучаю».
   - 1 страница максимум (≈300-400 слов).

3. Адаптация:
   - Если упомянуты Docker/Ansible/Linux — подчеркни pet-проекты Ubuntu-Zabbix
     и zabbix-ansible.
   - Если упомянут CI/CD — упомяни GitHub Actions из portfolio.
   - Если AD/GPO/Windows — упомяни production-опыт и pet-проект ad-logon-tracker.
   - Если мониторинг — упомяни Ubuntu-Zabbix.
   - Если PowerShell — упомяни sysadmin-runbooks.
   - Если облака (AWS/Yandex Cloud/Azure) — честно «изучаю».
   - Если требуется английский B1+ — честно «A1, готов прокачать».

Контакты (всегда в конце):
   Портфолио: https://vz52.github.io/portfolio/
   GitHub:    https://github.com/VZ52
   Telegram:  @VZport

Верни ТОЛЬКО текст письма, без markdown-обёрток и без пояснений до/после."""


def _load_profile() -> str:
    """Ищет CANDIDATE.md / CLAUDE.md в типовых местах."""
    here = Path(__file__).parent.parent
    for rel in DEFAULT_PROFILE_PATHS:
        p = (here / rel).resolve()
        if p.exists():
            return p.read_text(encoding="utf-8")
    # fallback — минимальный профиль
    return """Константин Зайцев, Нижний Новгород, готов к удалёнке.
Junior DevOps. Год работы системным администратором в сети
медицинских клиник «Тонус»: 33 площадки, ~900 рабочих станций,
~1500 доменных пользователей.

Production-опыт:
- Linux (Ubuntu Server)
- Active Directory, Group Policy, Windows Server
- MikroTik
- Zabbix 7
- Python, Bash, PowerShell

Pet-проекты на GitHub (https://github.com/VZ52):
- Ubuntu-Zabbix: Docker Compose + Zabbix + Telegram-алерты + REST API
- zabbix-ansible: Ansible-плейбуки для деплоя стека на чистую Ubuntu VM
- sysadmin-runbooks: PowerShell-диагностика реальных инцидентов
- ad-logon-tracker: GPO logon-скрипты, VBS→PowerShell рефакторинг
- portfolio: HTML/CSS сайт с авто-деплоем через GitHub Actions
- hh-job-watcher: AI-бот для поиска вакансий
- job-search-toolkit: Claude Code workflow для откликов

Английский: A1.
"""


def _build_prompt(vacancy: dict) -> str:
    employer = vacancy.get("employer", {}) or {}
    area = vacancy.get("area", {}) or {}
    schedule = vacancy.get("schedule", {}) or {}
    experience = vacancy.get("experience", {}) or {}
    salary = vacancy.get("salary")
    salary_str = "не указана"
    if salary:
        f = salary.get("from")
        t = salary.get("to")
        cur = salary.get("currency", "RUR")
        if f and t:
            salary_str = f"{f}-{t} {cur}"
        elif f:
            salary_str = f"от {f} {cur}"
        elif t:
            salary_str = f"до {t} {cur}"

    description = vacancy.get("description", "") or ""
    description = re.sub(r"<[^>]+>", "", description)

    snippet = vacancy.get("snippet", {}) or {}
    full_desc = description[:4000]
    if snippet.get("requirement"):
        full_desc += f"\n\nТребования (snippet): {snippet['requirement']}"
    if snippet.get("responsibility"):
        full_desc += f"\nОбязанности (snippet): {snippet['responsibility']}"

    return COVER_PROMPT.format(
        profile=_load_profile(),
        company=employer.get("name", "не указана"),
        role=vacancy.get("name", "не указана"),
        city=area.get("name", "не указан"),
        schedule=schedule.get("name", "не указан"),
        experience=experience.get("name", "не указан"),
        salary=salary_str,
        description=full_desc,
    )


def generate_cover(vacancy: dict) -> str:
    """Генерирует сопроводительное письмо под вакансию. Возвращает текст."""
    api_key = os.environ.get("DEEPSEEK_API_KEY")
    if not api_key:
        raise ValueError("DEEPSEEK_API_KEY не задан в .env")

    client = OpenAI(api_key=api_key, base_url="https://api.deepseek.com/v1")
    model = os.environ.get("COVER_LETTER_MODEL", "deepseek-chat")

    response = client.chat.completions.create(
        model=model,
        max_tokens=1500,
        temperature=0.4,
        messages=[{"role": "user", "content": _build_prompt(vacancy)}],
    )

    return response.choices[0].message.content.strip()
