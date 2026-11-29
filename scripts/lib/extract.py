"""Ham dosyalardan metin çıkarma yardımcıları.

Formatlar: HTML (BeautifulSoup), PDF (pdfplumber), DOCX (python-docx),
XLSX (openpyxl → Markdown tablo), JSON (WP/CBD yükleri).
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from bs4 import BeautifulSoup

_HTML_DROP = ("script", "style", "noscript", "nav", "footer", "header", "form", "svg")


def clean_text(text: str) -> str:
    text = (text or "").replace("\u00a0", " ").replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"[ \t\f\v]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    lines = [line.strip() for line in text.split("\n")]
    return "\n".join(lines).strip()


def html_to_text(html: str, selector: str | None = None) -> str:
    soup = BeautifulSoup(html, "lxml")
    for tag in soup(_HTML_DROP):
        tag.decompose()
    root = soup.select_one(selector) if selector else None
    root = root or soup.body or soup
    return clean_text(root.get_text("\n", strip=True))


def html_title(html: str) -> str:
    soup = BeautifulSoup(html, "lxml")
    for selector in ("h1", "title"):
        node = soup.find(selector)
        if node:
            text = " ".join(node.get_text(" ", strip=True).split())
            if text:
                return text
    return ""


def pdf_to_text(path: Path) -> str:
    import pdfplumber

    parts: list[str] = []
    with pdfplumber.open(str(path)) as pdf:
        for page in pdf.pages:
            page_text = page.extract_text() or ""
            if page_text:
                parts.append(page_text)
            for table in page.extract_tables() or []:
                for row in table:
                    cells = [clean_text(c or "") for c in row]
                    if any(cells):
                        parts.append(" | ".join(cells))
    return clean_text("\n".join(parts))


def docx_to_text(path: Path) -> str:
    import docx

    document = docx.Document(str(path))
    parts = [p.text for p in document.paragraphs if p.text and p.text.strip()]
    for table in document.tables:
        for row in table.rows:
            cells = [cell.text.strip() for cell in row.cells]
            if any(cells):
                parts.append(" | ".join(cells))
    return clean_text("\n".join(parts))


def xlsx_to_markdown(path: Path, max_rows: int = 3000, max_cols: int = 40) -> str:
    from openpyxl import load_workbook

    try:
        workbook = load_workbook(filename=str(path), read_only=True, data_only=True)
    except Exception:
        # .xls (BIFF) openpyxl ile açılmaz; boş dönüp parse raporunda görünür
        return ""

    blocks: list[str] = []
    for sheet in workbook.worksheets:
        rows: list[list[str]] = []
        for index, row in enumerate(sheet.iter_rows(values_only=True)):
            if index >= max_rows:
                break
            cells = ["" if v is None else str(v) for v in row[:max_cols]]
            if not any(c.strip() for c in cells):
                continue
            rows.append([c.replace("|", "/").strip() for c in cells])
        if not rows:
            continue
        width = max(len(r) for r in rows)
        header, *body = rows
        header = header + [""] * (width - len(header))
        lines = [
            f"### Sayfa: {sheet.title}",
            "",
            "| " + " | ".join(header) + " |",
            "| " + " | ".join(["---"] * width) + " |",
        ]
        for row in body:
            row = row + [""] * (width - len(row))
            lines.append("| " + " | ".join(row) + " |")
        blocks.append("\n".join(lines))
    workbook.close()
    return clean_text("\n\n".join(blocks))


def xls_to_markdown(path: Path, max_rows: int = 3000, max_cols: int = 40) -> str:
    """.xls (BIFF) dosyalarını xlrd ile okur; openpyxl desteklemez."""
    try:
        import xlrd
    except ImportError:
        return ""
    try:
        workbook = xlrd.open_workbook(str(path), on_demand=True)
    except Exception:
        return ""

    blocks: list[str] = []
    for sheet_name in workbook.sheet_names():
        sheet = workbook.sheet_by_name(sheet_name)
        rows: list[list[str]] = []
        for index in range(min(sheet.nrows, max_rows)):
            cells = [
                "" if value in ("", None) else str(value)
                for value in sheet.row_values(index)[:max_cols]
            ]
            if not any(c.strip() for c in cells):
                continue
            rows.append([c.replace("|", "/").strip() for c in cells])
        if not rows:
            continue
        width = max(len(r) for r in rows)
        header, *body = rows
        header = header + [""] * (width - len(header))
        lines = [
            f"### Sayfa: {sheet_name}",
            "",
            "| " + " | ".join(header) + " |",
            "| " + " | ".join(["---"] * width) + " |",
        ]
        for row in body:
            row = row + [""] * (width - len(row))
            lines.append("| " + " | ".join(row) + " |")
        blocks.append("\n".join(lines))
    try:
        workbook.release_resources()
    except Exception:
        pass
    return clean_text("\n\n".join(blocks))


def zip_members(path: Path, max_members: int = 40) -> list[tuple[str, str]]:
    """ZIP içindeki XLSX/XLS tablolarını (üye adı, Markdown) olarak döndürür."""
    import shutil
    import tempfile
    import zipfile

    try:
        archive = zipfile.ZipFile(path)
    except (zipfile.BadZipFile, OSError):
        return []

    results: list[tuple[str, str]] = []
    tempdir = Path(tempfile.mkdtemp(prefix="kirgiz_zip_"))
    try:
        members = [
            name
            for name in archive.namelist()
            if not name.endswith("/")
            and Path(name).suffix.lower() in (".xlsx", ".xlsm", ".xls")
        ]
        for name in members[:max_members]:
            # Zip Slip koruması: hedef her zaman geçici dizin içinde kalır
            target = (tempdir / Path(name).name).resolve()
            if tempdir.resolve() not in target.parents:
                continue
            try:
                with archive.open(name) as source, target.open("wb") as destination:
                    shutil.copyfileobj(source, destination)
            except (OSError, zipfile.BadZipFile):
                continue
            if target.suffix.lower() == ".xls":
                content = xls_to_markdown(target)
            else:
                content = xlsx_to_markdown(target)
            if content:
                results.append((name, content))
    finally:
        archive.close()
        shutil.rmtree(tempdir, ignore_errors=True)
    return results


def zip_to_markdown(path: Path, max_members: int = 40) -> str:
    """ZIP arşivini tek Markdown metnine indirger (başlıklar üye adıdır)."""
    blocks = [f"#### {name}\n\n{content}" for name, content in zip_members(path, max_members)]
    return clean_text("\n\n".join(blocks))


# --------------------------------------------------------------------- JSON
def mkk_item_to_record(payload: dict[str, Any]) -> tuple[str, str]:
    """WP REST öğesi → (başlık, metin)."""
    title = re.sub(r"<[^>]+>", "", (payload.get("title") or {}).get("rendered", ""))
    body_html = (payload.get("content") or {}).get("rendered", "")
    text = html_to_text(body_html)
    link = payload.get("link", "")
    date = payload.get("date", "")
    footer = f"\n\nKaynak: {link}\nYayın tarihi: {date}" if link else ""
    return " ".join(title.split()), (text + footer).strip()


def cbd_metadata_to_record(payload: dict[str, Any]) -> tuple[str, str]:
    """CBD GetDocument yükü → (başlık, yapılandırılmış metin)."""
    from .http import field_name

    title = " ".join(str(payload.get("nameRus") or payload.get("nameKyr") or "").split())
    fields = [
        ("Belge kodu", payload.get("documentCode")),
        ("Kabul tarihi", payload.get("dateAdopted")),
        ("Numara", payload.get("number")),
        ("Tür", field_name(payload.get("refTypeId")) or payload.get("vid")),
        ("Organ", field_name(payload.get("authoritiesId")) or payload.get("organ")),
        ("Durum", field_name(payload.get("status"))),
    ]
    lines = [f"{label}: {value}" for label, value in fields if value]
    for item in payload.get("klassificator") or []:
        if isinstance(item, dict):
            lines.append(f"Sınıflandırma: {item.get('code')} — {item.get('nameRus')}")
    for item in payload.get("kluchSlov") or []:
        if isinstance(item, dict):
            lines.append(f"Anahtar kelime: {item.get('nameRus')}")
    name_kg = payload.get("nameKyr")
    if name_kg:
        lines.append(f"Kırgızca ad: {name_kg}")
    return title or str(payload.get("documentCode", "")), clean_text("\n".join(lines))


def json_to_record(path: Path, domain: str) -> tuple[str, str]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if domain == "mkk.gov.kg" and isinstance(payload, dict):
        return mkk_item_to_record(payload)
    if domain == "cbd.minjust.gov.kg" and isinstance(payload, dict):
        return cbd_metadata_to_record(payload)
    if isinstance(payload, (dict, list)):
        return path.stem, clean_text(json.dumps(payload, ensure_ascii=False, indent=2))
    return path.stem, str(payload)


def extract_text(path: Path, domain: str) -> tuple[str, str]:
    """(başlık, metin) döndürür; desteklenmeyen formatlarda metin boş olur."""
    suffix = path.suffix.lower()
    if suffix in (".html", ".htm"):
        html = path.read_text(encoding="utf-8", errors="replace")
        return html_title(html), html_to_text(html)
    if suffix == ".pdf":
        return "", pdf_to_text(path)
    if suffix == ".docx":
        return "", docx_to_text(path)
    if suffix == ".doc":
        from .doc import doc_to_text

        return path.stem, doc_to_text(path)
    if suffix in (".xlsx", ".xlsm"):
        return path.stem, xlsx_to_markdown(path)
    if suffix == ".xls":
        return path.stem, xls_to_markdown(path)
    if suffix == ".zip":
        return path.stem, zip_to_markdown(path)
    if suffix == ".json":
        return json_to_record(path, domain)
    return path.stem, ""


__all__ = [
    "clean_text",
    "docx_to_text",
    "extract_text",
    "html_title",
    "html_to_text",
    "json_to_record",
    "pdf_to_text",
    "xls_to_markdown",
    "xlsx_to_markdown",
    "zip_members",
    "zip_to_markdown",
]
