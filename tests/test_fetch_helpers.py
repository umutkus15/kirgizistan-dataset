"""fetch_raw yardımcıları: dosya adı çakışması ve URL normalizasyonu."""

from __future__ import annotations

from pathlib import Path

from scripts.fetch_raw import _unique_destination, _source_delay


def test_unique_destination_keeps_first_owner(tmp_path: Path):
    destination = tmp_path / "klassifikatory.html"
    claimed: dict[str, str] = {}

    first = _unique_destination(
        destination, "https://www.stat.gov.kg/ru/klassifikatory/", claimed
    )
    assert first == destination

    claimed[str(first.resolve()).lower()] = "https://www.stat.gov.kg/ru/klassifikatory/"
    second = _unique_destination(
        destination, "https://www.stat.gov.kg/kg/klassifikatory/", claimed
    )
    assert second != destination
    assert second.suffix == ".html"
    assert second.stem.startswith("klassifikatory-")
    assert len(second.stem.split("-")[-1]) == 8


def test_unique_destination_same_url_is_idempotent(tmp_path: Path):
    destination = tmp_path / "page.html"
    url = "https://mkk.gov.kg/x/"
    claimed = {str(destination.resolve()).lower(): url}
    assert _unique_destination(destination, url, claimed) == destination


def test_source_delay_override():
    class _Client:
        class limiter:
            delay_seconds = 1.5

    config = {"http": {"per_source_delay": {"stat": 6.0}}}
    assert _source_delay(config, "stat", _Client) == 6.0
    assert _source_delay(config, "mkk", _Client) == 1.5
    assert _source_delay({}, "stat", _Client) == 1.5
