"""stat.gov.kg uyarlayıcısı.

Erişim yolu: `stat.kg` TLS sertifikası geçersiz olduğu için kanonik alan adı
`https://www.stat.gov.kg`. Sayfalar SSR HTML; dosyalar `/media/files/{uuid}.{ext}`
ve `/statistics/download/{dynamic|operational|methodology}/{id}/` uçlarından gelir.
SOATE sınıflandırıcısı `/ru/klassifikatory/` sayfasında bir PDF olarak durur.
"""

from __future__ import annotations

import re
import sys
from typing import Any, Iterator, Optional
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup

from ..http import HttpClient
from ..manifest import slugify, url_stem
from .base import Adapter, FetchTarget

_FILE_HREF = re.compile(
    r"\.(pdf|xlsx|xls|docx|doc|zip)(?:\?|$)", re.IGNORECASE
)
_DOWNLOAD_HREF = re.compile(r"/statistics/download/(dynamic|operational|methodology)/\d+/?$")


class StatKgAdapter(Adapter):
    name = "stat"

    def iter_targets(
        self,
        client: HttpClient,
        config: dict[str, Any],
        *,
        limit: Optional[int] = None,
        known_urls: Optional[set[str]] = None,
    ) -> Iterator[FetchTarget]:
        cfg = config.get("stat", {})
        base = cfg.get("base_url", "https://www.stat.gov.kg").rstrip("/")
        soate_markers = [m.lower() for m in cfg.get("soate_markers", ["соате", "soate"])]
        seen: set[str] = set()
        yielded = 0

        for page in cfg.get("pages", []):
            page_url = urljoin(base + "/", page["url"].lstrip("/"))
            try:
                response = client.get(page_url)
            except requests.RequestException as exc:
                # Tek sayfa hatası tüm kaynağı düşürmesin
                print(f"  [~] sayfa atlandı {page_url}: {exc}", file=sys.stderr)
                continue
            html = response.text
            soup = BeautifulSoup(html, "lxml")

            if not self._is_known(page_url, known_urls):
                language = page.get("lang") or self._lang_from_url(page_url)
                page_filename = f"{url_stem(page_url)}-{language}.html"

                yield FetchTarget(
                    url=page_url,
                    doc_type="stat_page",
                    language=language,
                    title=self._page_title(soup) or page_url,
                    subdir="html/stat",
                    filename=page_filename,
                    content=html.encode("utf-8", errors="replace"),
                    extra={"page_url": page_url},
                )
                yielded += 1
                if limit and yielded >= limit:
                    return

            for link in soup.find_all("a", href=True):
                href = link["href"].strip()
                absolute = urljoin(page_url, href)
                if absolute in seen or self._is_known(absolute, known_urls):
                    continue
                if not (_FILE_HREF.search(absolute) or _DOWNLOAD_HREF.search(absolute)):
                    continue
                seen.add(absolute)

                text = re.sub(r"\s+", " ", link.get_text(" ", strip=True))
                lowered = text.lower()
                is_soate = any(marker in lowered for marker in soate_markers)
                doc_type = "soate_classifier" if is_soate else "stat_table"
                ext = self._extension(absolute)
                language = page.get("lang") or self._lang_from_url(page_url)

                filename = f"{url_stem(absolute)}{ext}"
                if is_soate:
                    filename = "soate-classifier" + ext

                yield FetchTarget(
                    url=absolute,
                    doc_type=doc_type,
                    language=language,
                    title=text or filename,
                    subdir=self._subdir(ext),
                    filename=filename,
                    extra={
                        "page_url": page_url,
                        "link_text": text,
                        "is_soate": is_soate,
                    },
                )
                yielded += 1
                if limit and yielded >= limit:
                    return

    # ---------------------------------------------------------------- helpers
    @staticmethod
    def _page_title(soup: BeautifulSoup) -> str:
        for selector in ("h1", "title"):
            node = soup.find(selector)
            if node:
                text = re.sub(r"\s+", " ", node.get_text(" ", strip=True))
                if text:
                    return text
        return ""

    @staticmethod
    def _extension(url: str) -> str:
        suffix = urlparse(url).path.rsplit(".", 1)
        if len(suffix) == 2 and len(suffix[1]) in (2, 3, 4):
            return "." + suffix[1].lower()
        return ".bin"  # Content-Type'tan indirme sırasında türetilir

    @staticmethod
    def _subdir(ext: str) -> str:
        mapping = {
            ".pdf": "pdf",
            ".xlsx": "xlsx",
            ".xls": "xlsx",
            ".docx": "docx",
            ".doc": "docx",
            ".zip": "archives",
            ".bin": "misc",
        }
        return f"{mapping.get(ext, 'misc')}/stat"

    @staticmethod
    def _lang_from_url(url: str) -> str:
        return "kg" if "/kg/" in url else "ru"


__all__ = ["StatKgAdapter", "slugify"]
