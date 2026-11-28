from __future__ import annotations

import json
import os

from fastapi.testclient import TestClient

from localplaytts.api.app import create_app
from localplaytts.tts.mock import MockTTS
from localplaytts.xai.transport import MockTransport


SAMPLE = (
    "АКТ I. Вишнёвый сад\n"
    "Сцена 1. Детская\n"
    "Лопахин: Поезд пришёл, слава богу.\n"
    "Дуняша: Почти два. Уже светло.\n"
    "Аня: Я так устала от дороги.\n"
    "Раневская: Детская моя, милый дом.\n"
)


def _app(data_dir, handler=None, **settings):
    transport = MockTransport(handler or (lambda u, h, b: {
        "choices": [{"message": {"content": json.dumps({"lines": []})}}],
        "usage": {"prompt_tokens": 40, "completion_tokens": 20, "total_tokens": 60},
    }))
    cfg = {
        "tts_backend": "mock",
        "xai_confirm_threshold_usd": 10,
        "xai_confirm_threshold_tokens": 10_000_000,
        "xai_expand_split_long_lines": False,
    }
    cfg.update(settings)
    app = create_app(data_dir=data_dir, settings_override=cfg, xai_transport=transport, tts_backend=MockTTS())
    return app, transport


def _imported(client: TestClient) -> tuple[str, list]:
    pid = client.post("/api/v1/projects", json={"name": "Сад"}).json()["id"]
    res = client.post("/api/v1/projects/%s/import" % pid, data={"text": SAMPLE, "fmt": "txt"})
    assert res.status_code == 200, res.text
    lines = res.json()["lines"]
    assert len(lines) >= 3
    return pid, lines


def test_expand_builds_prompt_and_diff(data_dir):
    seen = {}

    def handler(url, headers, json_body):
        seen["body"] = json_body
        user = json_body["messages"][-1]["content"]
        payload = json.loads(user)
        out = []
        for ln in payload["lines"]:
            out.append({
                "id": ln["id"],
                "marked_text": "[спокойно] " + ln["original_text"],
            })
        return {
            "choices": [{"message": {"content": json.dumps({"lines": out}, ensure_ascii=False)}}],
            "usage": {"prompt_tokens": 50, "completion_tokens": 30, "total_tokens": 80},
        }

    app, _ = _app(data_dir, handler=handler)
    with TestClient(app) as client:
        pid, lines = _imported(client)
        res = client.post(
            "/api/v1/projects/%s/xai/requests" % pid,
            json={"scope": "project", "mode": "expand", "confirm": True},
        )
        assert res.status_code == 200, res.text
        log = res.json()
        assert log["status"] == "sent"
        diff = log["result"]["diff"]
        assert len(diff) >= 3
        assert all(item["proposed"].startswith("[спокойно]") for item in diff)
        assert all(item["changed"] for item in diff)

    system = seen["body"]["messages"][0]["content"]
    assert "дорасширение" in system or "sparse" in system.lower() or "supplement" in system.lower()
    assert "Do not split" in system or "do not split" in system.lower()
    assert "propose splits" not in system.lower()
    user = seen["body"]["messages"][1]["content"]
    payload = json.loads(user)
    assert "lines" in payload
    assert payload["lines"][0]["id"] == lines[0]["id"]
    assert "marked_text" in payload["lines"][0]


def test_accept_partial_applies_only_selected_lines(data_dir):
    def handler(url, headers, json_body):
        user = json_body["messages"][-1]["content"]
        payload = json.loads(user)
        out = [{"id": ln["id"], "marked_text": "[тихо] " + ln["original_text"]} for ln in payload["lines"]]
        return {
            "choices": [{"message": {"content": json.dumps({"lines": out}, ensure_ascii=False)}}],
            "usage": {"prompt_tokens": 20, "completion_tokens": 10, "total_tokens": 30},
        }

    app, _ = _app(data_dir, handler=handler)
    with TestClient(app) as client:
        pid, lines = _imported(client)
        sent = client.post(
            "/api/v1/projects/%s/xai/requests" % pid,
            json={"scope": "project", "mode": "emotion", "confirm": True},
        )
        assert sent.status_code == 200, sent.text
        req_id = sent.json()["id"]
        chosen = [lines[0]["id"], lines[1]["id"]]
        skipped = lines[2]["id"]
        acc = client.post(
            "/api/v1/xai/requests/%s/accept" % req_id,
            json={"mode": "partial", "line_ids": chosen},
        )
        assert acc.status_code == 200, acc.text
        assert acc.json()["status"] == "partial"
        after = {ln["id"]: ln for ln in client.get("/api/v1/projects/%s/lines" % pid).json()}
        assert after[chosen[0]]["markup_source"] == "xai"
        assert after[chosen[1]]["markup_source"] == "xai"
        assert after[chosen[0]]["marked_text"].startswith("[тихо]")
        assert after[skipped]["markup_source"] != "xai"
        assert not after[skipped]["marked_text"].startswith("[тихо]")


def test_full_mode_applies_character_change(data_dir):
    def handler(url, headers, json_body):
        user = json_body["messages"][-1]["content"]
        payload = json.loads(user)
        first = payload["lines"][0]
        second = payload["lines"][1]
        out = []
        for i, ln in enumerate(payload["lines"]):
            item = {"id": ln["id"], "marked_text": "[ясно] " + ln["original_text"]}
            if i == 0:
                item["character_id"] = second["character_id"]
            out.append(item)
        return {
            "choices": [{"message": {"content": json.dumps({"lines": out})}}],
            "usage": {"prompt_tokens": 20, "completion_tokens": 10, "total_tokens": 30},
        }

    app, _ = _app(data_dir, handler=handler)
    with TestClient(app) as client:
        pid, lines = _imported(client)
        assert lines[0]["character_id"] != lines[1]["character_id"]
        sent = client.post(
            "/api/v1/projects/%s/xai/requests" % pid,
            json={"scope": "project", "mode": "full", "confirm": True},
        )
        assert sent.status_code == 200, sent.text
        diff = sent.json()["result"]["diff"]
        first_item = next(d for d in diff if d["line_id"] == lines[0]["id"])
        assert first_item["character_changed"] is True
        assert first_item["character_id"] == lines[1]["character_id"]
        acc = client.post(
            "/api/v1/xai/requests/%s/accept" % sent.json()["id"],
            json={"scope": "project", "mode": "all"},
        )
        assert acc.status_code == 200, acc.text
        updated = client.get("/api/v1/projects/%s/lines/%s" % (pid, lines[0]["id"])).json()
        assert updated["character_id"] == lines[1]["character_id"]
        assert updated["markup_source"] == "xai"


def test_invalid_json_from_model_sets_error_status(data_dir):
    def handler(url, headers, json_body):
        return {
            "choices": [{"message": {"content": "это не json <<<"}}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
        }

    app, _ = _app(data_dir, handler=handler)
    with TestClient(app) as client:
        pid, _ = _imported(client)
        sent = client.post(
            "/api/v1/projects/%s/xai/requests" % pid,
            json={"scope": "project", "mode": "expand", "confirm": True},
        )
        assert sent.status_code == 200, sent.text
        log = sent.json()
        assert log["status"] == "failed_parse"  # raw saved; xai-degen-fix: one automatic retry, then stop
        assert "JSON" in (log.get("error") or "") or "json" in (log.get("error") or "").lower()
        # service must not crash; lines stay untouched
        lines = client.get("/api/v1/projects/%s/lines" % pid).json()
        assert all(ln["markup_source"] != "xai" for ln in lines)


def test_env_transport_defaults_to_http_client(monkeypatch):
    monkeypatch.delenv("LOCALPLAYTTS_XAI_TRANSPORT", raising=False)
    from localplaytts.xai.mock import transport_from_env
    from localplaytts.xai.transport import HttpxTransport
    transport = transport_from_env()
    try:
        assert isinstance(transport, HttpxTransport)
    finally:
        client = getattr(transport, "client", None)
        close = getattr(client, "close", None)
        if callable(close):
            close()


def test_env_transport_off_records_error_status(data_dir, monkeypatch):
    monkeypatch.setenv("LOCALPLAYTTS_XAI_TRANSPORT", "off")
    app = create_app(
        data_dir=data_dir,
        settings_override={"tts_backend": "mock", "xai_confirm_threshold_usd": 10},
        tts_backend=MockTTS(),
    )
    with TestClient(app) as client:
        pid, _ = _imported(client)
        sent = client.post(
            "/api/v1/projects/%s/xai/requests" % pid,
            json={"mode": "format-only", "text": "Привет", "confirm": True},
        )
        assert sent.status_code == 200, sent.text
        log = sent.json()
        assert log["status"] == "error"
        assert log.get("error")
        assert "транспорт" in log["error"].lower() or "transport" in log["error"].lower()


def test_env_mock_transport_flag(data_dir, monkeypatch):
    monkeypatch.setenv("LOCALPLAYTTS_XAI_TRANSPORT", "mock")
    app = create_app(
        data_dir=data_dir,
        settings_override={
            "tts_backend": "mock",
            "xai_confirm_threshold_usd": 10,
            "xai_confirm_threshold_tokens": 10_000_000,
        },
        tts_backend=MockTTS(),
    )
    with TestClient(app) as client:
        pid, lines = _imported(client)
        sent = client.post(
            "/api/v1/projects/%s/xai/requests" % pid,
            json={"scope": "project", "mode": "expand", "confirm": True},
        )
        assert sent.status_code == 200, sent.text
        log = sent.json()
        assert log["status"] == "sent"
        assert log["result"]["diff"]
        assert any(item["changed"] for item in log["result"]["diff"])


def test_parse_preview_standalone_and_file(data_dir):
    app, _ = _app(data_dir)
    with TestClient(app) as client:
        res = client.post("/api/v1/parse-preview", data={"text": SAMPLE, "fmt": "txt"})
        assert res.status_code == 200, res.text
        body = res.json()
        names = {c["name"] for c in body["characters"]}
        assert names >= {"Лопахин", "Дуняша", "Аня", "Раневская"}
        assert body["committed"] is False
        files = {"file": ("play.txt", SAMPLE.encode("utf-8"), "text/plain")}
        res2 = client.post("/api/v1/parse-preview", files=files, data={"fmt": "txt"})
        assert res2.status_code == 200, res2.text
        assert {c["name"] for c in res2.json()["characters"]} >= names


def test_expand_split_flag_default_off_does_not_split(data_dir):
    long_line = "Слово " * 80  # well over 400 chars

    def handler(url, headers, json_body):
        system = json_body["messages"][0]["content"]
        assert "propose splits" not in system.lower()
        user = json.loads(json_body["messages"][-1]["content"])
        lid = user["lines"][0]["id"]
        return {
            "choices": [{"message": {"content": json.dumps({
                "lines": [{
                    "id": lid,
                    "marked_text": "[тихо] " + user["lines"][0]["original_text"],
                    "splits": [{"offset": 0, "text": "А"}, {"offset": 10, "text": "Б"}],
                }]
            })}}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 10, "total_tokens": 20},
        }

    app, _ = _app(data_dir, handler=handler)  # flag off by default
    with TestClient(app) as client:
        pid = client.post("/api/v1/projects", json={"name": "Длинная"}).json()["id"]
        client.post(
            "/api/v1/projects/%s/import" % pid,
            data={"text": "Сцена 1\nИван: %s\n" % long_line, "fmt": "txt"},
        )
        before = client.get("/api/v1/projects/%s/lines" % pid).json()
        sent = client.post(
            "/api/v1/projects/%s/xai/requests" % pid,
            json={"scope": "project", "mode": "expand", "confirm": True},
        )
        assert sent.status_code == 200, sent.text
        client.post("/api/v1/xai/requests/%s/accept" % sent.json()["id"], json={"scope": "project", "mode": "all"})
        after = client.get("/api/v1/projects/%s/lines" % pid).json()
        # Flag off: splits in the model output are ignored, line count stays the same.
        assert len(after) == len(before)
