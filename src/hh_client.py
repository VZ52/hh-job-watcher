"""
HH API клиент для поиска вакансий.

С 2024 года HH требует OAuth-авторизацию для большинства эндпоинтов.
Используем Application Credentials Grant — без участия пользователя.
"""
import os
import httpx
from typing import Iterator

from src.hh_auth import get_access_token


HH_API = "https://api.hh.ru"


def _headers() -> dict:
    return {
        "Authorization": f"Bearer {get_access_token()}",
        "HH-User-Agent": os.environ.get(
            "HH_USER_AGENT",
            "hh-job-watcher/0.1 (zkos3572@gmail.com)",
        ),
    }


def search_vacancies(params: dict) -> Iterator[dict]:
    """Итеративно выгружает вакансии по параметрам поиска."""
    p = {
        "text": params["text"],
        "area": params["area"],
        "experience": params["experience"],
        "schedule": params["schedule"],
        "period": params["period_days"],
        "order_by": params["order_by"],
        "per_page": params["per_page"],
        "page": 0,
    }

    with httpx.Client(headers=_headers(), timeout=20) as client:
        while True:
            r = client.get(f"{HH_API}/vacancies", params=p)
            r.raise_for_status()
            data = r.json()

            for item in data.get("items", []):
                yield item

            if p["page"] + 1 >= data.get("pages", 0):
                break
            p["page"] += 1


def get_vacancy_full(vacancy_id: str) -> dict:
    """Получить полный текст вакансии (с описанием обязанностей и требований)."""
    with httpx.Client(headers=_headers(), timeout=20) as client:
        r = client.get(f"{HH_API}/vacancies/{vacancy_id}")
        r.raise_for_status()
        return r.json()
