"""
Минимальный клиент GigaChat API от Сбера.

Документация: https://developers.sber.ru/docs/ru/gigachat/api/overview

Авторизация двухшаговая:
1. По Authorization Key (base64 client_id:client_secret) получаем access_token
2. С access_token дёргаем chat/completions

Access_token живёт 30 минут — кэшируем с запасом.

GigaChat использует корневой сертификат «Минцифры РФ», который не во всех
системных CA-bundle. Для простоты MVP используем verify=False, в проде
надо подкинуть корневой сертификат в системный CA.
"""
import time
import uuid
import urllib3
import httpx

# Отключаем варнинги о невалидных сертах — мы знаем что делаем (verify=False для GigaChat)
urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

OAUTH_URL = "https://ngw.devices.sberbank.ru:9443/api/v2/oauth"
CHAT_URL = "https://gigachat.devices.sberbank.ru/api/v1/chat/completions"


class GigaChatClient:
    def __init__(self, authorization_key: str, scope: str = "GIGACHAT_API_PERS"):
        """
        authorization_key — base64-строка из личного кабинета Сбер Developer Portal
        scope — GIGACHAT_API_PERS (физ.лицо) | GIGACHAT_API_B2B (бизнес)
        """
        self.auth_key = authorization_key
        self.scope = scope
        self._token: str | None = None
        self._token_expires_at: float = 0.0

    def _get_token(self) -> str:
        # +60 секунд запас на сетевую задержку
        if self._token and time.time() < self._token_expires_at - 60:
            return self._token

        r = httpx.post(
            OAUTH_URL,
            headers={
                "Authorization": f"Basic {self.auth_key}",
                "RqUID": str(uuid.uuid4()),
                "Content-Type": "application/x-www-form-urlencoded",
                "Accept": "application/json",
            },
            data={"scope": self.scope},
            verify=False,
            timeout=20,
        )
        r.raise_for_status()
        data = r.json()
        self._token = data["access_token"]
        # GigaChat возвращает expires_at в миллисекундах (unix timestamp)
        self._token_expires_at = data["expires_at"] / 1000
        return self._token

    def chat(
        self,
        prompt: str,
        model: str = "GigaChat",
        max_tokens: int = 1024,
        temperature: float = 0.3,
    ) -> str:
        token = self._get_token()

        r = httpx.post(
            CHAT_URL,
            headers={
                "Authorization": f"Bearer {token}",
                "Content-Type": "application/json",
                "Accept": "application/json",
            },
            json={
                "model": model,
                "messages": [{"role": "user", "content": prompt}],
                "max_tokens": max_tokens,
                "temperature": temperature,
            },
            verify=False,
            timeout=60,
        )
        r.raise_for_status()
        data = r.json()
        return data["choices"][0]["message"]["content"]
