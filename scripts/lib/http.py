"""Rate-limit'li, retry'lı HTTP istemcisi.

Tüm istekler tek bir token-bucket üzerinden geçer; iki istek arasında en az
`delay_seconds` (varsayılan 1.5 sn) beklenir. tenacity ile üstel geri çekilme
uygulanır; 429 yanıtlarında `Retry-After` başlığına saygı duyulur.
"""

from __future__ import annotations

import json
import threading
import time
from typing import Any, Optional

import requests
from tenacity import (
    RetryCallState,
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential_jitter,
)

RETRYABLE_STATUS = {408, 425, 429, 500, 502, 503, 504}


class RateLimiter:
    """Ardışık istekler arasında minimum aralığı garanti eden basit kilit."""

    def __init__(self, delay_seconds: float) -> None:
        self.delay_seconds = max(0.0, delay_seconds)
        self._lock = threading.Lock()
        self._last = 0.0

    def wait(self) -> None:
        with self._lock:
            now = time.monotonic()
            elapsed = now - self._last
            if elapsed < self.delay_seconds:
                time.sleep(self.delay_seconds - elapsed)
            self._last = time.monotonic()


class HttpStatusError(requests.HTTPError):
    """Yeniden denenebilir HTTP durum kodu."""


def _retry_after(state: RetryCallState) -> None:
    """429 yanıtında sunucunun istediği süre kadar bekle."""
    exc = state.outcome.exception() if state.outcome else None
    response = getattr(exc, "response", None)
    if response is None:
        return
    header = response.headers.get("Retry-After")
    if not header:
        return
    try:
        seconds = float(header)
    except ValueError:
        return
    time.sleep(min(seconds, 120.0))


def json_payload(response: requests.Response) -> Any:
    """JSON gövdesini daima UTF-8 olarak çözer.

    `response.json()` sunucu charset belirtmediğinde latin-1'e düşüp Kiril
    metni/URL'leri bozuyor; bu da sonraki indirmelerde 404'e yol açıyor.
    """
    raw = response.content
    for encoding in ("utf-8-sig", "utf-8", "cp1251"):
        try:
            return json.loads(raw.decode(encoding))
        except (UnicodeDecodeError, json.JSONDecodeError):
            continue
    return json.loads(raw.decode("utf-8", errors="replace"))


def field_name(value: Any) -> str | None:
    """Klasifikatör alanı bazen sözlük (nameRus), bazen düz metin döner."""
    if isinstance(value, dict):
        text = value.get("nameRus") or value.get("nameKyr")
        if not text:
            return None
        return str(text).strip() or None
    if isinstance(value, str):
        return value.strip() or None
    return None


class HttpClient:
    def __init__(
        self,
        user_agent: str,
        accept_language: str = "ru,kg;q=0.9,en;q=0.7",
        delay_seconds: float = 1.5,
        timeout_seconds: int = 45,
        max_attempts: int = 5,
        session: Optional[requests.Session] = None,
    ) -> None:
        self.limiter = RateLimiter(delay_seconds)
        self.timeout = timeout_seconds
        self.session = session or requests.Session()
        self.session.headers.update(
            {
                "User-Agent": " ".join(user_agent.split()),
                "Accept-Language": accept_language,
                "Accept": (
                    "text/html,application/xhtml+xml,application/xml;q=0.9,"
                    "application/json;q=0.9,*/*;q=0.8"
                ),
            }
        )
        self.max_attempts = max_attempts
        self.stats: dict[str, int] = {
            "requests": 0,
            "retries": 0,
            "http_errors": 0,
            "transport_errors": 0,
            "not_found": 0,
        }
        self._request = retry(
            stop=stop_after_attempt(max_attempts),
            wait=wait_exponential_jitter(initial=1, max=32, jitter=1),
            retry=retry_if_exception_type(
                (requests.ConnectionError, requests.Timeout, HttpStatusError)
            ),
            reraise=True,
            before_sleep=self._on_retry,
            after=_retry_after,
        )(self._send)

    def _on_retry(self, state: RetryCallState) -> None:
        self.stats["retries"] += 1

    def _send(self, method: str, url: str, **kwargs: Any) -> requests.Response:
        self.limiter.wait()
        self.stats["requests"] += 1
        kwargs.setdefault("timeout", self.timeout)
        try:
            response = self.session.request(method, url, **kwargs)
        except (requests.ConnectionError, requests.Timeout):
            self.stats["transport_errors"] += 1
            raise
        if response.status_code in RETRYABLE_STATUS:
            self.stats["http_errors"] += 1
            raise HttpStatusError(
                f"{response.status_code} {method} {url}", response=response
            )
        if response.status_code == 404:
            self.stats["not_found"] += 1
        response.raise_for_status()
        return response

    def get(self, url: str, **kwargs: Any) -> requests.Response:
        return self._request("GET", url, **kwargs)

    def post(self, url: str, **kwargs: Any) -> requests.Response:
        return self._request("POST", url, **kwargs)

    def close(self) -> None:
        self.session.close()

    def __enter__(self) -> "HttpClient":
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()


def build_client(config: dict[str, Any], source: str | None = None) -> HttpClient:
    http_cfg = config.get("http", {})
    delay = float(http_cfg.get("delay_seconds", 1.5))
    overrides = http_cfg.get("per_source_delay") or {}
    if source and source in overrides:
        delay = float(overrides[source])
    return HttpClient(
        user_agent=http_cfg.get(
            "user_agent",
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36",
        ),
        accept_language=http_cfg.get("accept_language", "ru,kg;q=0.9,en;q=0.7"),
        delay_seconds=delay,
        timeout_seconds=int(http_cfg.get("timeout_seconds", 45)),
        max_attempts=int(http_cfg.get("max_attempts", 5)),
    )
