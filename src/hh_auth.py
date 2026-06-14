"""
OAuth2 для HH API через Client Credentials Grant.

Не требует участия пользователя: получаем токен напрямую client_id + client_secret.
Токен живёт ~30 дней, после чего получаем новый.

Документация:
- https://github.com/hhru/api/blob/master/docs/authorization.md
- https://api.hh.ru/openapi/redoc#tag/Avtorizaciya
"""
import json
import os
import time
from typing import Optional
import httpx
from pathlib import Path


TOKEN_URL = "https://hh.ru/oauth/token"
DEFAULT_CACHE = "data/hh-token.json"


def _cache_path() -> Path:
    return Path(os.environ.get("HH_TOKEN_CACHE", DEFAULT_CACHE))


def _load_cached_token() -> Optional[dict]:
    p = _cache_path()
    if not p.exists():
        return None
    try:
        data = json.loads(p.read_text())
        # +60 сек запас на сетевую задержку
        if data.get("expires_at", 0) > time.time() + 60:
            return data
    except Exception:
        return None
    return None


def _save_token(data: dict) -> None:
    p = _cache_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data, indent=2))


def _fetch_new_token(client_id: str, client_secret: str) -> dict:
    r = httpx.post(
        TOKEN_URL,
        data={
            "grant_type": "client_credentials",
            "client_id": client_id,
            "client_secret": client_secret,
        },
        headers={
            "Content-Type": "application/x-www-form-urlencoded",
            "User-Agent": os.environ.get(
                "HH_USER_AGENT",
                "hh-job-watcher/0.1 (zkos3572@gmail.com)",
            ),
        },
        timeout=20,
    )
    r.raise_for_status()
    data = r.json()
    # expires_in приходит в секундах, конвертим в абсолютное время
    data["expires_at"] = time.time() + int(data.get("expires_in", 30 * 86400))
    return data


def get_access_token() -> str:
    """Возвращает живой access_token, обновляя при необходимости."""
    cached = _load_cached_token()
    if cached:
        return cached["access_token"]

    client_id = os.environ.get("HH_CLIENT_ID")
    client_secret = os.environ.get("HH_CLIENT_SECRET")
    if not client_id or not client_secret:
        raise ValueError(
            "HH_CLIENT_ID / HH_CLIENT_SECRET не заданы в .env. "
            "Получить на https://dev.hh.ru/admin"
        )

    data = _fetch_new_token(client_id, client_secret)
    _save_token(data)
    return data["access_token"]
