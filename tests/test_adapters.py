"""Uyarlayıcı testleri — sahte HTTP istemcisiyle, canlı ağ erişimi olmadan."""

from __future__ import annotations

import json

from scripts.lib.adapters import CbdMinjustAdapter, MkkGovAdapter, StatKgAdapter

from .conftest import FakeResponse

# ------------------------------------------------------------------ stat.gov.kg
STAT_KLASSIFIKATORY = """
<html><head><title>Классификаторы</title></head><body>
<h1>Классификаторы</h1>
<ul>
  <li><a href="/media/files/8d597c5c-6d6d-454c-91fd-5bfaf1bb729d.pdf">
      Государственный классификатор системы обозначений объектов
      административно-территориальных и территориальных единиц. (СОАТЕ)</a></li>
  <li><a href="/media/files/aaa.xlsx">Формы статистической отчетности</a></li>
  <li><a href="/ru/about/">Hakkında</a></li>
</ul></body></html>
"""


def test_stat_adapter_finds_soate_and_tables(fake_client):
    client = fake_client(
        {"https://www.stat.gov.kg/ru/klassifikatory/": FakeResponse(text=STAT_KLASSIFIKATORY)}
    )
    config = {
        "stat": {
            "base_url": "https://www.stat.gov.kg",
            "soate_markers": ["соате", "soate"],
            "pages": [{"url": "/ru/klassifikatory/", "lang": "ru"}],
        }
    }
    targets = list(StatKgAdapter().iter_targets(client, config))

    types = [t.doc_type for t in targets]
    assert types.count("stat_page") == 1
    soate = [t for t in targets if t.doc_type == "soate_classifier"]
    assert len(soate) == 1
    assert soate[0].subdir == "pdf/stat"
    assert soate[0].filename == "soate-classifier.pdf"
    assert any(t.filename == "aaa.xlsx" for t in targets)
    # /ru/about/ bir dosya değil, atlanmalı
    assert not any("about" in t.url for t in targets)


def test_stat_adapter_respects_known_urls(fake_client):
    client = fake_client(
        {"https://www.stat.gov.kg/ru/klassifikatory/": FakeResponse(text=STAT_KLASSIFIKATORY)}
    )
    config = {
        "stat": {
            "base_url": "https://www.stat.gov.kg",
            "pages": [{"url": "/ru/klassifikatory/", "lang": "ru"}],
        }
    }
    targets = list(
        StatKgAdapter().iter_targets(client, config, known_urls={"https://www.stat.gov.kg/ru/klassifikatory/"})
    )
    assert all(t.doc_type != "stat_page" for t in targets)


# --------------------------------------------------------------- cbd.minjust
CBD_SEARCH = {
    "totalResultsCount": 77,
    "filteredResultsCount": 77,
    "data": [
        {
            "documentCode": "4-837",
            "nameRu": "Закон КР «О местном самоуправлении»",
            "nameKg": "",
            "lastEdition": 42,
            "vid": "Закон",
            "dateAdopted": "1991-04-19T00:00:00",
        }
    ],
}

CBD_META = {
    "documentCode": "4-837",
    "nameRus": "Закон КР «О местном самоуправлении»",
    "nameKyr": "Жергиликтүү өз алдынча башкаруу жөнүндө",
    "refTypeId": {"nameRus": "Закон"},
    "status": {"nameRus": "Действует"},
    "dateAdopted": "1991-04-19T00:00:00",
}


def test_cbd_adapter_yields_metadata_and_docx(fake_client):
    api = "https://cbd.minjust.gov.kg/api/v1"
    client = fake_client(
        {
            f"{api}/GetDocuments": FakeResponse(json_data=CBD_SEARCH),
            f"{api}/GetDocument?DocumentCode=4-837": FakeResponse(json_data=CBD_META),
            f"{api}/GetFile?refId=42": FakeResponse(content=b"PK\x03\x04docxbytes"),
        }
    )
    config = {
        "cbd": {
            "api_base": api,
            "lang": "ru-ru",
            "page_size": 25,
            "max_pages_per_query": 1,
            "queries": [{"field": "searchByTextRu", "text": "местное самоуправление"}],
        }
    }
    targets = list(CbdMinjustAdapter().iter_targets(client, config))

    assert len(targets) == 2
    meta, docx = targets
    assert meta.filename == "4-837.json"
    assert meta.doc_type == "law"
    assert meta.extra["document_code"] == "4-837"
    assert json.loads(meta.content.decode())["nameRus"].startswith("Закон")
    assert docx.filename == "4-837.docx"
    assert docx.content.startswith(b"PK")


def test_cbd_adapter_deduplicates_document_codes(fake_client):
    api = "https://cbd.minjust.gov.kg/api/v1"
    client = fake_client(
        {
            f"{api}/GetDocuments": FakeResponse(json_data=CBD_SEARCH),
            f"{api}/GetDocument?DocumentCode=4-837": FakeResponse(json_data=CBD_META),
            f"{api}/GetFile?refId=42": FakeResponse(content=b"PKdocx"),
        }
    )
    config = {
        "cbd": {
            "api_base": api,
            "page_size": 25,
            "max_pages_per_query": 2,
            "queries": [
                {"field": "searchByTextRu", "text": "sorgu1"},
                {"field": "searchByTextRu", "text": "sorgu2"},
            ],
        }
    }
    targets = list(CbdMinjustAdapter().iter_targets(client, config))
    assert len([t for t in targets if t.filename == "4-837.json"]) == 1


# -------------------------------------------------------------------- mkk.gov
MKK_POSTS = [
    {
        "id": 101,
        "date": "2026-11-27T09:29:35",
        "link": "https://mkk.gov.kg/ru/aksy-kerben/27/",
        "type": "post",
        "title": {"rendered": "Аксы районунун Кербен шаарынын мэриясы"},
        "content": {
            "rendered": '<p>Жыйын</p><a href="https://mkk.gov.kg/wp-content/uploads/2026/11/plan.pdf">PDF</a>'
        },
        "categories": [289],
    },
    {
        "id": 102,
        "date": "2026-11-26T09:00:00",
        "link": "https://mkk.gov.kg/kyryz-konkurs/26/",
        "type": "post",
        "title": {"rendered": "Ачык конкурс жарыяланат"},
        "content": {"rendered": "<p>Вакансия</p>"},
        "categories": [300],
    },
]


def test_mkk_adapter_classifies_vacancy_and_collects_attachment(fake_client):
    client = fake_client(
        {"https://mkk.gov.kg/wp-json/wp/v2/posts": FakeResponse(json_data=MKK_POSTS)}
    )
    config = {
        "mkk": {
            "base_url": "https://mkk.gov.kg",
            "per_page": 100,
            "max_pages": 1,
            "endpoints": ["posts"],
            "vacancy_patterns": ["конкурс", "вакансия"],
            "file_extensions": [".pdf", ".docx"],
        }
    }
    targets = list(MkkGovAdapter().iter_targets(client, config))

    posts = [t for t in targets if t.subdir == "json/mkk"]
    assert {t.doc_type for t in posts} == {"announcement", "vacancy_announcement"}
    assert posts[0].language == "ru"       # /ru/ öneki
    assert posts[1].language == "kg"

    attachments = [t for t in targets if t.subdir == "pdf/mkk"]
    assert len(attachments) == 1
    assert attachments[0].url.endswith("plan.pdf")
    # iş ilanından ek indirilmez
    assert all("konkurs" not in t.url for t in attachments)


def test_cbd_adapter_handles_string_status_fields(fake_client):
    """Arama sonuçlarında status/refTypeId düz metin olabilir (gerçek API davranışı)."""
    api = "https://cbd.minjust.gov.kg/api/v1"
    item = {
        "documentCode": "1-4",
        "nameRu": "Конституция",
        "vid": "Закон",
        "status": "Изменения",
        "dateAdopted": "1978-04-20T00:00:00",
    }
    client = fake_client(
        {
            f"{api}/GetDocuments": FakeResponse(json_data={"totalResultsCount": 1, "data": [item]}),
            f"{api}/GetFile?refId": FakeResponse(content=b"PKdocx"),
        }
    )
    config = {
        "cbd": {
            "api_base": api,
            "page_size": 25,
            "max_pages_per_query": 1,
            "fetch_detail": False,
            "queries": [{"field": "searchByTextRu", "text": "конституция"}],
        }
    }
    targets = list(CbdMinjustAdapter().iter_targets(client, config))
    meta = targets[0]
    assert meta.extra["status"] == "Изменения"
    assert meta.extra["metadata_source"] == "list"
    assert meta.doc_type == "law"


def test_cbd_adapter_skips_detail_call_when_disabled(fake_client):
    api = "https://cbd.minjust.gov.kg/api/v1"
    client = fake_client(
        {
            f"{api}/GetDocuments": FakeResponse(json_data=CBD_SEARCH),
            f"{api}/GetFile?refId=42": FakeResponse(content=b"PKdocx"),
        }
    )
    config = {
        "cbd": {
            "api_base": api,
            "page_size": 25,
            "max_pages_per_query": 1,
            "fetch_detail": False,
            "queries": [{"field": "searchByTextRu", "text": "x"}],
        }
    }
    list(CbdMinjustAdapter().iter_targets(client, config))
    assert not any("GetDocument?" in method_url[1] for method_url in client.calls)


def test_mkk_adapter_paginates_until_empty(fake_client):
    client = fake_client(
        {"https://mkk.gov.kg/wp-json/wp/v2/pages": FakeResponse(json_data=[])}
    )
    config = {
        "mkk": {"base_url": "https://mkk.gov.kg", "per_page": 10, "max_pages": 5, "endpoints": ["pages"]}
    }
    assert list(MkkGovAdapter().iter_targets(client, config)) == []
