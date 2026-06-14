"""
OAuth2 Authorization Code Grant для HH API — авторизация ОТ ИМЕНИ ПОЛЬЗОВАТЕЛЯ.

В отличие от Client Credentials (hh_auth.py — для поиска вакансий без юзера),
этот модуль нужен чтобы:
  - читать резюме пользователя
  - отправлять отклики на вакансии
  - получать историю переписки с работодателями

Сценарий:
  1. Скрипт открывает в браузере https://hh.ru/oauth/authorize?...
  2. Пользователь логинится, разрешает приложению доступ
  3. HH перенаправляет на http://localhost:8000/callback?code=...
  4. Локальный HTTP-сервер ловит code → обменивает на access_token + refresh_token
  5. Токены сохраняются в data/user-token.json
  6. Дальше API дёргается с этим токеном; refresh_token используется для обновления

Документация: https://github.com/hhru/api/blob/master/docs/authorization.md
"""
import json
import os
import time
import socket
import threading
import urllib.parse
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Optional

import httpx


AUTHORIZE_URL = "https://hh.ru/oauth/authorize"
TOKEN_URL = "https://hh.ru/oauth/token"
DEFAULT_REDIRECT = "http://localhost:8000/callback"
DEFAULT_CACHE = "data/user-token.json"


# Глобально храним полученный code между потоками
_code_holder = {"code": None, "error": None}


class _CallbackHandler(BaseHTTPRequestHandler):
    """Локальный HTTP-сервер для приёма OAuth callback от HH."""

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        params = urllib.parse.parse_qs(parsed.query)

        if "code" in params:
            _code_holder["code"] = params["code"][0]
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(
                "<!DOCTYPE html><html><head><meta charset='utf-8'></head>"
                "<body style='font-family:sans-serif;padding:40px;'>"
                "<h2>OK</h2>"
                "<p>Авторизация прошла. Вернись в терминал.</p>"
                "<p>Это окно можно закрыть.</p>"
                "</body></html>".encode("utf-8")
            )
        elif "error" in params:
            _code_holder["error"] = params.get("error_description", ["error"])[0]
            self.send_response(400)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(
                f"<h2>Ошибка авторизации</h2><p>{_code_holder['error']}</p>".encode()
            )
        else:
            self.send_response(404)
            self.end_headers()

    def log_message(self, format, *args):
        pass  # глушим стандартный лог


def _cache_path() -> Path:
    return Path(os.environ.get("HH_USER_TOKEN_CACHE", DEFAULT_CACHE))


def _load_cached() -> Optional[dict]:
    p = _cache_path()
    if not p.exists():
        return None
    try:
        return json.loads(p.read_text())
    except Exception:
        return None


def _save_cached(data: dict) -> None:
    p = _cache_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data, indent=2))


def _exchange_code(client_id: str, client_secret: str, code: str, redirect_uri: str) -> dict:
    r = httpx.post(
        TOKEN_URL,
        data={
            "grant_type": "authorization_code",
            "client_id": client_id,
            "client_secret": client_secret,
            "code": code,
            "redirect_uri": redirect_uri,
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
    data["expires_at"] = time.time() + int(data.get("expires_in", 14 * 24 * 3600))
    return data


def _refresh(client_id: str, client_secret: str, refresh_token: str) -> dict:
    r = httpx.post(
        TOKEN_URL,
        data={
            "grant_type": "refresh_token",
            "client_id": client_id,
            "client_secret": client_secret,
            "refresh_token": refresh_token,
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
    data["expires_at"] = time.time() + int(data.get("expires_in", 14 * 24 * 3600))
    return data


def run_interactive_login(client_id: str, client_secret: str, redirect_uri: str = DEFAULT_REDIRECT) -> dict:
    """
    Интерактивный flow: открывает браузер, ждёт callback, обменивает code на токены.
    Возвращает словарь с токенами и сохраняет в data/user-token.json.
    """
    # 1. Поднимаем локальный сервер
    host_port = redirect_uri.replace("http://", "").split("/")[0]
    host, port = host_port.split(":")
    port = int(port)

    server = HTTPServer((host, port), _CallbackHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    # 2. Формируем URL и открываем браузер
    params = {
        "response_type": "code",
        "client_id": client_id,
        "redirect_uri": redirect_uri,
    }
    url = f"{AUTHORIZE_URL}?" + urllib.parse.urlencode(params)
    print(f"\nОткрываю браузер для авторизации в HH...")
    print(f"Если браузер не открылся — открой ссылку вручную:\n  {url}\n")
    webbrowser.open(url)

    # 3. Ждём callback
    print("Жду callback от HH (логинься, нажми «Разрешить»)...")
    deadline = time.time() + 300  # 5 минут максимум
    while _code_holder["code"] is None and _code_holder["error"] is None:
        if time.time() > deadline:
            server.shutdown()
            raise TimeoutError("Не дождался callback за 5 минут")
        time.sleep(0.5)

    server.shutdown()

    if _code_holder["error"]:
        raise RuntimeError(f"OAuth ошибка: {_code_holder['error']}")

    code = _code_holder["code"]
    print(f"\nПолучил code от HH. Меняю на токен...")

    # 4. Обмениваем code на токены
    data = _exchange_code(client_id, client_secret, code, redirect_uri)
    _save_cached(data)

    print(f"✅ Авторизация успешна.")
    print(f"   access_token (первые 16): {data['access_token'][:16]}...")
    print(f"   refresh_token есть: {bool(data.get('refresh_token'))}")
    print(f"   истекает через: {int(data.get('expires_in', 0)) // 3600} часов")
    print(f"   сохранил в {_cache_path()}")
    return data


def get_user_token() -> str:
    """
    Возвращает живой user-access-token, обновляя через refresh при необходимости.
    Бросает исключение если ещё не было интерактивного логина.
    """
    cached = _load_cached()
    if not cached:
        raise RuntimeError(
            "Нет сохранённого user-токена. Запусти один раз:\n"
            "  python -m src.hh_user_auth"
        )

    # Если access_token ещё живёт — используем его
    if cached.get("expires_at", 0) > time.time() + 60:
        return cached["access_token"]

    # Иначе обновляем
    client_id = os.environ.get("HH_CLIENT_ID")
    client_secret = os.environ.get("HH_CLIENT_SECRET")
    if not client_id or not client_secret:
        raise ValueError("HH_CLIENT_ID / HH_CLIENT_SECRET не заданы в .env")

    refresh_token = cached.get("refresh_token")
    if not refresh_token:
        raise RuntimeError("Нет refresh_token, повтори интерактивный логин")

    new = _refresh(client_id, client_secret, refresh_token)
    # HH иногда не возвращает refresh_token в ответе refresh — переносим из старого
    if "refresh_token" not in new:
        new["refresh_token"] = refresh_token
    _save_cached(new)
    return new["access_token"]


# Точка входа для ручного запуска авторизации
if __name__ == "__main__":
    from dotenv import load_dotenv
    load_dotenv()

    cid = os.environ.get("HH_CLIENT_ID")
    csec = os.environ.get("HH_CLIENT_SECRET")
    if not cid or not csec:
        print("Ошибка: в .env нет HH_CLIENT_ID / HH_CLIENT_SECRET")
        raise SystemExit(1)

    run_interactive_login(cid, csec)
