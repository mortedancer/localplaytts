"""DELETE /runpod/results must not wipe every raw file when older_than_days=0."""
from __future__ import annotations

from tests.conftest import api_code, api_detail


def _touch_raw(client, name: str) -> None:
    raw_dir = client.app.state.settings.layout.runpod_results_dir
    raw_dir.mkdir(parents=True, exist_ok=True)
    (raw_dir / name).write_text("{}", encoding="utf-8")


def test_delete_results_older_than_zero_needs_confirm(client):
    _touch_raw(client, "keep-me.json")
    r = client.delete("/api/v1/runpod/results?older_than_days=0")
    assert r.status_code == 400, r.text
    assert api_code(r) == "error.results_purge_needs_confirm"
    assert "confirm=all" in api_detail(r) or "at least 1" in api_detail(r)
    raw_dir = client.app.state.settings.layout.runpod_results_dir
    assert (raw_dir / "keep-me.json").is_file()


def test_delete_results_older_than_zero_with_confirm_all(client):
    _touch_raw(client, "wipe-me.json")
    r = client.delete("/api/v1/runpod/results?older_than_days=0&confirm=all")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["removed"] >= 1
    raw_dir = client.app.state.settings.layout.runpod_results_dir
    assert not (raw_dir / "wipe-me.json").exists()


def test_delete_results_older_than_one_day_ok_without_confirm(client):
    _touch_raw(client, "fresh.json")
    r = client.delete("/api/v1/runpod/results?older_than_days=1")
    assert r.status_code == 200, r.text
    # a just-written file is newer than 1 day, so it stays
    raw_dir = client.app.state.settings.layout.runpod_results_dir
    assert (raw_dir / "fresh.json").is_file()
    assert r.json()["removed"] == 0
