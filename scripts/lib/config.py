"""Ortak yardımcılar: config yükleme ve proje kökü çözümleme."""

from __future__ import annotations

import sys
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

PROJECT_ROOT = Path(__file__).resolve().parents[2]
CONFIG_PATH = PROJECT_ROOT / "config" / "sources.yaml"


@lru_cache(maxsize=1)
def load_config(path: Path | None = None) -> dict[str, Any]:
    cfg_path = path or CONFIG_PATH
    with cfg_path.open("r", encoding="utf-8") as fh:
        return yaml.safe_load(fh)


def project_path(relative: str) -> Path:
    """Config'teki göreli yolu proje köküne göre mutlak yola çevirir."""
    return (PROJECT_ROOT / relative).resolve()


def ensure_import_path() -> None:
    """`python scripts/foo.py` ile çalıştırıldığında `schemas` ve `lib` paketlerini bulur."""
    root = str(PROJECT_ROOT)
    if root not in sys.path:
        sys.path.insert(0, root)


def setup_console() -> None:
    """Windows konsolunda (cp1254 vb.) Kiril/Unicode çıktısını güvenli hâle getirir."""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            try:
                reconfigure(encoding="utf-8", errors="replace")
            except (ValueError, OSError):
                pass
