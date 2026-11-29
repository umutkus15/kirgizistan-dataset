"""Ham dosya envanteri: sha256, resume ve `scraped_at` kaynağı.

Her indirilen ham dosya `data/raw/_manifest.jsonl` içinde bir satır bırakır:

    {"url","path","sha256","bytes","fetched_at","doc_type","language",
     "title","ext","extra"}

`path` proje köküne göre görelidir; `fetched_at` ISO-8601 UTC'dir ve parse
adımında kaydın `scraped_at` alanını besler.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator, Optional
from urllib.parse import unquote, urlparse

from .config import project_path


@dataclass
class ManifestEntry:
    url: str
    path: str
    sha256: str
    bytes: int
    fetched_at: str
    doc_type: str
    language: str
    title: str
    ext: str
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def absolute_path(self) -> Path:
        path = Path(self.path)
        return path if path.is_absolute() else project_path(self.path)


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


_ASCII_RE = re.compile(r"[^a-zA-Z0-9._-]+")


def slugify(value: str, fallback: str = "doc", max_length: int = 80) -> str:
    """URL/dosya adı için güvenli, deterministik slug (Kiril korunur)."""
    value = unquote(value or "").strip()
    value = re.sub(r"\s+", "-", value)
    value = re.sub(r"[^\w\u0400-\u04FF.-]+", "", value, flags=re.UNICODE)
    value = re.sub(r"-{2,}", "-", value).strip("-._")
    if not value:
        value = _ASCII_RE.sub("-", unquote(value)) or fallback
    return value[:max_length].strip("-._") or fallback


def url_stem(url: str, fallback: str = "index") -> str:
    """URL yolundan uzantısız, güvenli bir dosya kökü üretir."""
    parsed = urlparse(url)
    name = Path(unquote(parsed.path)).name
    if "." in name:
        name = name.rsplit(".", 1)[0]
    if not name:
        name = parsed.path.strip("/").replace("/", "-") or fallback
    return slugify(name, fallback=fallback)


def guess_extension(url: str, content_type: str = "") -> str:
    parsed = urlparse(url)
    suffix = Path(unquote(parsed.path)).suffix.lower()
    if suffix:
        return suffix
    ct = (content_type or "").lower()
    if "pdf" in ct:
        return ".pdf"
    if "json" in ct:
        return ".json"
    if "wordprocessingml" in ct or "msword" in ct:
        return ".docx"
    if "spreadsheetml" in ct:
        return ".xlsx"
    if "html" in ct:
        return ".html"
    return ".bin"


class Manifest:
    """Append-only JSONL envanteri; URL bazında hızlı resume indeksi tutar."""

    def __init__(self, manifest_path: Optional[Path] = None) -> None:
        self.path = manifest_path or project_path("data/raw/_manifest.jsonl")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._by_url: dict[str, ManifestEntry] = {}
        self._load()

    def _load(self) -> None:
        if not self.path.exists():
            return
        with self.path.open("r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    raw = json.loads(line)
                    entry = ManifestEntry(**raw)
                except (json.JSONDecodeError, TypeError):
                    continue
                self._by_url[entry.url] = entry

    def __contains__(self, url: str) -> bool:
        entry = self._by_url.get(url)
        return bool(entry and entry.absolute_path.exists())

    def get(self, url: str) -> Optional[ManifestEntry]:
        entry = self._by_url.get(url)
        if entry and entry.absolute_path.exists():
            return entry
        return None

    def save(
        self,
        *,
        url: str,
        content: bytes,
        destination: Path,
        doc_type: str,
        language: str,
        title: str,
        extra: Optional[dict[str, Any]] = None,
        fetched_at: Optional[str] = None,
    ) -> ManifestEntry:
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(content)
        try:
            relative = destination.resolve().relative_to(project_path("."))
            path_str = str(relative).replace("\\", "/")
        except ValueError:  # proje kökü dışında (ör. testlerde tmp_path)
            path_str = str(destination.resolve())
        entry = ManifestEntry(
            url=url,
            path=path_str,
            sha256=sha256_of(destination),
            bytes=len(content),
            fetched_at=fetched_at or utc_now_iso(),
            doc_type=doc_type,
            language=language,
            title=title,
            ext=destination.suffix.lower(),
            extra=extra or {},
        )
        self._append(entry)
        return entry

    def _append(self, entry: ManifestEntry) -> None:
        with self.path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(asdict(entry), ensure_ascii=False) + "\n")
        self._by_url[entry.url] = entry

    def entries(self) -> list[ManifestEntry]:
        """Diskte var olan, tekil (URL başına son) kayıtlar."""
        seen: dict[str, ManifestEntry] = {}
        for entry in self._by_url.values():
            if entry.absolute_path.exists():
                seen[entry.url] = entry
        return sorted(seen.values(), key=lambda e: (e.fetched_at, e.url))

    def __iter__(self) -> Iterator[ManifestEntry]:
        return iter(self.entries())

    def __len__(self) -> int:
        return len(self.entries())
