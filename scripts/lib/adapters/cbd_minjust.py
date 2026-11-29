"""cbd.minjust.gov.kg uyarlayıcısı.

Site bir React SPA; HTML kazıması işlemez. JS bundle'ından çıkarılan ve canlı
test edilen JSON API kullanılır:

* ``POST /api/v1/GetDocuments?pageNumber=N&pageSize=M`` + ``{"searchByTextRu": "..."}``
* ``GET  /api/v1/GetDocument?DocumentCode=...&lang=ru-ru``  → metadata
* ``GET  /api/v1/GetFile?refId={editionId}&lang=ru-ru``      → DOCX tam metin
"""

from __future__ import annotations

import json
from typing import Any, Iterator, Optional

import requests

from ..http import HttpClient, field_name, json_payload
from ..manifest import slugify
from .base import Adapter, FetchTarget


def _name_of(value: Any) -> str | None:
    """Geriye dönük uyumluluk: paylaşılan `field_name` yardımcısı."""
    return field_name(value)


_DOCTYPE_BY_REF = (
    ("закон", "law"),
    ("кодекс", "law"),
    ("постановлен", "govt_act"),
    ("указ", "govt_act"),
    ("распоряжен", "govt_act"),
    ("регламент", "regulation"),
    ("положен", "regulation"),
    ("правил", "regulation"),
    ("инструкц", "regulation"),
)


class CbdMinjustAdapter(Adapter):
    name = "cbd"

    def iter_targets(
        self,
        client: HttpClient,
        config: dict[str, Any],
        *,
        limit: Optional[int] = None,
        known_urls: Optional[set[str]] = None,
    ) -> Iterator[FetchTarget]:
        cfg = config.get("cbd", {})
        api = cfg.get("api_base", "https://cbd.minjust.gov.kg/api/v1").rstrip("/")
        lang = cfg.get("lang", "ru-ru")
        page_size = int(cfg.get("page_size", 25))
        max_pages = int(cfg.get("max_pages_per_query", 10))
        fetch_detail = bool(cfg.get("fetch_detail", True))
        queries = cfg.get("queries", [])

        seen_codes: set[str] = set()
        yielded = 0
        headers = {"Content-Type": "application/json", "Accept": "application/json"}

        for query in queries:
            field = query.get("field", "searchByTextRu")
            text = query.get("text")
            if not text:
                continue
            body = {field: text}
            for page in range(1, max_pages + 1):
                try:
                    response = client.post(
                        f"{api}/GetDocuments",
                        params={"pageNumber": page, "pageSize": page_size},
                        json=body,
                        headers=headers,
                    )
                    payload = json_payload(response)
                except (requests.RequestException, ValueError):
                    break

                records = payload.get("data") or []
                if not records:
                    break

                for item in records:
                    code = str(item.get("documentCode") or "").strip()
                    if not code or code in seen_codes:
                        continue
                    seen_codes.add(code)

                    meta_url = f"{api}/GetDocument?DocumentCode={code}&lang={lang}"
                    target = self._build_metadata_target(
                        client, meta_url, code, item, lang, fetch_detail=fetch_detail
                    )
                    if target is None:
                        continue
                    yield target
                    yielded += 1

                    file_target = self._build_file_target(client, api, code, item, lang)
                    if file_target is not None:
                        yield file_target
                        yielded += 1

                    if limit and yielded >= limit:
                        return

                total = payload.get("totalResultsCount") or 0
                if page * page_size >= total:
                    break

    # ---------------------------------------------------------------- helpers
    def _build_metadata_target(
        self,
        client: HttpClient,
        meta_url: str,
        code: str,
        item: dict[str, Any],
        lang: str,
        fetch_detail: bool = True,
    ) -> Optional[FetchTarget]:
        if fetch_detail:
            try:
                response = client.get(
                    meta_url, headers={"Accept": "application/json"}
                )
                metadata = json_payload(response)
            except (requests.RequestException, ValueError):
                metadata = item
            source = "api"
        else:
            # Arama sonucu satırı zaten ad/tür/durum/tarih taşır; tekrar istemeyiz
            metadata = item
            source = "list"
        content = json.dumps(metadata, ensure_ascii=False).encode("utf-8")

        title = (
            metadata.get("nameRus")
            or metadata.get("nameKyr")
            or item.get("nameRu")
            or item.get("nameKg")
            or code
        )
        title = " ".join(str(title).split())
        doc_type = self._doc_type(metadata, item)

        return FetchTarget(
            url=meta_url,
            doc_type=doc_type,
            language="ru",
            title=title or code,
            subdir="json/cbd",
            filename=f"{slugify(code, fallback='doc')}.json",
            content=content,
            extra={
                "document_code": code,
                "api_lang": lang,
                "metadata_source": source,
                "ref_type": _name_of(metadata.get("refTypeId") or item.get("vid"))
                or item.get("vid"),
                "status": _name_of(metadata.get("status")) or _name_of(item.get("status")),
                "date_adopted": metadata.get("dateAdopted"),
                "has_kg": bool(metadata.get("nameKyr") or item.get("nameKg")),
            },
        )

    def _build_file_target(
        self,
        client: HttpClient,
        api: str,
        code: str,
        item: dict[str, Any],
        lang: str,
    ) -> Optional[FetchTarget]:
        ref_id = item.get("lastEdition")
        if not ref_id:
            return None
        file_url = f"{api}/GetFile?refId={ref_id}&lang={lang}"
        try:
            response = client.get(file_url)
        except requests.RequestException:
            return None

        content = response.content
        if not content or not content.startswith(b"PK"):
            # DOCX (PK zip) değilse ham metin/XML olabilir; yine de sakla
            if not content:
                return None

        return FetchTarget(
            url=file_url,
            doc_type="law_document",
            language="ru",
            title=" ".join(str(item.get("nameRu") or code).split()),
            subdir="docx/cbd",
            filename=f"{slugify(code, fallback='doc')}.docx",
            content=content,
            extra={
                "document_code": code,
                "edition_id": ref_id,
                "api_lang": lang,
                # Tam metin .docx'i metadata JSON'undan bağımsız sınıflayabilmek için
                "ref_type": item.get("vid"),
                "status": item.get("status"),
                "date_adopted": item.get("dateAdopted"),
            },
        )

    @staticmethod
    def _doc_type(metadata: dict[str, Any], item: dict[str, Any]) -> str:
        name = " ".join(
            str(_name_of(metadata.get("refTypeId")) or item.get("vid") or "").split()
        ).lower()
        for marker, doc_type in _DOCTYPE_BY_REF:
            if marker in name:
                return doc_type
        return "regulation"


__all__ = ["CbdMinjustAdapter"]
