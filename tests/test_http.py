"""HTTP katmanı: rate-limit ve retry davranışı."""

from __future__ import annotations

import json

import pytest
import requests

from scripts.lib.http import (
    HttpClient,
    HttpStatusError,
    RateLimiter,
    build_client,
)


class StubSession:
    def __init__(self, responses):
        self._responses = list(responses)
        self.headers: dict[str, str] = {}
        self.calls: list[str] = []

    def request(self, method, url, **kwargs):
        self.calls.append(url)
        item = self._responses.pop(0) if len(self._responses) > 1 else self._responses[0]
        if isinstance(item, Exception):
            raise item
        return item

    def close(self):
        pass


class StubResponse:
    def __init__(self, status_code=200, text="ok", headers=None):
        self.status_code = status_code
        self.text = text
        self.headers = headers or {}
        self.content = text.encode()

    def raise_for_status(self):
        if self.status_code >= 400:
            # Gerçek istemcide olduğu gibi: 4xx/5xx yeniden denenemez hata
            raise requests.HTTPError(f"{self.status_code}")


def test_rate_limiter_enforces_delay(monkeypatch):
    sleeps: list[float] = []
    clock = {"t": 0.0}

    monkeypatch.setattr("scripts.lib.http.time.sleep", lambda s: (sleeps.append(s), clock.__setitem__("t", clock["t"] + s)))
    monkeypatch.setattr("scripts.lib.http.time.monotonic", lambda: clock["t"])

    limiter = RateLimiter(1.5)
    limiter.wait()
    limiter.wait()
    # 1.5 sn'yi tamamlamak için yaklaşık 1.5 sn uyku
    assert sleeps and 1.4 <= sleeps[-1] <= 1.6


def test_client_sets_realistic_headers():
    session = StubSession([StubResponse()])
    client = HttpClient(user_agent="TestAgent/1.0", delay_seconds=0, session=session)  # type: ignore[arg-type]
    assert session.headers["User-Agent"] == "TestAgent/1.0"
    assert "ru" in session.headers["Accept-Language"]


def test_retry_on_500_then_success(monkeypatch):
    monkeypatch.setattr("scripts.lib.http.time.sleep", lambda _s: None)
    session = StubSession([StubResponse(500), StubResponse(429), StubResponse(200, "paidir")])
    client = HttpClient(user_agent="t", delay_seconds=0, max_attempts=4, session=session)  # type: ignore[arg-type]

    response = client.get("https://example.kg/x")
    assert response.text == "paidir"
    assert len(session.calls) == 3


def test_retry_gives_up_after_max_attempts(monkeypatch):
    monkeypatch.setattr("scripts.lib.http.time.sleep", lambda _s: None)
    session = StubSession([StubResponse(503)])
    client = HttpClient(user_agent="t", delay_seconds=0, max_attempts=3, session=session)  # type: ignore[arg-type]

    with pytest.raises(HttpStatusError):
        client.get("https://example.kg/x")
    assert len(session.calls) == 3


def test_4xx_is_not_retried(monkeypatch):
    monkeypatch.setattr("scripts.lib.http.time.sleep", lambda _s: None)
    session = StubSession([StubResponse(404)])
    client = HttpClient(user_agent="t", delay_seconds=0, max_attempts=3, session=session)  # type: ignore[arg-type]

    with pytest.raises(requests.HTTPError):
        client.get("https://example.kg/yok")
    assert len(session.calls) == 1


def test_build_client_reads_config():
    config = {"http": {"delay_seconds": 2.0, "timeout_seconds": 10, "max_attempts": 2}}
    client = build_client(config)
    assert client.limiter.delay_seconds == 2.0
    assert client.timeout == 10
    client.close()


def test_client_tracks_stats(monkeypatch):
    monkeypatch.setattr("scripts.lib.http.time.sleep", lambda _s: None)
    session = StubSession([StubResponse(500), StubResponse(200, "ok")])
    client = HttpClient(user_agent="t", delay_seconds=0, max_attempts=3, session=session)  # type: ignore[arg-type]

    client.get("https://example.kg/x")
    assert client.stats["requests"] == 2
    assert client.stats["retries"] == 1
    assert client.stats["http_errors"] == 1
    assert client.stats["not_found"] == 0


def test_json_payload_decodes_utf8_without_charset():
    """Sunucu charset vermese de Kiril metin/URL'ler bozulmamalı."""
    body = json.dumps(
        {"content": {"rendered": "<a href='https://x.kg/План-кырг.pdf'>"}}, ensure_ascii=False
    ).encode("utf-8")

    class _R:
        content = body
        headers: dict[str, str] = {}
        text = ""
        encoding = "latin-1"

        def json(self):  # gerçek requests davranışını taklit et
            return json.loads(self.content.decode(self.encoding.replace("latin-1", "cp1254")))

    from scripts.lib.http import json_payload

    broken = _R().json()
    assert "План" not in broken["content"]["rendered"]  # bozuk yol

    fixed = json_payload(_R())  # type: ignore[arg-type]
    assert "План-кырг.pdf" in fixed["content"]["rendered"]


def test_transport_errors_counted(monkeypatch):
    monkeypatch.setattr("scripts.lib.http.time.sleep", lambda _s: None)
    session = StubSession([requests.ConnectionError("boom"), StubResponse(200, "ok")])
    client = HttpClient(user_agent="t", delay_seconds=0, max_attempts=3, session=session)  # type: ignore[arg-type]

    client.get("https://example.kg/x")
    assert client.stats["transport_errors"] == 1
    assert client.stats["retries"] == 1


def test_per_source_delay_override():
    config = {
        "http": {
            "delay_seconds": 1.5,
            "per_source_delay": {"stat": 6.0, "cbd": 2.0},
        }
    }
    assert build_client(config, "stat").limiter.delay_seconds == 6.0
    assert build_client(config, "cbd").limiter.delay_seconds == 2.0
    assert build_client(config, "mkk").limiter.delay_seconds == 1.5
    assert build_client(config).limiter.delay_seconds == 1.5
