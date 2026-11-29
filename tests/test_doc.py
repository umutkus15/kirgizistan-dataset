"""Eski .doc (Word97, OLE2) ayrıştırma testleri."""

from __future__ import annotations

import struct
from pathlib import Path

from scripts.lib.doc import _piece_table, _quality_ok, _tidy, doc_to_text


def _build_word_and_table(text: str, compressed: bool) -> tuple[bytes, bytes]:
    """Word97 FIB + CLX + metin içeren minimal akış çifti üretir."""
    word = bytearray(0x0200)
    table = bytearray()

    if compressed:
        payload = text.encode("cp1252")
        fc = 0x0200  # metin WordDocument içinde buradan başlasın
        fc_field = fc * 2 | 0x40000000  # bit 30 = sıkıştırılmış
        word += payload
    else:
        payload = text.encode("utf-16-le")
        fc = 0x0200
        fc_field = fc
        word += payload

    # CLX: Pcdt (0x02) + lcb + piece table
    cp_count = len(text)
    pieces = struct.pack("<i", 0) + struct.pack("<i", cp_count)
    pieces += struct.pack("<H", 0) + struct.pack("<I", fc_field) + struct.pack("<H", 0)
    clx = b"\x02" + struct.pack("<i", len(pieces)) + pieces

    # FIB alanları: flags (fWhichTblStm=0 → 0Table), fcClx, lcbClx
    struct.pack_into("<H", word, 0x000A, 0)
    fc_clx = 0
    table += clx
    struct.pack_into("<i", word, 0x01A2, fc_clx)
    struct.pack_into("<i", word, 0x01A6, len(clx))

    return bytes(word), bytes(table)


def test_piece_table_utf16():
    text = "Кыргыз Республикасынын администрациялык-аймактык түзүлүшү тууралуу"
    word, table = _build_word_and_table(text, compressed=False)
    assert _piece_table(word, table) == text


def test_piece_table_compressed_cp1252():
    text = "Local self-government act"
    word, table = _build_word_and_table(text, compressed=True)
    assert _piece_table(word, table) == text


def test_piece_table_rejects_bad_fib():
    assert _piece_table(b"\x00" * 10, b"") == ""


def test_tidy_strips_word_control_chars():
    assert _tidy("a\rb\x07c\x0bd\x0ce") == "a\nb\nc\nd\ne"
    assert "\x00" not in _tidy("x\x00y")


def test_quality_gate_rejects_garbage():
    assert not _quality_ok("§䈀§䐀§䘀§䠀§䨀" * 20)
    assert not _quality_ok("short")
    good = "Кыргыз Республикасынын жергиликтүү өз алдынча башкаруу органдары " * 5
    assert _quality_ok(good)


def test_doc_to_text_returns_empty_for_non_ole(tmp_path: Path):
    path = tmp_path / "fake.doc"
    path.write_bytes(b"not an ole file")
    assert doc_to_text(path) == ""


def test_doc_to_text_on_real_sample_if_present():
    """Depoda gerçek bir .doc varsa parça tablosu çözümü metin üretmeli."""
    samples = list(Path("data/raw/docx").rglob("*.doc"))
    if not samples:
        import pytest

        pytest.skip("gerçek .doc örneği yok")
    extracted = [doc_to_text(p) for p in samples[:5]]
    assert any(text for text in extracted)
