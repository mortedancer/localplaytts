"""Acceptance tests from the 27.11.2026 live xAI run (ui-markup).

Uses only the recorded fixture via mock/replay. Never opens a live xAI client.
The raw key is never asserted against response bodies (it must not appear).
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from fastapi.testclient import TestClient

from localplaytts.api.app import create_app
from localplaytts.parse.script import parse_text
from localplaytts.secret_store import SecretStore, xai_key_status_payload
from localplaytts.tts.mock import MockTTS
from localplaytts.xai.mock import transport_from_env
from localplaytts.xai.pricing import cost_from_usage, estimate_cost_usd, estimate_request, usage_token_parts
from localplaytts.xai.sanitize import sanitize_marked_line
from localplaytts.xai.service import limit_day
from localplaytts.xai.transport import HttpxTransport, MockTransport
from localplaytts.paths import DataLayout


FIXTURES = Path(__file__).parent / "fixtures"
SOURCE = (FIXTURES / "source_vishnevy_sad_fragment.txt").read_text(encoding="utf-8")
FIXTURE_PATH = FIXTURES / "xai_full_vishnevy_sad_fixture.json"
INVENTED_TAGS = ("[emotion:", "[pause:", "[rate:", "[stage_direction:")
CUE_NAMES = ("Дуняша", "Лопахин", "Епиходов")


def _fixture() -> dict:
    return json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))


def _app(data_dir, transport, **settings):
    cfg = {
        "tts_backend": "mock",
        "xai_confirm_threshold_usd": 10,
        "xai_confirm_threshold_tokens": 10_000_000,
        "xai_timezone": "Europe/Moscow",
    }
    cfg.update(settings)
    app = create_app(
        data_dir=data_dir,
        settings_override=cfg,
        xai_transport=transport,
        tts_backend=MockTTS(),
    )
    return app


def _import_source(client: TestClient) -> tuple[str, list]:
    pid = client.post("/api/v1/projects", json={"name": "xAI live 27.11"}).json()["id"]
    res = client.post("/api/v1/projects/%s/import" % pid, data={"text": SOURCE, "fmt": "txt"})
    assert res.status_code == 200, res.text
    payload = res.json()
    return pid, payload["lines"]


def _spoken_clean(text: str) -> None:
    spoken = text or ""
    lower = spoken.lower()
    for tag in INVENTED_TAGS:
        assert tag not in lower, spoken
    assert "(" not in spoken and ")" not in spoken, spoken
    import re
    assert not re.search(r"^(?:%s)\s*\." % "|".join(CUE_NAMES), spoken), spoken


# --- 1. Transport wiring and error status ---------------------------------


def test_default_transport_is_http_client(monkeypatch):
    monkeypatch.delenv("LOCALPLAYTTS_XAI_TRANSPORT", raising=False)
    transport = transport_from_env()
    try:
        assert isinstance(transport, HttpxTransport)
    finally:
        close = getattr(getattr(transport, "client", None), "close", None)
        if callable(close):
            close()


def test_failed_confirm_moves_log_to_error(data_dir):
    def boom(url, headers, body):
        raise TimeoutError("connection timed out to api.x.ai")

    app = _app(
        data_dir,
        MockTransport(boom),
        xai_confirm_threshold_usd=0.000001,
        xai_confirm_threshold_tokens=1,
    )
    with TestClient(app) as client:
        pid, _ = _import_source(client)
        created = client.post(
            "/api/v1/projects/%s/xai/requests" % pid,
            json={"scope": "project", "mode": "full", "confirm": False},
        )
        assert created.status_code == 409, created.text
        log = created.json()["request"]
        assert log["status"] in {"estimated", "pending_confirm"}
        confirmed = client.post("/api/v1/xai/requests/%s/confirm" % log["id"])
        assert confirmed.status_code == 200, confirmed.text
        body = confirmed.json()
        # pc-run-fixes-9: a broken connection before any request id is not «error» but
        # «transport_error_unknown» (may have been paid; counted as possibly spent, no resend)
        assert body["status"] == "transport_error_unknown"
        assert body.get("error")
        assert "timed out" in body["error"].lower() or "timeouterror" in body["error"].lower()
        listed = client.get("/api/v1/projects/%s/xai/logs" % pid).json()
        row = next(item for item in listed if item["id"] == log["id"])
        assert row["status"] == "transport_error_unknown"
        assert row["status"] != "estimated"


# --- 2. Key sources and precedence ----------------------------------------


def test_xai_key_file_beats_env_and_never_leaks(data_dir, monkeypatch):
    monkeypatch.setenv("XAI_API_KEY", "xai-env-secret-value-AAAA")
    layout = DataLayout(data_dir)
    secrets = SecretStore(layout)
    assert secrets.get_xai_key_source() == "env"
    payload = xai_key_status_payload(secrets)
    assert payload["has_key"] is True
    assert payload["source"] == "env"
    assert "окружения" in payload["label"]
    blob = json.dumps(payload, ensure_ascii=False)
    assert "xai-env-secret-value-AAAA" not in blob
    assert "key" not in {k.lower() for k in payload if k not in {"has_key"}}

    secrets.set_xai_key("xai-file-secret-value-BBBB")
    assert secrets.get_xai_key_source() == "file"
    assert secrets.get_xai_key() == "xai-file-secret-value-BBBB"
    payload = xai_key_status_payload(secrets)
    assert payload["has_key"] is True
    assert payload["source"] == "file"
    assert "сохранён" in payload["label"]
    blob = json.dumps(payload, ensure_ascii=False)
    assert "xai-file-secret-value-BBBB" not in blob
    assert "xai-env-secret-value-AAAA" not in blob

    app = _app(data_dir, MockTransport(lambda *a, **k: {"choices": [{"message": {"content": "{}"}}], "usage": {}}))
    with TestClient(app) as client:
        status = client.get("/api/v1/settings/xai-key/status")
        assert status.status_code == 200
        body = status.json()
        assert body["has_key"] is True
        assert body.get("source") == "file"
        assert "xai-file-secret-value-BBBB" not in status.text
        assert "xai-env-secret-value-AAAA" not in status.text


def test_xai_key_env_only_sets_has_key(data_dir, monkeypatch):
    monkeypatch.setenv("XAI_API_KEY", "xai-env-only-secret-CCCC")
    monkeypatch.delenv("LOCALPLAYTTS_XAI_TRANSPORT", raising=False)
    app = _app(data_dir, MockTransport(lambda *a, **k: {"choices": [{"message": {"content": "{}"}}], "usage": {}}))
    with TestClient(app) as client:
        body = client.get("/api/v1/settings/xai-key/status").json()
        assert body["has_key"] is True
        assert body["source"] == "env"
        assert "xai-env-only-secret-CCCC" not in str(body)


# --- 3. Reasoning tokens in estimate and actual cost ----------------------


def test_fixture_usage_counts_reasoning_at_output_rate():
    usage = _fixture()["response"]["usage"]
    parts = usage_token_parts(usage)
    assert parts["prompt_tokens"] == 1310
    assert parts["completion_tokens"] == 2524
    assert parts["reasoning_tokens"] == 851
    assert parts["cached_tokens"] == 128
    assert parts["billed_output_tokens"] == 2524 + 851
    # xAI ticks: 99_406_000 * 1e-10 = $0.0099406 → rounded to 6 dp
    with_ticks = cost_from_usage(usage)
    assert with_ticks == round(99_406_000 / 1e10, 6)
    no_ticks = dict(usage)
    no_ticks.pop("cost_in_usd_ticks")
    token_cost = cost_from_usage(no_ticks)
    assert abs(token_cost - 0.0099406) < 5e-6


def test_estimate_bills_reasoning_at_output_rate():
    with_reason = estimate_request(2000, "full", reasoning_effort="low")
    without = estimate_request(2000, "full", reasoning_effort="none")
    assert with_reason["est_reasoning_tokens"] > 0
    assert without["est_reasoning_tokens"] == 0
    # The extra cost equals reasoning tokens billed at the output rate.
    delta = round(with_reason["est_cost_usd"] - without["est_cost_usd"], 6)
    expected = estimate_cost_usd(0, 0, reasoning_tokens=with_reason["est_reasoning_tokens"])
    assert abs(delta - expected) < 5e-6


# --- 4. Prompt/schema contract and typo rejection -------------------------


def test_system_prompt_and_schema_enforce_app_markup(data_dir):
    seen = {}

    def handler(url, headers, body):
        seen["body"] = body
        return {
            "choices": [{"message": {"content": json.dumps({"lines": []})}}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
        }

    app = _app(data_dir, MockTransport(handler))
    with TestClient(app) as client:
        pid, _ = _import_source(client)
        client.post(
            "/api/v1/projects/%s/xai/requests" % pid,
            json={"scope": "project", "mode": "full", "confirm": True},
        )
    system = seen["body"]["messages"][0]["content"]
    assert "id" in system.lower()
    assert "[emotion:" in system or "emotion:" in system
    assert "не менять" in system.lower() or "do not change words" in system.lower()
    assert "U+0301" in system or "0301" in system
    schema = seen["body"]["response_format"]["json_schema"]["schema"]
    line_schema = schema["properties"]["lines"]["items"]
    required = set(line_schema["required"])
    assert {"id", "marked_text", "character", "line_type"} <= required
    assert line_schema.get("additionalProperties") is False


def test_typo_prisovookupit_is_rejected():
    original = (
        "Сейчас утренник, мороз в три градуса, а вишня вся в цвету. "
        "Не могу одобрить нашего климата. (Вздыхает.) Не могу. "
        "Наш климат не может способствовать в самый раз. "
        "Вот, Ермолай Алексеич, позвольте вам присовокупить, купил я себе третьего дня сапоги."
    )
    marked = (
        "Епи́ходов. [emotion: melancholic] Сейча́с у́тренник, моро́з в три гра́дуса, "
        "а ви́шня вся в цвету́. Не могу́ одобри́ть на́шего кли́мата. (Взды́хает.) Не могу́. "
        "Наш кли́мат не мо́жет спосо́бствовать в са́мый раз. "
        "Вот, Ермола́й Алексе́ич, позво́льте вам присвооку́пить, купи́л я себе́ тре́тьего дня сапоги́."
    )
    result = sanitize_marked_line(marked, original_text=original)
    assert result.rejected is True
    assert result.text_changed is True
    assert any("присвоокуп" in w or "присовокуп" in w for w in result.warnings)
    assert "Епиходов" not in result.marked_text.split()[0] if result.marked_text else True
    assert result.character == "Епиходов"
    _spoken_clean(result.marked_text)


# --- 5. Local parser «Имя. текст» and accept creates roles ---------------


def test_parser_understands_period_play_format():
    script = parse_text(SOURCE)
    names = set(script.characters)
    assert names == {"Дуняша", "Лопахин", "Епиходов"}
    lines = [ln for sc in script.scenes for ln in sc.lines]
    assert len(lines) == 20
    spoken = [ln.original_text for ln in lines]
    for text in spoken:
        assert not text.startswith("Дуняша.")
        assert not text.startswith("Лопахин.")
        assert not text.startswith("Епиходов.")
        assert not text.startswith("Епиходов (")
        assert not text.startswith("Лопахин (")
        assert not text.startswith("Дуняша (")
    attributed = [ln for ln in lines if ln.character]
    assert len(attributed) >= 16
    # Unattributed: narrative remarks and «Я пойду…»
    bare = [ln.original_text for ln in lines if not ln.character]
    assert any(t.startswith("Входит Епиходов") for t in bare)
    assert any(t.startswith("Я пойду") for t in bare)
    # A one-off «Москва. Утро такое.» must not invent a character.
    lonely = parse_text("Москва. Утро такое холодное.\nПетя. Привет.\n")
    assert "Москва" not in lonely.characters
    assert "ни одна строка не атрибутирована" in " ".join(lonely.warnings)


def test_accept_creates_missing_character(data_dir):
    def handler(url, headers, body):
        user = json.loads(body["messages"][-1]["content"])
        line = user["lines"][0]
        return {
            "choices": [{"message": {"content": json.dumps({
                "lines": [{
                    "id": line["id"],
                    "character": "Раневская",
                    "line_type": "dialogue",
                    "marked_text": line["original_text"],
                }]
            }, ensure_ascii=False)}}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 8, "total_tokens": 18},
        }

    app = _app(data_dir, MockTransport(handler))
    with TestClient(app) as client:
        pid = client.post("/api/v1/projects", json={"name": "Роли"}).json()["id"]
        # A single unattributed line — no characters at import.
        imported = client.post(
            "/api/v1/projects/%s/import" % pid,
            data={"text": "Какой сегодня день.", "fmt": "txt"},
        )
        assert imported.status_code == 200, imported.text
        assert imported.json()["characters"] == [] or all(
            (c.get("name") or "") != "Раневская" for c in imported.json()["characters"]
        )
        sent = client.post(
            "/api/v1/projects/%s/xai/requests" % pid,
            json={"scope": "project", "mode": "full", "confirm": True},
        )
        assert sent.status_code == 200, sent.text
        log_id = sent.json()["id"]
        accepted = client.post(
            "/api/v1/xai/requests/%s/accept" % log_id,
            json={"scope": "project", "mode": "all"},
        )
        assert accepted.status_code == 200, accepted.text
        chars = client.get("/api/v1/projects/%s/characters" % pid).json()
        names = {c["name"] for c in chars}
        assert "Раневская" in names
        new_id = next(c["id"] for c in chars if c["name"] == "Раневская")
        lines = client.get("/api/v1/projects/%s/lines" % pid).json()
        assert lines[0]["character_id"] == new_id


# --- 6. Daily limit uses local (Moscow) time, not UTC --------------------


def test_limit_day_uses_moscow_or_configured_tz():
    # 26 Nov 2026 22:30 UTC is already 27 Nov 01:30 in Moscow, still 26 Nov in UTC.
    moment = datetime(2026, 11, 26, 22, 30, tzinfo=timezone.utc)
    assert limit_day(tz_name="Europe/Moscow", now=moment) == "2026-11-27"
    assert limit_day(tz_name="UTC", now=moment) == "2026-11-26"
    assert limit_day(settings={"xai_timezone": "Europe/Moscow"}, now=moment) == "2026-11-27"


# --- Replay of the live fixture ------------------------------------------


def test_replay_vishnevy_sad_fixture(data_dir, monkeypatch):
    monkeypatch.setenv("LOCALPLAYTTS_XAI_TRANSPORT", "replay")
    monkeypatch.setenv("LOCALPLAYTTS_XAI_REPLAY_PATH", str(FIXTURE_PATH))
    app = create_app(
        data_dir=data_dir,
        settings_override={
            "tts_backend": "mock",
            "xai_confirm_threshold_usd": 10,
            "xai_confirm_threshold_tokens": 10_000_000,
            "xai_timezone": "Europe/Moscow",
        },
        tts_backend=MockTTS(),
        xai_transport=None,
    )
    with TestClient(app) as client:
        pid, lines = _import_source(client)
        assert len(lines) == 20
        chars = client.get("/api/v1/projects/%s/characters" % pid).json()
        names = {c["name"] for c in chars}
        assert names == {"Дуняша", "Лопахин", "Епиходов"}

        sent = client.post(
            "/api/v1/projects/%s/xai/requests" % pid,
            json={"scope": "project", "mode": "full", "confirm": True},
        )
        assert sent.status_code == 200, sent.text
        log = sent.json()
        assert log["status"] == "sent"
        assert abs(float(log["actual_cost"]) - 0.0099406) < 5e-6
        usage_tokens = int(log.get("total_tokens") or 0)
        assert usage_tokens == 4685

        diff = log["result"]["diff"]
        assert len(diff) == 20
        rejected = [item for item in diff if item.get("rejected") or item.get("text_changed")]
        assert len(rejected) == 1
        blob = " ".join(rejected[0].get("warnings") or []) + (rejected[0].get("proposed") or "")
        assert "присвоокуп" in blob or "присовокуп" in blob

        for item in diff:
            _spoken_clean(item.get("proposed") or "")

        accepted = client.post(
            "/api/v1/xai/requests/%s/accept" % log["id"],
            json={"scope": "project", "mode": "all"},
        )
        assert accepted.status_code == 200, accepted.text
        stored = client.get("/api/v1/projects/%s/lines" % pid).json()
        typo = next(ln for ln in stored if "присовокупить" in (ln.get("original_text") or ""))
        # Corrupted wording must not be written.
        assert "присвоокуп" not in (typo.get("marked_text") or "")
        assert typo["character_id"]  # role still applied
        # «Я пойду» attributed to Епиходов
        epi_id = next(c["id"] for c in chars if c["name"] == "Епиходов")
        y_poydu = next(ln for ln in stored if (ln.get("original_text") or "").startswith("Я пойду"))
        assert y_poydu["character_id"] == epi_id
        # Applied spoken text stays clean.
        for ln in stored:
            marked = ln.get("marked_text") or ""
            if ln["id"] == typo["id"]:
                continue
            if ln.get("markup_source") == "xai":
                _spoken_clean(marked)
