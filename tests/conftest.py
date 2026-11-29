"""Ortak test yardımcıları ve sahte HTTP istemcisi."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import pytest


def _bridge_system_site_packages() -> None:
    """graphify sistem Python'unda kurulu, venv'de değil.

    Sistem site-packages'i sys.path'in **sonuna** ekleriz: venv'deki paketler
    (pydantic, requests ...) önceliğini korur, yalnızca eksik olanlar
    (graphify, networkx) sistemden gelir.
    """
    import importlib.util

    if importlib.util.find_spec("graphify") is not None:
        return
    candidate = Path(sys.base_prefix) / "Lib" / "site-packages"
    if candidate.exists() and str(candidate) not in sys.path:
        sys.path.append(str(candidate))


_bridge_system_site_packages()


class FakeResponse:
    def __init__(
        self,
        *,
        text: str = "",
        json_data: Any = None,
        content: bytes | None = None,
        status_code: int = 200,
        headers: dict[str, str] | None = None,
        url: str = "",
    ) -> None:
        self.text = text
        self._json = json_data
        if content is not None:
            self.content = content
        elif json_data is not None:
            self.content = json.dumps(json_data, ensure_ascii=False).encode("utf-8")
        else:
            self.content = text.encode("utf-8")
        self.status_code = status_code
        self.headers = headers or {}
        self.url = url

    def json(self) -> Any:
        if self._json is not None:
            return self._json
        return json.loads(self.text)

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


class FakeClient:
    """URL → FakeResponse eşlemesiyle çalışan, çağrıları kaydeden istemci."""

    def __init__(self, routes: dict[str, FakeResponse]) -> None:
        self.routes = routes
        self.calls: list[tuple[str, str]] = []

    def _lookup(self, method: str, url: str) -> FakeResponse:
        self.calls.append((method, url))
        if url in self.routes:
            return self.routes[url]
        for key, response in self.routes.items():
            if url.startswith(key):
                return response
        raise AssertionError(f"Beklenmeyen istek: {method} {url}")

    def get(self, url: str, **kwargs: Any) -> FakeResponse:
        return self._lookup("GET", url)

    def post(self, url: str, **kwargs: Any) -> FakeResponse:
        return self._lookup("POST", url)

    def close(self) -> None:
        pass


@pytest.fixture
def fake_client():
    def _build(routes: dict[str, FakeResponse]) -> FakeClient:
        return FakeClient(routes)

    return _build
