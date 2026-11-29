"""mkk.gov.kg uyarlayıcısı.

WordPress tabanlı; açık WP REST API kullanılır:

* ``/wp-json/wp/v2/posts``, ``/wp-json/wp/v2/pages``, ``/wp-json/wp/v2/categories``
* Gövde ``content.rendered`` alanında gelir; ekler ``/wp-content/uploads/YYYY/MM/``
  altında PDF/DOCX olarak durur.
* Kırgızca varsayılan dil; Rusça içerik ``/ru/`` önekli bağlantılardadır.
"""

from __future__ import annotations

import json
import re
from typing import Any, Iterator, Optional
from urllib.parse import urlparse

from ..http import HttpClient, json_payload
from ..manifest import slugify
from .base import Adapter, FetchTarget

_ATTACHMENT = re.compile(
    r"https?://[^\s\"'<>]+?\.(?:pdf|docx|doc)(?:\?[^\s\"'<>]*)?", re.IGNORECASE
)
_FIELDS = "id,date,link,title,content,categories,type"


class MkkGovAdapter(Adapter):
    name = "mkk"

    def iter_targets(
        self,
        client: HttpClient,
        config: dict[str, Any],
        *,
        limit: Optional[int] = None,
        known_urls: Optional[set[str]] = None,
    ) -> Iterator[FetchTarget]:
        cfg = config.get("mkk", {})
        base = cfg.get("base_url", "https://mkk.gov.kg").rstrip("/")
        per_page = int(cfg.get("per_page", 100))
        max_pages = int(cfg.get("max_pages", 10))
        endpoints = cfg.get("endpoints", ["posts", "pages"])
        vacancy_patterns = [
            p.lower() for p in cfg.get("vacancy_patterns", ["вакансия", "сынак", "конкурс"])
        ]
        attachment_exts = tuple(
            e.lower() for e in cfg.get("file_extensions", [".pdf", ".docx", ".doc"])
        )

        yielded = 0
        seen_attachments: set[str] = set()

        for endpoint in endpoints:
            for page in range(1, max_pages + 1):
                url = (
                    f"{base}/wp-json/wp/v2/{endpoint}"
                    f"?per_page={per_page}&page={page}&_fields={_FIELDS}"
                )
                try:
                    response = client.get(url, headers={"Accept": "application/json"})
                    items = json_payload(response)
                except Exception:
                    break
                if not isinstance(items, list) or not items:
                    break

                for item in items:
                    title_html = (item.get("title") or {}).get("rendered", "")
                    link = item.get("link") or ""
                    title = re.sub(r"<[^>]+>", "", title_html)
                    title = " ".join(title.split()) or f"{endpoint}-{item.get('id')}"
                    language = "ru" if urlparse(link).path.lower().startswith("/ru/") else "kg"
                    lowered = title.lower()
                    doc_type = (
                        "vacancy_announcement"
                        if any(p in lowered for p in vacancy_patterns)
                        else "announcement"
                    )
                    extra = {
                        "wp_id": item.get("id"),
                        "wp_type": item.get("type", endpoint),
                        "date": item.get("date"),
                        "categories": item.get("categories", []),
                        "link": link,
                    }

                    item_url = f"{base}/wp-json/wp/v2/{endpoint}/{item.get('id')}?_fields={_FIELDS}"
                    if not self._is_known(item_url, known_urls):
                        yield FetchTarget(
                            url=item_url,
                            doc_type=doc_type,
                            language=language,
                            title=title,
                            subdir="json/mkk",
                            filename=f"{endpoint}-{item.get('id')}.json",
                            content=json.dumps(item, ensure_ascii=False).encode("utf-8"),
                            extra=extra,
                        )
                        yielded += 1
                        if limit and yielded >= limit:
                            return

                    # Ek dosyalar: yalnızca duyuru/rapor niteliğindeki içeriklerde
                    if doc_type == "vacancy_announcement":
                        continue
                    html = (item.get("content") or {}).get("rendered", "")
                    count = 0
                    for match in _ATTACHMENT.finditer(html):
                        attachment = match.group(0)
                        parsed = urlparse(attachment)
                        ext = "." + parsed.path.rsplit(".", 1)[-1].lower()
                        if ext not in attachment_exts:
                            continue
                        if attachment in seen_attachments or self._is_known(
                            attachment, known_urls
                        ):
                            continue
                        seen_attachments.add(attachment)
                        name = slugify(
                            parsed.path.rsplit("/", 1)[-1], fallback="attachment"
                        )
                        subdir = "pdf/mkk" if ext == ".pdf" else "docx/mkk"
                        yield FetchTarget(
                            url=attachment,
                            doc_type=doc_type,
                            language=language,
                            title=title,
                            subdir=subdir,
                            filename=name if name.endswith(ext) else name + ext,
                            extra={**extra, "parent_title": title},
                        )
                        yielded += 1
                        count += 1
                        if limit and yielded >= limit:
                            return
                        if count >= 3:
                            break

    @staticmethod
    def _attachment_urls(html: str) -> list[str]:
        return [m.group(0) for m in _ATTACHMENT.finditer(html or "")]


__all__ = ["MkkGovAdapter"]
