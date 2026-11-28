"""pc-run-fixes-2 #5: pauses and ё have coverage thresholds; «Дорасширить» gets a per-line
to-do and brings the markup up to the thresholds. Mock/replay only.

PC run (c049d55): full markup added 0 new <break>, pauses 10 %, ё 25 %, «Без десяти час»
left unstressed.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from fastapi.testclient import TestClient

from localplaytts.api.app import create_app
from localplaytts.tts.mock import MockTTS
from localplaytts.xai.coverage import (
    DEFAULT_THRESHOLDS,
    coverage_of_diff,
    coverage_warning,
    line_features,
    missing_features,
    thresholds,
)
from localplaytts.xai.transport import MockTransport

from test_xai_full_coverage import SOURCE, _stress_everything, fix_by_hints


def test_thresholds_include_pause_and_yo():
    assert DEFAULT_THRESHOLDS["pause"] > 0 and DEFAULT_THRESHOLDS["yo"] > 0
    t = thresholds({"xai_full_min_pause_pct": 0.3, "xai_full_min_yo_pct": "0.5"})
    assert t["pause"] == 0.3 and t["yo"] == 0.5


def test_line_features_need_and_have():
    assert line_features("Без десяти́ час.")["stress"] is True
    assert line_features("[тихо] Без десяти час.")["stress"] is False
    assert missing_features("[тихо] Без десяти час.") == {"missing": ["stress"], "unstressed_words": ["десяти"]}
    f = line_features("[устало] Ещё не вре́мя... <break:500ms> Пойдём.")
    assert f["yo"] and f["pause"] and f["yo_needed"] and f["pause_needed"]
    m = missing_features("[устало] Еще не вре́мя... Пойдем.")
    assert set(m["missing"]) >= {"yo", "pause"} and m["yo_words"] == ["еще", "пойдем"]
    # No pause point / no ё-word -> nothing demanded.
    one = line_features("[тихо] Кира́.")
    assert not one["pause_needed"] and not one["yo_needed"]
    # An ellipsis at the very end is not a pause point.
    assert not line_features("Что ты, Дуняша, такая...")["pause_needed"]


def _diff(texts):
    return [{"line_id": "l%d" % i, "proposed": t, "proposed_line_type": "dialogue"} for i, t in enumerate(texts)]


def test_pc_like_answer_warns_on_pauses_and_yo():
    # Stress + emotion everywhere, but no <break> and е instead of ё — the PC run.
    texts = [
        "[устало] Е́ще не вре́мя. Пойде́м.",
        "[тихо] Что́ ты... Не на́до.",
        "[тревожно] Где́ ты была́? Я жда́л.",
        "[спокойно] Хорошо́.",
    ]
    cov = coverage_of_diff(_diff(texts))
    assert cov["pct"]["pause"] == 0.0 and cov["bases"]["pause"] == 3
    assert cov["pct"]["yo"] == 0.0
    warn = coverage_warning(cov, thresholds({}))
    assert warn and "паузы" in warn.split("Ниже порога:")[1] and "ё" in warn.split("Ниже порога:")[1]
    assert set(cov["sparse_line_ids"]) == {"l0", "l1", "l2"}


def _sparse_full_handler(calls):
    """Full pass = PC answer: stress + emotion, no pauses, no ё. Expand = fix the to-do."""

    def handler(url, headers, body):
        system = body["messages"][0]["content"]
        payload = json.loads(body["messages"][1]["content"])
        mode = "expand" if "дорасширение" in system else "full"
        calls.append({"mode": mode, "system": system, "lines": payload["lines"]})
        out = []
        for ln in payload["lines"]:
            text = ln.get("marked_text") or ln["original_text"]
            marked = fix_by_hints(ln) if mode == "expand" else _stress_everything(text)
            out.append({"id": ln["id"], "character": ln.get("character"), "line_type": "dialogue",
                        "marked_text": marked, "stage_note": ""})
        return {"choices": [{"message": {"content": json.dumps({"lines": out}, ensure_ascii=False)}}],
                "usage": {"prompt_tokens": 3000, "completion_tokens": 2600, "total_tokens": 5600}}
    return handler


def _client(data_dir, transport, **settings):
    cfg = {"tts_backend": "mock", "xai_confirm_threshold_usd": 10, "xai_confirm_threshold_tokens": 10**8}
    cfg.update(settings)
    return TestClient(create_app(data_dir=data_dir, settings_override=cfg, xai_transport=transport, tts_backend=MockTTS()))


def test_full_prompt_demands_pauses_yo_and_every_word(data_dir):
    calls = []
    with _client(data_dir, MockTransport(_sparse_full_handler(calls))) as c:
        pid = c.post("/api/v1/projects", json={"name": "П"}).json()["id"]
        c.post("/api/v1/projects/%s/import" % pid, data={"text": SOURCE, "fmt": "txt"})
        log = c.post("/api/v1/projects/%s/xai/requests" % pid, json={"scope": "project", "mode": "full", "confirm": True}).json()
    system = calls[0]["system"]
    for needle in ("EVERY word", "Без десяти́ час", "never е instead of ё", "Pauses are REQUIRED", "<break:300ms>"):
        assert needle in system, needle
    res = log["result"]
    assert res["coverage"]["pct"]["stress"] >= 0.8
    assert res["coverage"]["pct"]["pause"] < DEFAULT_THRESHOLDS["pause"]
    assert res["coverage"]["pct"]["yo"] < DEFAULT_THRESHOLDS["yo"]
    assert "паузы" in res["coverage_warning"] and res["coverage"]["sparse_line_ids"]


def test_manual_expand_sends_todo_and_reaches_thresholds(data_dir):
    """The «Дорасширить слабые строки» button: mode=expand with the sparse ids."""
    calls = []
    with _client(data_dir, MockTransport(_sparse_full_handler(calls))) as c:
        pid = c.post("/api/v1/projects", json={"name": "П"}).json()["id"]
        c.post("/api/v1/projects/%s/import" % pid, data={"text": SOURCE, "fmt": "txt"})
        full = c.post("/api/v1/projects/%s/xai/requests" % pid, json={"scope": "project", "mode": "full", "confirm": True}).json()
        sparse = full["result"]["coverage"]["sparse_line_ids"]
        c.post("/api/v1/xai/requests/%s/accept" % full["id"], json={})
        exp = c.post("/api/v1/projects/%s/xai/requests" % pid,
                     json={"mode": "expand", "line_ids": sparse, "confirm": True}).json()
    sent = calls[1]["lines"]
    assert calls[1]["mode"] == "expand" and {l["id"] for l in sent} == set(sparse)
    assert all("missing" in l for l in sent)
    assert any("pause" in l["missing"] for l in sent) and any("yo" in l["missing"] for l in sent)
    assert any(l.get("yo_words") for l in sent)
    assert "you MUST fix every listed item" in calls[1]["system"]
    cov = exp["result"]["coverage"]
    lim = thresholds({})
    for f in ("stress", "yo", "pause", "emotion"):
        assert cov["pct"][f] >= lim[f], (f, cov)
    assert exp["result"]["coverage_warning"] is None


def test_auto_expand_reaches_pause_and_yo_thresholds(data_dir):
    calls = []
    with _client(data_dir, MockTransport(_sparse_full_handler(calls)), xai_full_auto_expand=True) as c:
        pid = c.post("/api/v1/projects", json={"name": "П"}).json()["id"]
        c.post("/api/v1/projects/%s/import" % pid, data={"text": SOURCE, "fmt": "txt"})
        log = c.post("/api/v1/projects/%s/xai/requests" % pid, json={"scope": "project", "mode": "full", "confirm": True}).json()
    assert [x["mode"] for x in calls] == ["full", "expand"]
    res = log["result"]
    assert res["coverage_before_expand"]["pct"]["pause"] < DEFAULT_THRESHOLDS["pause"]
    assert res["coverage"]["pct"]["pause"] >= DEFAULT_THRESHOLDS["pause"]
    assert res["coverage"]["pct"]["yo"] >= DEFAULT_THRESHOLDS["yo"]
    assert res["coverage_warning"] is None
    breaks = sum(len(re.findall(r"<break:", d["proposed"] or "")) for d in res["diff"])
    assert breaks >= 5
