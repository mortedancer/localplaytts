"""pc-run-fixes #4: the price dialog must match the real bill within ±25%.

Live PC run 27.11 (grok-4.3-latest, fragment of «Вишнёвый сад», the same text as
tests/fixtures/source_vishnevy_sad_fragment.txt):
  format-only: 2963 prompt / 2730 completion / 1385 reasoning tokens, $0.013857 (dialog said $0.003)
  full:        2972 prompt / 2588 completion / 1010 reasoning tokens, $0.012576
"""
from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from localplaytts.api.app import create_app
from localplaytts.tts.mock import MockTTS
from localplaytts.xai.pricing import estimate_cost_usd
from localplaytts.xai.transport import MockTransport

SOURCE = (Path(__file__).parent / "fixtures" / "source_vishnevy_sad_fragment.txt").read_text(encoding="utf-8")
LIVE = {
    "format-only": {"prompt": 2963, "completion": 2730, "reasoning": 1385, "cost": 0.013857},
    "full": {"prompt": 2972, "completion": 2588, "reasoning": 1010, "cost": 0.012576},
}


def test_live_costs_are_consistent_with_token_counts():
    for live in LIVE.values():
        calc = estimate_cost_usd(live["prompt"], live["completion"], reasoning_tokens=live["reasoning"])
        # The bill is a bit lower: ~128 prompt tokens were served from the xAI cache.
        assert 0 <= calc - live["cost"] < 2e-4


@pytest.fixture
def client(data_dir):
    app = create_app(
        data_dir=data_dir,
        settings_override={"tts_backend": "mock"},
        xai_transport=MockTransport(lambda *a, **k: {"choices": [{"message": {"content": "{}"}}], "usage": {}}),
        tts_backend=MockTTS(),
    )
    with TestClient(app) as c:
        yield c


@pytest.mark.parametrize("mode", ["format-only", "full"])
def test_project_estimate_within_25_percent(client, mode):
    pid = client.post("/api/v1/projects", json={"name": "Калибровка"}).json()["id"]
    client.post("/api/v1/projects/%s/import" % pid, data={"text": SOURCE, "fmt": "txt"})
    est = client.post("/api/v1/projects/%s/xai/estimate" % pid, json={"scope": "project", "mode": mode}).json()
    live = LIVE[mode]
    assert est["estimate_method"] == "payload"
    assert abs(est["est_cost_usd"] - live["cost"]) / live["cost"] <= 0.25, est
    # #5 made the «full» system prompt ~300 tokens longer than in the live run, and
    # pc-run-fixes-2 #5 (required pauses/ё/every word) ~150 more: the estimate counts the
    # real, longer prompt, the live point predates it.
    # pc-run-fixes-9 §2.6: unmarked lines no longer carry a duplicate marked_text, so the prompt
    # is ~25 % smaller than in the live run (which sent the text twice); the answer (and so the
    # completion estimate and the price) is unchanged.
    # xai_markup_scope inverted the «full» contract (cues stay in marked_text) and added a few
    # dozen system-prompt tokens; the ratio sits just over the old 0.95 cap (~0.952).
    ratio = est["est_tokens_in"] / live["prompt"]
    assert 0.65 <= ratio <= (0.97 if mode == "full" else 0.85), est
    assert abs(est["est_tokens_out"] - live["completion"]) / live["completion"] <= 0.25, est


def test_wizard_preview_estimate_within_25_percent(client):
    """The import wizard prices the request before the project exists."""
    est = client.post("/api/v1/xai/estimate-preview", json={"mode": "format-only", "text": SOURCE}).json()
    live = LIVE["format-only"]
    assert abs(est["est_cost_usd"] - live["cost"]) / live["cost"] <= 0.25, est
    # The old dialog figure ($0.003) is far outside the band.
    assert est["est_cost_usd"] > 0.01


def test_preview_estimate_matches_project_estimate(client):
    pid = client.post("/api/v1/projects", json={"name": "Сверка"}).json()["id"]
    client.post("/api/v1/projects/%s/import" % pid, data={"text": SOURCE, "fmt": "txt"})
    proj = client.post("/api/v1/projects/%s/xai/estimate" % pid, json={"scope": "project", "mode": "format-only"}).json()
    prev = client.post("/api/v1/xai/estimate-preview", json={"mode": "format-only", "text": SOURCE}).json()
    assert abs(proj["est_tokens_in"] - prev["est_tokens_in"]) <= 5
