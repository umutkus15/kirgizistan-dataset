"""Eski .doc (Word 97-2003, OLE2) dosyalarından metin çıkarma.

Word97 metni `WordDocument` akışında ham olarak durmaz; `1Table`/`0Table`
akışındaki **parça tablosu** (piece table) hangi bayt aralığının hangi
kodlamayla yazıldığını söyler. Bu modül FIB'i okuyup piece table'ı çözer:

* `fcClx` / `lcbClx` → FIB 0x01A2 / 0x01A6
* parça başına `fc`: bit 30 set ise metin 8-bit (cp1252), değilse UTF-16LE
* 8-bit parçalarda gerçek ofset `fc // 2`

Ayrıca LibreOffice (`soffice`) kuruluysa daha yüksek doğrulukla
`--convert-to txt` kullanılır.
"""

from __future__ import annotations

import re
import struct
from pathlib import Path

_WORD_STREAM = "WordDocument"
_TABLE_STREAMS = ("1Table", "0Table")
_MIN_TEXT = 40


def _read_stream(ole, name: str) -> bytes:
    try:
        return ole.openstream(name).read()
    except Exception:
        return b""


def _piece_table(word: bytes, table: bytes) -> str:
    """FIB + CLX üzerinden Word97 metnini çözer."""
    if len(word) < 0x01AA:
        return ""

    flags = struct.unpack_from("<H", word, 0x000A)[0]
    which_table = (flags >> 9) & 0x01  # fWhichTblStm
    if which_table and not table:
        return ""

    fc_clx, lcb_clx = struct.unpack_from("<ii", word, 0x01A2)
    if lcb_clx <= 0 or fc_clx < 0 or fc_clx + lcb_clx > len(table):
        return ""

    clx = table[fc_clx : fc_clx + lcb_clx]

    # CLX: ardışık Prc (0x01) kayıtlarını atla, sonra Pcdt (0x02)
    pos = 0
    while pos < len(clx) and clx[pos] == 0x01:
        if pos + 3 > len(clx):
            return ""
        cb = struct.unpack_from("<h", clx, pos + 1)[0]
        pos += 3 + max(cb, 0)
    if pos >= len(clx) or clx[pos] != 0x02:
        return ""

    pos += 1
    if pos + 4 > len(clx):
        return ""
    lcb = struct.unpack_from("<i", clx, pos)[0]
    pos += 4
    pieces_blob = clx[pos : pos + lcb]
    if len(pieces_blob) < 4:
        return ""

    piece_count = (len(pieces_blob) - 4) // 12
    if piece_count <= 0:
        return ""

    cps = struct.unpack_from(f"<{piece_count + 1}i", pieces_blob, 0)

    parts: list[str] = []
    for index in range(piece_count):
        offset = 4 * (piece_count + 1) + index * 8
        if offset + 8 > len(pieces_blob):
            break
        fc_raw = struct.unpack_from("<I", pieces_blob, offset + 2)[0]
        compressed = bool(fc_raw & 0x40000000)
        fc = fc_raw & 0x3FFFFFFF
        cp_start, cp_end = cps[index], cps[index + 1]
        char_count = cp_end - cp_start
        if char_count <= 0:
            continue

        if compressed:
            fc //= 2
            chunk = word[fc : fc + char_count]
            parts.append(chunk.decode("cp1252", errors="replace"))
        else:
            chunk = word[fc : fc + char_count * 2]
            parts.append(chunk.decode("utf-16-le", errors="replace"))

    return _tidy("".join(parts))


def _tidy(text: str) -> str:
    # Word denetim karakterleri: paragraf/hücre/sayfa sonları
    text = (
        text.replace("\r", "\n")
        .replace("\x07", "\n")  # hücre sonu
        .replace("\x0b", "\n")  # satır sonu
        .replace("\x0c", "\n")  # sayfa sonu
        .replace("\x1e", "-")   # koşulsuz tire
        .replace("\x1f", "")    # koşullu tire
    )
    text = re.sub(r"[\x00-\x08\x0e-\x1d]", "", text)
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in text.split("\n")]
    return "\n".join(line for line in lines if line)


def _from_olefile(path: Path) -> str:
    try:
        import olefile
    except ImportError:
        return ""
    try:
        if not olefile.isOleFile(str(path)):
            return ""
        with olefile.OleFileIO(str(path)) as ole:
            names = {"/".join(parts) for parts in ole.listdir()}
            if _WORD_STREAM not in names:
                return ""
            word = _read_stream(ole, _WORD_STREAM)
            table = b""
            for candidate in _TABLE_STREAMS:
                if candidate in names:
                    table = _read_stream(ole, candidate)
                    break
    except Exception:
        return ""

    text = _piece_table(word, table)
    if text:
        return text

    # Çok eski (Word 6/95) dosyalar için kaba yedek
    try:
        fallback = word.decode("cp1251", errors="ignore")
    except Exception:
        return ""
    return _tidy(fallback)


def _from_libreoffice(path: Path) -> str:
    """LibreOffice kuruluysa `--convert-to txt` ile en doğru sonucu verir."""
    import shutil
    import subprocess
    import tempfile

    binary = shutil.which("soffice") or shutil.which("libreoffice")
    if not binary:
        return ""
    outdir = Path(tempfile.mkdtemp(prefix="kirgiz_doc_"))
    try:
        subprocess.run(
            [
                binary,
                "--headless",
                "--convert-to",
                "txt:Text",
                "--outdir",
                str(outdir),
                str(path),
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=120,
            check=False,
        )
        produced = outdir / (path.stem + ".txt")
        if produced.exists():
            return _tidy(produced.read_text(encoding="utf-8", errors="replace"))
        return ""
    except (OSError, subprocess.SubprocessError):
        return ""
    finally:
        shutil.rmtree(outdir, ignore_errors=True)


def _quality_ok(text: str) -> bool:
    """Çöp çıktıyı elemek için: harf oranı ve sözcük sayısı yeterli mi?"""
    if len(text) < _MIN_TEXT:
        return False
    letters = sum(1 for ch in text if ch.isalpha())
    if letters / len(text) < 0.45:
        return False
    words = [w for w in re.split(r"\s+", text) if 2 <= len(w) <= 40 and w.isalpha()]
    return len(words) >= 15


def doc_to_text(path: Path) -> str:
    """(deneme sırası) LibreOffice → piece table → kaba yedek."""
    for extractor in (_from_libreoffice, _from_olefile):
        text = extractor(path)
        if text and _quality_ok(text):
            return text
    return ""
