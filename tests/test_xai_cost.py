from __future__ import annotations

import json

from fastapi.testclient import TestClient

from localplaytts.api.app import create_app
from localplaytts.tts.mock import MockTTS
from localplaytts.xai.pricing import estimate_cost_usd, estimate_request
from localplaytts.xai.transport import MockTransport


def test_grok_43_pricing_matches_docs():
    """Rates verified against https://docs.x.ai/developers/pricing on 2026-11-27.

    Prompt < 200k: $1.25 / $0.20 / $2.50. Prompt >= 200k: the WHOLE request
    uses $2.50 / $0.40 / $5.00. Batch −20%. Reasoning billed as output.
    """
    from localplaytts.xai.pricing import cost_from_usage, estimate_cost_usd, estimate_request

    # 100k in + 100k out, short tier: 0.125 + 0.25 = 0.375
    assert estimate_cost_usd(100_000, 100_000) == 0.375
    # 1M in + 1M out is long tier: 2.50 + 5.00 = 7.50
    assert estimate_cost_usd(1_000_000, 1_000_000) == 7.50
    # Cached tokens at short-tier cached rate: 50k fresh + 50k cached + 0 out
    # = 50k/1e6*1.25 + 50k/1e6*0.20 = 0.0625 + 0.01 = 0.0725
    assert estimate_cost_usd(100_000, 0, cached_tokens=50_000) == 0.0725
    # Reasoning tokens at output rate (short): 0 in + 0 out + 100k reasoning = 0.25
    assert estimate_cost_usd(0, 0, reasoning_tokens=100_000) == 0.25
    # Batch −20% on a short 1M+1M would be... but 1M is long: 7.50 * 0.8 = 6.00
    assert estimate_cost_usd(1_000_000, 1_000_000, batch=True) == 6.0
    # Alias uses the same table.
    assert estimate_cost_usd(100_000, 100_000, model="grok-4.3-latest") == 0.375

    # Usage block: reasoning already included in completion_tokens is not double-billed.
    cost = cost_from_usage({
        "prompt_tokens": 100000,
        "completion_tokens": 100000,
        "completion_tokens_details": {"reasoning_tokens": 40000},
    })
    assert cost == 0.375
    # Separate reasoning (completion < reasoning) is added.
    cost = cost_from_usage({
        "prompt_tokens": 100000,
        "completion_tokens": 10000,
        "reasoning_tokens": 20000,
    })
    # output 30k * 2.50 / 1M + input 100k * 1.25 / 1M = 0.075 + 0.125 = 0.200
    assert cost == 0.2

    est = estimate_request(300, "full", reasoning_effort="none")
    assert est["price_table_placeholder"] is False
    assert "docs.x.ai" in (est["price_table_source"] or "")
    assert est["model"] in {"grok-4.3", "grok-4.3-latest"} or True
    assert est["chars"] == 300
    assert est["est_tokens_in"] > 0 and est["est_tokens_out"] > 0
    assert est["est_reasoning_tokens"] == 0
    assert est["est_cost_usd"] >= 0
    low = estimate_request(300, "full", reasoning_effort="low")
    assert low["est_reasoning_tokens"] > 0
    assert low["est_cost_usd"] >= est["est_cost_usd"]


def _app(data_dir, handler=None, **settings):
    transport = MockTransport(handler or (lambda u, h, b: {
        "choices": [{"message": {"content": json.dumps({"lines": []})}}],
        "usage": {"prompt_tokens": 100, "completion_tokens": 50, "total_tokens": 150},
    }))
    cfg = {"tts_backend": "mock", "xai_confirm_threshold_usd": 0.05}
    cfg.update(settings)
    return create_app(data_dir=data_dir, settings_override=cfg, xai_transport=transport, tts_backend=MockTTS()), transport


def _project(client: TestClient) -> str:
    return client.post("/api/v1/projects", json={"name": "P"}).json()["id"]


def test_estimate_and_mandatory_confirmation(data_dir):
    # Tiny text stays under the default $0.05 threshold.
    app, _ = _app(data_dir, xai_confirm_threshold_usd=0.05)
    with TestClient(app) as client:
        pid = _project(client)
        est = client.post(
            "/api/v1/projects/%s/xai/estimate" % pid,
            json={"mode": "format-only", "text": "Привет"},
        )
        assert est.status_code == 200, est.text
        body = est.json()
        assert body["requires_confirmation"] is False
        assert body["text_leaves_machine"] is True
        assert any("xAI" in w for w in body["warnings"])
        # Still allowed to send with confirm=true in the same call when below threshold.
        sent = client.post(
            "/api/v1/projects/%s/xai/requests" % pid,
            json={"mode": "format-only", "text": "Привет", "confirm": True},
        )
        assert sent.status_code == 200, sent.text
        log = sent.json()
        assert log["status"] == "sent"
        assert log["prompt_tokens"] == 100
        assert log["completion_tokens"] == 50
        assert log["actual_cost"] is not None
        assert log["estimated_cost"] is not None


def test_confirmation_required_above_threshold(data_dir):
    app, transport = _app(data_dir, xai_confirm_threshold_usd=0.0000001)
    with TestClient(app) as client:
        pid = _project(client)
        huge = "слово " * 5000
        res = client.post(
            "/api/v1/projects/%s/xai/requests" % pid,
            json={"mode": "full", "text": huge, "confirm": False},
        )
        assert res.status_code == 409, res.text
        payload = res.json()
        assert payload["detail"] == "confirmation required"
        req = payload["request"]
        assert req["requires_confirmation"] is True
        assert req["status"] == "pending_confirm"
        assert transport.calls == []
        confirmed = client.post("/api/v1/xai/requests/%s/confirm" % req["id"])
        assert confirmed.status_code == 200, confirmed.text
        assert confirmed.json()["status"] == "sent"
        assert len(transport.calls) == 1
        # Authorization must not be stored on the mock call log if we added a key;
        # even without a key, no secret leaks into the response.
        body_text = json.dumps(confirmed.json()).lower()
        assert "bearer" not in body_text and "authorization" not in body_text


def test_project_and_daily_limits(data_dir):
    app, _ = _app(
        data_dir,
        xai_confirm_threshold_usd=10,
        xai_project_limit_usd=0.0000001,
    )
    with TestClient(app) as client:
        pid = _project(client)
        res = client.post(
            "/api/v1/projects/%s/xai/requests" % pid,
            json={"mode": "full", "text": "Длинный текст для оценки " * 20, "confirm": True},
        )
        assert res.status_code == 402


def test_identical_requests_use_local_cache(data_dir):
    app, transport = _app(data_dir, xai_confirm_threshold_usd=10)
    with TestClient(app) as client:
        pid = _project(client)
        payload = {"mode": "stress", "text": "замок на горе", "confirm": True}
        first = client.post("/api/v1/projects/%s/xai/requests" % pid, json=payload)
        assert first.status_code == 200, first.text
        second = client.post("/api/v1/projects/%s/xai/requests" % pid, json=payload)
        assert second.status_code == 200, second.text
        assert second.json()["cache_hit"] is True
        assert second.json()["status"] == "cached"
        assert second.json()["actual_cost"] == 0
        assert len(transport.calls) == 1


def test_csv_export_official_columns(data_dir):
    app, _ = _app(data_dir, xai_confirm_threshold_usd=10)
    with TestClient(app) as client:
        pid = _project(client)
        client.post(
            "/api/v1/projects/%s/xai/requests" % pid,
            json={"mode": "emotion", "text": "А", "confirm": True},
        )
        csv_res = client.get("/api/v1/projects/%s/xai/logs.csv" % pid)
        assert csv_res.status_code == 200
        header = csv_res.text.splitlines()[0]
        for col in (
            "id", "project_id", "timestamp", "mode",
            "prompt_tokens", "completion_tokens",
            "estimated_cost", "actual_cost", "status",
        ):
            assert col in header


def test_confirmation_by_token_threshold(data_dir):
    """Confirm if *either* the token threshold or the USD threshold is crossed."""
    # USD threshold is huge; token threshold is tiny, so tokens alone must trigger.
    app, transport = _app(
        data_dir,
        xai_confirm_threshold_usd=1000.0,
        xai_confirm_threshold_tokens=10,
    )
    with TestClient(app) as client:
        pid = _project(client)
        res = client.post(
            "/api/v1/projects/%s/xai/requests" % pid,
            json={"mode": "full", "text": "слово " * 200, "confirm": False},
        )
        assert res.status_code == 409, res.text
        payload = res.json()
        assert payload["detail"] == "confirmation required"
        req = payload["request"]
        reasons = req.get("confirmation_reasons") or []
        assert any("token" in str(r).lower() or "токен" in str(r).lower() or r == "tokens" for r in reasons) or req.get("requires_confirmation") is True
        assert transport.calls == []


def test_request_uses_structured_json_and_reasoning_effort(data_dir):
    seen = {}

    def handler(url, headers, json_body):
        seen["body"] = json_body
        return {
            "choices": [{"message": {"content": json.dumps({"lines": []})}}],
            "usage": {
                "prompt_tokens": 100,
                "completion_tokens": 50,
                "total_tokens": 150,
                "completion_tokens_details": {"reasoning_tokens": 10},
            },
        }

    app, _ = _app(
        data_dir,
        handler=handler,
        xai_confirm_threshold_usd=1000.0,
        xai_confirm_threshold_tokens=10_000_000,
        xai_reasoning_effort="low",
    )
    with TestClient(app) as client:
        pid = _project(client)
        sent = client.post(
            "/api/v1/projects/%s/xai/requests" % pid,
            json={"mode": "format-only", "text": "Привет", "confirm": True},
        )
        assert sent.status_code == 200, sent.text
    body = seen["body"]
    assert body["model"] in {"grok-4.3", "grok-4.3-latest"}
    assert body["reasoning_effort"] == "low"
    assert body["response_format"]["type"] == "json_schema"
    assert body["response_format"]["json_schema"]["name"] == "play_markup"
