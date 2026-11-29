#!/usr/bin/env python
"""Aşama 1: ham veri çekme.

Kullanım:
    python scripts/fetch_raw.py                      # tüm kaynaklar
    python scripts/fetch_raw.py --source cbd --limit 20
    python scripts/fetch_raw.py --source stat --limit 5 --no-skip-existing

Çıktı: data/raw/{html,json,pdf,docx,xlsx}/... + data/raw/_manifest.jsonl
"""

from __future__ import annotations

import argparse
import hashlib
import sys
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.lib.adapters import ADAPTERS, FetchTarget  # noqa: E402
from scripts.lib.config import load_config, project_path, setup_console  # noqa: E402
from scripts.lib.http import build_client  # noqa: E402
from scripts.lib.manifest import Manifest, guess_extension  # noqa: E402


def download(client, target: FetchTarget) -> tuple[bytes, str]:
    """Hedefi indirir; (içerik, uzantı) döndürür. Keşifte yüklenmişse tekrar istemez."""
    if target.content is not None:
        return target.content, Path(target.filename).suffix

    # stat.gov.kg bazı bağlantıları http:// olarak veriyor; https'e yükselt
    url = target.url
    if url.startswith("http://") and "stat.gov.kg" in url:
        url = "https://" + url[len("http://") :]

    kwargs = {"headers": target.headers or {}}
    if target.payload is not None:
        kwargs["json"] = target.payload
    if target.method.upper() == "POST":
        response = client.post(url, **kwargs)
    else:
        response = client.get(url, **kwargs)

    content = response.content
    content_type = response.headers.get("Content-Type", "")
    ext = Path(target.filename).suffix
    if ext in ("", ".bin"):
        ext = guess_extension(target.url, content_type)
        disposition = response.headers.get("Content-Disposition", "")
        if "filename=" in disposition:
            hinted = disposition.split("filename=", 1)[1].strip().strip('";')
            hinted_ext = Path(hinted).suffix.lower()
            if hinted_ext:
                ext = hinted_ext
    return content, ext


def _unique_destination(destination: Path, url: str, claimed: dict[str, str]) -> Path:
    """Aynı ada farklı URL yazılacaksa dosya adına kısa URL karması ekler."""
    key = str(destination.resolve()).lower()
    owner = claimed.get(key)
    if owner is None or owner == url:
        return destination
    digest = hashlib.sha1(url.encode("utf-8")).hexdigest()[:8]
    return destination.with_name(f"{destination.stem}-{digest}{destination.suffix}")


def _source_delay(config: dict, name: str, client) -> float:
    overrides = config.get("http", {}).get("per_source_delay") or {}
    return float(overrides.get(name, client.limiter.delay_seconds))


def run(sources: list[str], limit: int | None, skip_existing: bool, verbose: bool) -> int:
    config = load_config()
    manifest = Manifest()
    known_urls = {entry.url for entry in manifest.entries()}
    claimed_paths = {
        str(entry.absolute_path.resolve()).lower(): entry.url for entry in manifest.entries()
    }
    client = build_client(config)
    max_consecutive = int(
        config.get("http", {}).get("max_consecutive_failures", 8)
    )

    stats = {"saved": 0, "skipped": 0, "failed": 0, "bytes": 0, "seen": 0}
    per_source: dict[str, dict[str, int]] = {}
    failed_urls: list[str] = []
    tripped: list[str] = []

    try:
        for name in sources:
            adapter_cls = ADAPTERS.get(name)
            if adapter_cls is None:
                print(f"[!] Bilinmeyen kaynak: {name}", file=sys.stderr)
                continue
            adapter = adapter_cls()
            print(f"==> {name} keşfediliyor...", flush=True)
            client.limiter.delay_seconds = _source_delay(config, name, client)
            if client.limiter.delay_seconds != 1.5:
                print(f"    (kaynak gecikmesi: {client.limiter.delay_seconds}s)", flush=True)
            before = dict(stats)
            before_requests = client.stats["requests"]
            before_retries = client.stats["retries"]
            consecutive = 0
            halted = False
            try:
                for target in adapter.iter_targets(
                    client, config, limit=limit, known_urls=known_urls if skip_existing else None
                ):
                    if skip_existing and target.url in known_urls:
                        stats["skipped"] += 1
                        continue
                    try:
                        content, ext = download(client, target)
                        filename = target.filename
                        if ext and Path(filename).suffix.lower() != ext.lower():
                            filename = Path(filename).with_suffix(ext).name
                        destination = project_path("data/raw") / target.subdir / filename
                        destination = _unique_destination(
                            destination, target.url, claimed_paths
                        )
                        manifest.save(
                            url=target.url,
                            content=content,
                            destination=destination,
                            doc_type=target.doc_type,
                            language=target.language,
                            title=target.title,
                            extra=target.extra,
                        )
                        known_urls.add(target.url)
                        claimed_paths[str(destination.resolve()).lower()] = target.url
                        stats["saved"] += 1
                        stats["bytes"] += len(content)
                        consecutive = 0
                        if verbose:
                            print(f"  [+] {target.doc_type:20s} {filename}")
                    except Exception as exc:  # tek hedef hatası tüm koşuyu durdurmasın
                        stats["failed"] += 1
                        consecutive += 1
                        failed_urls.append(target.url)
                        print(f"  [-] {target.url} -> {exc}", file=sys.stderr)
                        if verbose:
                            traceback.print_exc()
                        if consecutive >= max_consecutive:
                            halted = True
                            tripped.append(name)
                            print(
                                f"    [devre kesici] {name}: art arda {consecutive} hata, "
                                "kaynak durduruldu. Kalan URL'ler sonraki koşuya bırakıldı.",
                                file=sys.stderr,
                                flush=True,
                            )
                    stats["seen"] += 1
                    if stats["seen"] % 25 == 0:
                        print(
                            f"    ... {stats['seen']} hedef | {stats['saved']} kaydedildi"
                            f" | {stats['failed']} hata | {client.stats['requests']} istek"
                            f" | {client.stats['retries']} retry",
                            flush=True,
                        )
                    if halted:
                        break
            except Exception as exc:
                stats["failed"] += 1
                print(f"[!] {name} keşif hatası: {exc}", file=sys.stderr)
                if verbose:
                    traceback.print_exc()
            per_source[name] = {
                "saved": stats["saved"] - before["saved"],
                "skipped": stats["skipped"] - before["skipped"],
                "failed": stats["failed"] - before["failed"],
                "requests": client.stats["requests"] - before_requests,
                "retries": client.stats["retries"] - before_retries,
            }
            print(
                f"    [{name}] {per_source[name]['saved']} kaydedildi, "
                f"{per_source[name]['failed']} hata, "
                f"{per_source[name]['requests']} istek, "
                f"{per_source[name]['retries']} retry",
                flush=True,
            )
    finally:
        client.close()

    if failed_urls:
        failed_path = project_path("data/raw/_failed_urls.txt")
        existing: set[str] = set()
        if failed_path.exists():
            existing = {
                line.strip()
                for line in failed_path.read_text(encoding="utf-8").splitlines()
                if line.strip()
            }
        merged = sorted(existing | set(failed_urls))
        failed_path.write_text("\n".join(merged) + "\n", encoding="utf-8")

    print(
        f"\nÖzet: {stats['saved']} kaydedildi, {stats['skipped']} atlandı, "
        f"{stats['failed']} hata, {stats['bytes'] / 1024:.1f} KB"
    )
    if tripped:
        print(f"Devre kesici devreye girdi: {', '.join(tripped)}")
    if failed_urls:
        print(f"Başarısız URL sayısı: {len(failed_urls)} (data/raw/_failed_urls.txt)")
    cs = client.stats
    print(
        f"HTTP: {cs['requests']} istek, {cs['retries']} retry, "
        f"{cs['http_errors']} HTTP hatası, {cs['transport_errors']} bağlantı hatası, "
        f"{cs['not_found']} 404"
    )
    return 0 if stats["failed"] == 0 else 1


def main(argv: list[str] | None = None) -> int:
    setup_console()
    parser = argparse.ArgumentParser(description="Kırgızistan veri seti — ham veri çekme")
    parser.add_argument(
        "--source",
        default="all",
        choices=["all", *ADAPTERS.keys()],
        help="Hedef kaynak (varsayılan: all)",
    )
    parser.add_argument("--limit", type=int, default=None, help="Kaynak başına azami hedef sayısı")
    parser.add_argument(
        "--skip-existing",
        action="store_true",
        default=True,
        help="Manifest'te olan URL'leri atla (varsayılan: açık)",
    )
    parser.add_argument(
        "--no-skip-existing",
        dest="skip_existing",
        action="store_false",
        help="Daha önce indirilmiş olsa da yeniden indir",
    )
    parser.add_argument("-v", "--verbose", action="store_true")
    args = parser.parse_args(argv)

    sources = list(ADAPTERS.keys()) if args.source == "all" else [args.source]
    return run(sources, args.limit, args.skip_existing, args.verbose)


if __name__ == "__main__":
    raise SystemExit(main())
