"""pc-run-fixes #5: «Полная» разметка must ask for stress/ё/emotion/pause and check coverage.

Replay/mock only. The sparse answer reproduces the PC run (2 emotions, 0 stress, 0 ё).
"""
from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient

from localplaytts.api.app import create_app
from localplaytts.tts.mock import MockTTS
from localplaytts.xai.coverage import coverage_of_diff, line_features
from localplaytts.xai.transport import MockTransport

SOURCE = (Path(__file__).parent / "fixtures" / "source_vishnevy_sad_fragment.txt").read_text(encoding="utf-8")

STRESSED = {
    "Отстань. Надоел.": "[раздражённо] Отста́нь. <break:300ms> Надое́л.",
    "И квасу мне принесешь.": "[небрежно] И ква́су мне принесёшь.",
}


def _stress_everything(text: str) -> str:
    """Toy marker: acute after the first vowel of every 2+ syllable word, plus an emotion."""
    import re

    vowels = "аеиоуыэюяАЕИОУЫЭЮЯ"

    def word(m):
        w = m.group(0)
        if sum(ch in vowels + "ёЁ" for ch in w) < 2 or "ё" in w:
            return w
        for i, ch in enumerate(w):
            if ch in vowels:
                return w[: i + 1] + "\u0301" + w[i + 1:]
        return w

    return "[спокойно] " + re.sub(r"[А-Яа-яЁё]+", word, text)


def fix_by_hints(ln):
    """A well-behaved expand model: fixes exactly the to-do list sent with the line."""
    import re

    text = ln.get("marked_text") or ln["original_text"]
    missing = ln.get("missing") or []
    if "yo" in missing:
        for w in ln.get("yo_words") or []:
            yo = {"еще": "ещё", "все равно": "всё равно", "прическа": "причёска"}.get(w) or w[::-1].replace("е", "ё", 1)[::-1]
            pat = "\u0301?".join(re.escape(ch) for ch in w) + "\u0301?"
            text = re.sub(r"(?i)(?<![а-яё])%s(?![а-яё])" % pat, lambda m: (yo[0].upper() + yo[1:]) if m.group(0)[0].isupper() else yo, text, count=1)
    if "stress" in missing:
        body = _stress_everything(text)[len("[спокойно] "):]
        text = body
    if "pause" in missing:
        text = re.sub(r"(\.\.\.|…|[.!?])(\s+)(?=\S)", r"\1 <break:400ms>\2", text, count=1)
        if "<break" not in text:
            text = re.sub(r"(\s[—–-])(\s)", r"\1 <break:400ms>\2", text, count=1)
    if "emotion" in missing:
        text = "[спокойно] " + text
    return text


def _handler(calls, sparse=True):
    def handler(url, headers, body):
        system = body["messages"][0]["content"]
        payload = json.loads(body["messages"][1]["content"])
        mode = "expand" if "дорасширение" in system else "full"
        calls.append({"mode": mode, "system": system, "ids": [ln["id"] for ln in payload["lines"]]})
        lines = []
        for i, ln in enumerate(payload["lines"]):
            text = ln.get("marked_text") or ln["original_text"]
            if mode == "full" and sparse:
                out = ("[тревожно] " + text) if i in (0, 3) else text  # PC: 2 emotions, no stress
            elif mode == "expand":
                out = fix_by_hints(ln)  # pc-run-fixes-2 #5: only what `missing` asks for
            else:
                out = _stress_everything(text)
            lines.append({"id": ln["id"], "character": ln.get("character"), "line_type": "dialogue",
                          "marked_text": out, "stage_note": ""})
        return {
            "choices": [{"message": {"content": json.dumps({"lines": lines}, ensure_ascii=False)}}],
            "usage": {"prompt_tokens": 3000, "completion_tokens": 2600, "total_tokens": 5600},
        }
    return handler


def _client(data_dir, transport, **settings):
    cfg = {"tts_backend": "mock", "xai_confirm_threshold_usd": 10, "xai_confirm_threshold_tokens": 10**8}
    cfg.update(settings)
    return TestClient(create_app(data_dir=data_dir, settings_override=cfg, xai_transport=transport, tts_backend=MockTTS()))


def _import(client):
    pid = client.post("/api/v1/projects", json={"name": "Полная"}).json()["id"]
    client.post("/api/v1/projects/%s/import" % pid, data={"text": SOURCE, "fmt": "txt"})
    return pid


def test_full_prompt_demands_every_feature(data_dir):
    calls = []
    with _client(data_dir, MockTransport(_handler(calls))) as c:
        pid = _import(c)
        c.post("/api/v1/projects/%s/xai/requests" % pid, json={"scope": "project", "mode": "full", "confirm": True})
    system = calls[0]["system"]
    for needle in ("EVERY dialogue line", "U+0301", "ё", "emotion tag", "<break:", "never reduces stress"):
        assert needle in system, needle
    assert "[пауза:" not in system


def test_line_features():
    f = line_features("[раздражённо] Отста́нь. <break:300ms> Надое́л.")
    assert {k: f[k] for k in ("stress", "yo", "emotion", "pause", "has_multisyllable")} == {
        "stress": True, "yo": True, "emotion": True, "pause": True, "has_multisyllable": True}
    assert line_features("Отстань. Надоел.")["stress"] is False


def test_sparse_full_answer_gets_visible_warning(data_dir):
    calls = []
    with _client(data_dir, MockTransport(_handler(calls))) as c:
        pid = _import(c)
        log = c.post("/api/v1/projects/%s/xai/requests" % pid, json={"scope": "project", "mode": "full", "confirm": True}).json()
    result = log["result"]
    cov = result["coverage"]
    assert cov["lines"] >= 17
    assert cov["counts"]["stress"] == 0 and cov["counts"]["yo"] == 0
    assert cov["pct"]["emotion"] < 0.5
    assert "Разметка неполная" in result["coverage_warning"]
    assert "ударения 0%" in result["coverage_warning"]
    assert [x["mode"] for x in calls] == ["full"]  # no second paid call by default


def test_auto_expand_second_pass_fills_sparse_lines(data_dir):
    calls = []
    with _client(data_dir, MockTransport(_handler(calls)), xai_full_auto_expand=True) as c:
        pid = _import(c)
        log = c.post("/api/v1/projects/%s/xai/requests" % pid, json={"scope": "project", "mode": "full", "confirm": True}).json()
        logs = c.get("/api/v1/projects/%s/xai/logs" % pid).json()
    assert [x["mode"] for x in calls] == ["full", "expand"]
    result = log["result"]
    assert result["expand_log_id"]
    assert result["expand_merged"] >= 15
    assert result["coverage"]["pct"]["stress"] >= 0.8
    assert result["coverage"]["pct"]["emotion"] >= 0.5
    assert result["coverage_warning"] is None
    assert result["coverage_before_expand"]["counts"]["stress"] == 0
    assert {l["mode"] for l in logs} >= {"full", "expand"}
    # The expand pass only received the sparse lines, with the full-pass markup as marked_text.
    assert set(calls[1]["ids"]) <= set(calls[0]["ids"])


def test_auto_expand_respects_confirmation_threshold(data_dir):
    calls = []
    with _client(data_dir, MockTransport(_handler(calls)), xai_full_auto_expand=True, xai_confirm_threshold_usd=0.0001) as c:
        pid = _import(c)
        log = c.post("/api/v1/projects/%s/xai/requests" % pid, json={"scope": "project", "mode": "full", "confirm": True}).json()
    assert [x["mode"] for x in calls] == ["full"]
    assert "Автодорасширение не запущено" in log["result"]["coverage_warning"]


def test_replay_fixture_reports_coverage(data_dir, monkeypatch):
    """The recorded live full answer (finding #10 fixture) — coverage is reported, diff unchanged."""
    fixture = Path(__file__).parent / "fixtures" / "xai_full_vishnevy_sad_fixture.json"
    monkeypatch.setenv("LOCALPLAYTTS_XAI_TRANSPORT", "replay")
    monkeypatch.setenv("LOCALPLAYTTS_XAI_REPLAY_PATH", str(fixture))
    app = create_app(
        data_dir=data_dir,
        settings_override={"tts_backend": "mock", "xai_confirm_threshold_usd": 10, "xai_confirm_threshold_tokens": 10**8},
        tts_backend=MockTTS(), xai_transport=None,
    )
    with TestClient(app) as c:
        pid = _import(c)
        log = c.post("/api/v1/projects/%s/xai/requests" % pid, json={"scope": "project", "mode": "full", "confirm": True}).json()
    cov = log["result"]["coverage"]
    assert cov["lines"] > 0 and set(cov["pct"]) == {"stress", "yo", "emotion", "pause"}
    assert len(log["result"]["diff"]) == 20
