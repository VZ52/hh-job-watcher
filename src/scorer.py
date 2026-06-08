"""
Оценка fit между вакансией и профилем кандидата через LLM.

Поддерживается:
- gigachat — GigaChat от Сбера (рекомендуется в РФ, бесплатно для физлиц)
- deepseek — OpenAI-совместимый, доступен без VPN, дёшево
- openai — нужен VPN из РФ
- anthropic-via-openai — нужен VPN из РФ

Выбор провайдера — через LLM_PROVIDER в .env.
"""
import json
import os
import re
from pydantic import BaseModel


class FitScore(BaseModel):
    total: int
    skills: int
    experience: int
    culture: int
    career: int
    practical: int
    matched_skills: list[str]
    gap_skills: list[str]
    summary: str
    recommendation: str  # "strong" | "moderate" | "weak"


SCORING_PROMPT = """Ты оцениваешь, насколько вакансия подходит кандидату по 5 измерениям.

ПРОФИЛЬ КАНДИДАТА:
{profile}

ВАКАНСИЯ:
Компания: {company}
Должность: {role}
Город: {city}
Формат: {schedule}
Опыт: {experience}
Зарплата: {salary}

ОПИСАНИЕ:
{description}

ТРЕБОВАНИЯ:
{requirements}

Оцени fit по 5 измерениям (каждое 0-100):
1. skills — совпадение технических навыков
2. experience — совпадение по опыту работы
3. culture — соответствие культуре (российская корпсреда / продукт / банк / стартап)
4. career — даёт ли роль рост в DevOps направлении
5. practical — практичность (удалёнка, ЗП, формат)

ЖЁСТКИЕ ФИЛЬТРЫ — если хоть один срабатывает, ставь total <= 30:
- Требуется опыт от 3+ лет в DevOps (у кандидата ~1 год общего IT)
- Только офис в Москве (кандидат в Нижнем Новгороде)
- Английский B2+ обязателен (у кандидата A1)
- Senior / Lead в названии позиции

Ответь СТРОГО валидным JSON, без markdown и без пояснений до или после:
{{
  "total": int,
  "skills": int,
  "experience": int,
  "culture": int,
  "career": int,
  "practical": int,
  "matched_skills": ["технологии что совпали"],
  "gap_skills": ["технологии которых нет у кандидата"],
  "summary": "1-2 предложения почему такой score",
  "recommendation": "strong | moderate | weak"
}}"""


def _build_prompt(candidate_profile: str, vacancy: dict) -> str:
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
    requirements = snippet.get("requirement", "") or ""
    responsibility = snippet.get("responsibility", "") or ""
    requirements_text = f"{requirements}\n\nОбязанности: {responsibility}".strip()

    return SCORING_PROMPT.format(
        profile=candidate_profile,
        company=employer.get("name", "не указана"),
        role=vacancy.get("name", "не указана"),
        city=area.get("name", "не указан"),
        schedule=schedule.get("name", "не указан"),
        experience=experience.get("name", "не указан"),
        salary=salary_str,
        description=description[:3000],
        requirements=requirements_text[:1500],
    )


def _extract_json(text: str) -> dict:
    text = text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*\n", "", text)
        text = re.sub(r"\n```\s*$", "", text)
    # Иногда LLM добавляет текст до/после JSON — вытащим первый { ... }
    match = re.search(r"\{[\s\S]*\}", text)
    if match:
        text = match.group(0)
    return json.loads(text)


def _score_gigachat(prompt: str) -> str:
    from src.gigachat_client import GigaChatClient
    auth_key = os.environ["GIGACHAT_AUTH_KEY"]
    scope = os.environ.get("GIGACHAT_SCOPE", "GIGACHAT_API_PERS")
    model = os.environ.get("LLM_MODEL", "GigaChat")
    client = GigaChatClient(auth_key, scope=scope)
    return client.chat(prompt, model=model, max_tokens=1024, temperature=0.3)


def _score_openai_compat(prompt: str, base_url: str, api_key_env: str, default_model: str) -> str:
    from openai import OpenAI
    api_key = os.environ.get(api_key_env)
    if not api_key:
        raise ValueError(f"{api_key_env} не задан")
    client = OpenAI(api_key=api_key, base_url=base_url)
    model = os.environ.get("LLM_MODEL", default_model)
    r = client.chat.completions.create(
        model=model,
        max_tokens=1024,
        messages=[{"role": "user", "content": prompt}],
        response_format={"type": "json_object"},
    )
    return r.choices[0].message.content


def score_vacancy(provider: str, candidate_profile: str, vacancy: dict) -> FitScore:
    prompt = _build_prompt(candidate_profile, vacancy)

    if provider == "gigachat":
        text = _score_gigachat(prompt)
    elif provider == "deepseek":
        text = _score_openai_compat(prompt, "https://api.deepseek.com/v1", "DEEPSEEK_API_KEY", "deepseek-chat")
    elif provider == "openai":
        text = _score_openai_compat(prompt, "https://api.openai.com/v1", "OPENAI_API_KEY", "gpt-4o-mini")
    elif provider == "anthropic-via-openai":
        text = _score_openai_compat(prompt, "https://api.anthropic.com/v1/", "ANTHROPIC_API_KEY", "claude-haiku-4-5")
    else:
        raise ValueError(f"Неизвестный провайдер: {provider}")

    data = _extract_json(text)
    return FitScore(**data)
