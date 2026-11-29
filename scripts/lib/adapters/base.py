"""Uyarlayıcıların ortak arayüzü."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Iterator, Optional

from ..http import HttpClient


@dataclass
class FetchTarget:
    """İndirilecek tek bir ham kaynak (sayfa, JSON, PDF, DOCX, XLSX)."""

    url: str
    doc_type: str
    language: str
    title: str
    subdir: str
    filename: str
    extra: dict[str, Any] = field(default_factory=dict)
    method: str = "GET"
    payload: Optional[dict[str, Any]] = None
    headers: dict[str, str] = field(default_factory=dict)
    # Keşif sırasında zaten indirildiyse tekrar istek atmayı önler
    content: Optional[bytes] = None


class Adapter:
    name: str = "base"

    def iter_targets(
        self,
        client: HttpClient,
        config: dict[str, Any],
        *,
        limit: Optional[int] = None,
        known_urls: Optional[set[str]] = None,
    ) -> Iterator[FetchTarget]:
        raise NotImplementedError

    @staticmethod
    def _is_known(url: str, known: Optional[set[str]]) -> bool:
        return bool(known and url in known)


__all__ = ["Adapter", "FetchTarget"]
