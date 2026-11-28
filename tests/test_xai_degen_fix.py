"""xai-degen-fix (2026-11-28 incident): xAI finished at once but the model degenerated —
after the first line ``"splits": [`` and thousands of spaces, the JSON never closed — and the
worker polled for hours. Mock transports only (conftest guards *.x.ai and api.runpod.ai)."""
from __future__ import annotations

import json
import re
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from localplaytts.api.app import create_app
from localplaytts.tts.mock import MockTTS
from localplaytts.xai import degen
from localplaytts.xai import service as xai_service
from localplaytts.xai.mock import deterministic_markup_handler
from localplaytts.xai.transport import MockTransport

FAST = {"xai_poll_first_s": 0, "xai_poll_initial_s": 0.01, "xai_poll_max_s": 0.03}
USAGE = {"prompt_tokens": 80, "completion_tokens": 40, "total_tokens": 120}


def _app(data_dir, transport, autostart=True, **settings):
    base = {"tts_backend": "mock", "xai_confirm_threshold_usd": 100, "xai_confirm_threshold_tokens": 10 ** 9}
    base.update(FAST)
    base.update(settings)
    return create_app(data_dir=data_dir, settings_override=base, xai_transport=transport,
                      tts_backend=MockTTS(), xai_worker_autostart=autostart)


def _project(c, n=4):
    pid = c.post("/api/v1/projects", json={"name": "degen"}).json()["id"]
    text = "Сцена 1\n" + "".join("Анна: Реплика номер %d, сказано тихо.\n" % (i + 1) for i in range(n))
    assert c.post("/api/v1/projects/%s/import" % pid, data={"text": text, "fmt": "txt"}).status_code == 200
    return pid


def _send(c, pid, mode="full"):
    r = c.post("/api/v1/projects/%s/xai/requests" % pid, json={"mode": mode, "confirm": True, "scope": "project"})
    assert r.status_code in (200, 202), r.text
    return r.json()


def _get(c, tid):
    return c.get("/api/v1/xai/requests/%s" % tid).json()


def _wait(c, tid, statuses, timeout=30.0):
    end = time.monotonic() + timeout
    t = None
    while time.monotonic() < end:
        t = _get(c, tid)
        if t["status"] in statuses:
            return t
        time.sleep(0.02)
    raise AssertionError("ticket %s stuck in %s" % (tid, t and t["status"]))


def _settle(c, pid, tid, statuses=("sent", "failed_parse", "partial", "error"), timeout=30.0):
    """Wait for the ticket and for the worker to go idle (no active ticket in the project)."""
    t = _wait(c, tid, statuses, timeout)
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        active = c.get("/api/v1/projects/%s/xai/tickets?active=1" % pid).json()
        if not any(x.get("active") for x in active):
            return _get(c, tid)
        time.sleep(0.02)
    raise AssertionError("worker never went idle")


def _rows(app, pid):
    return app.state.xai.store.list_xai_tickets(pid)


def _request_lines(body):
    user = [m for m in body["messages"] if m["role"] == "user"][-1]["content"]
    return json.loads(user)["lines"]


def _good(body):
    return deterministic_markup_handler("", {}, body)


def _with_content(content, finish_reason=None, usage=USAGE):
    choice = {"message": {"role": "assistant", "content": content}}
    if finish_reason:
        choice["finish_reason"] = finish_reason
    out = {"id": "mock", "choices": [choice]}
    if usage:
        out["usage"] = dict(usage)
    return out


def _incident(body):
    """The 2026-11-28 shape: the first line is fine, then `"splits": [` + 5000 spaces, never closed."""
    first = _request_lines(body)[0]["id"]
    head = json.dumps({"lines": [{"id": first, "marked_text": "[тихо] Реплика", "character": None,
                                  "line_type": "dialogue"}]}, ensure_ascii=False)[:-2]  # drop `]}`
    return _with_content(head + ', "splits": [' + " " * 5000, usage={"prompt_tokens": 80, "completion_tokens": 4179, "total_tokens": 4259})


def _truncated(body):
    good = _good(body)["choices"][0]["message"]["content"]
    return _with_content(good[: len(good) // 2])


def _missing_ids(body):
    good = json.loads(_good(body)["choices"][0]["message"]["content"])
    good["lines"] = good["lines"][:-1]
    return _with_content(json.dumps(good, ensure_ascii=False))


class Script:
    """Handler that answers with a scripted sequence; the last item repeats."""

    def __init__(self, *steps):
        self.steps = steps
        self.n = 0

    def __call__(self, url, headers, body):
        step = self.steps[min(self.n, len(self.steps) - 1)]
        self.n += 1
        return step(body)


# ---------------------------------------------------------------- 1. schema / parser

def _all_keys(obj):
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield k
            yield from _all_keys(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from _all_keys(v)


def test_schema_has_no_splits_or_original_text_and_keeps_consumed_fields():
    props = xai_service.MARKUP_JSON_SCHEMA["schema"]["properties"]["lines"]["items"]["properties"]
    assert set(props) == {"id", "marked_text", "character_id", "character", "line_type", "stage_note"}
    assert "splits" not in set(_all_keys(xai_service.MARKUP_JSON_SCHEMA))
    # the opt-in split pass of `expand` keeps its own variant
    assert "splits" in set(_all_keys(xai_service.MARKUP_JSON_SCHEMA_SPLITS))


def test_request_bodies_follow_the_schema_per_mode(data_dir):
    app = _app(data_dir, MockTransport(deterministic_markup_handler))
    svc = app.state.xai
    for mode in ("full", "format-only", "expand"):
        assert "splits" not in json.dumps(svc._build_body(mode, "{}"))
    svc.settings["xai_expand_split_long_lines"] = True
    assert "splits" in json.dumps(svc._build_body("expand", "{}")["response_format"])
    assert "splits" not in json.dumps(svc._build_body("full", "{}")["response_format"])


def test_old_raw_with_splits_still_parses_and_splits_are_ignored(data_dir):
    app = _app(data_dir, MockTransport(deterministic_markup_handler))
    with TestClient(app) as c:
        pid = _project(c, 2)
        lines = c.get("/api/v1/projects/%s/lines" % pid).json()
        svc = app.state.xai
        parsed = {"lines": [{"id": ln["id"], "original_text": ln["original_text"],
                             "marked_text": ln["original_text"], "character": None, "line_type": "dialogue",
                             "splits": [{"offset": 0, "text": "x"}]} for ln in lines if ln["line_type"] == "dialogue"]}
        diff = svc._build_diff(pid, {}, parsed)
        assert diff and all(d["splits"] == [] and d["changed"] is False for d in diff)


# ---------------------------------------------------------------- 2. detector + token cap

def test_degeneration_detector():
    assert degen.detect_degeneration('{"lines": [{"id": "a", "splits": [' + " " * 5000) == "whitespace"
    assert degen.detect_degeneration("{" + "\n" * 200) == "whitespace"
    assert degen.detect_degeneration('{"a": "' + "а" * 500 + '"}') == "char_run"
    assert degen.detect_degeneration('{"a": "' + "да " * 100 + '"}') == "token_run"
    pretty = json.dumps({"lines": [{"id": "x%d" % i, "marked_text": "[тихо] Реплика… да, да, да"} for i in range(200)]},
                        ensure_ascii=False, indent=4)
    assert degen.detect_degeneration(pretty) is None
    assert degen.detect_degeneration("") is None and degen.detect_degeneration(None) is None


def test_max_completion_tokens_is_sized_from_the_part_and_capped():
    assert degen.max_completion_tokens(0) == degen.MAX_COMPLETION_FLOOR
    assert degen.max_completion_tokens(None) == degen.MAX_COMPLETION_FLOOR
    mid = degen.max_completion_tokens(5000)
    assert degen.MAX_COMPLETION_FLOOR < mid == int(5000 * degen.MAX_COMPLETION_FACTOR) + degen.MAX_COMPLETION_SLACK
    assert degen.max_completion_tokens(10 ** 7) == degen.MAX_COMPLETION_CAP


def test_request_carries_max_completion_tokens(data_dir):
    tr = MockTransport(deterministic_markup_handler)
    app = _app(data_dir, tr)
    with TestClient(app) as c:
        pid = _project(c)
        t = _settle(c, pid, _send(c, pid)["id"])
        assert t["status"] == "sent"
    cap = tr.calls[0]["json"]["max_completion_tokens"]
    assert degen.MAX_COMPLETION_FLOOR <= cap <= degen.MAX_COMPLETION_CAP
    assert "splits" not in json.dumps(tr.calls[0]["json"]["response_format"])
    saved = json.loads((Path(data_dir) / "projects" / pid / "xai" / t["id"] / "request.json").read_text(encoding="utf-8"))
    assert saved["max_completion_tokens"] == cap


# ---------------------------------------------------------------- 3. one automatic retry

@pytest.mark.parametrize("bad,code", [(_incident, "degenerate"), (_truncated, "truncated"), (_missing_ids, "missing_ids")])
def test_unusable_answer_stops_polling_and_retries_exactly_once_then_succeeds(data_dir, bad, code):
    handler = Script(bad, _good)
    tr = MockTransport(handler)
    app = _app(data_dir, tr)
    with TestClient(app) as c:
        pid = _project(c)
        first = _send(c, pid)
        end = _settle(c, pid, first["id"], statuses=("failed_parse",))
        rows = _rows(app, pid)
        assert [r["status"] for r in rows].count("sent") == 1
        orig = next(r for r in rows if r["id"] == first["id"])
        retry = next(r for r in rows if r["id"] != first["id"])
        assert end["status"] == "failed_parse" and end["error_code"] == code
        assert retry["retry_of"] == first["id"] and retry["auto_retry"] == 1 and retry["attempt"] == 2
        assert retry["status"] == "sent" and orig["status"] == "failed_parse"
        assert end["auto_retry_id"] == retry["id"]
        assert "worked" in end["error_en"] or "ok" in end["error_en"].lower()
        # raw of the bad answer is saved before anything else
        assert (Path(data_dir) / "projects" / pid / "xai" / first["id"] / "raw.json").is_file()
        # journal + spend: BOTH paid calls are rows and are counted
        assert len(tr.calls) == 2 and handler.n == 2
        usage = c.get("/api/v1/projects/%s/xai/usage" % pid).json()
        assert usage["project"]["tokens"] == (4259 if code == "degenerate" else 120) + 120
        assert tr.polls <= 2 * 3  # no polling loop: one successful poll per call at most (+ nothing after)
        n_polls = tr.polls
        time.sleep(0.2)
        assert tr.polls == n_polls and len(tr.calls) == 2
        # the shown ticket list follows the retry, not the dead original
        active = c.get("/api/v1/projects/%s/xai/tickets?active=1" % pid).json()
        assert first["id"] not in [t["id"] for t in active]


def test_retry_fails_too_stops_with_localized_error_and_no_third_call(data_dir):
    tr = MockTransport(Script(_incident))
    app = _app(data_dir, tr)
    with TestClient(app) as c:
        pid = _project(c)
        first = _send(c, pid)
        _settle(c, pid, first["id"], statuses=("failed_parse",))
        rows = _rows(app, pid)
        assert len(rows) == 2 and len(tr.calls) == 2
        retry = next(r for r in rows if r["id"] != first["id"])
        t = _wait(c, retry["id"], ("failed_parse",))
        assert t["error_code"] == "degenerate"
        assert "automatic retry failed too" in t["error_en"] and "stopped" in t["error_en"]
        assert "Автоповтор тоже не помог" in t["error_ru"] and "выродилась" in t["error_ru"]
        assert t["error"] == t["error_en"]
        # the same ticket asked again later: still no third call; polling is quiet
        polls = tr.polls
        time.sleep(0.3)
        assert tr.polls == polls and len(tr.calls) == 2
        # a free reparse never starts a paid retry
        r = c.post("/api/v1/xai/requests/%s/reparse" % retry["id"])
        assert r.status_code == 200 and r.json()["status"] == "failed_parse" and len(tr.calls) == 2
        usage = c.get("/api/v1/projects/%s/xai/usage" % pid).json()
        assert usage["project"]["tokens"] == 2 * 4259


def test_retry_respects_the_spend_limit_and_the_off_switch(data_dir):
    LIMIT = 0.005  # fits the estimate of the first call, not the first call's real bill + a retry
    # limit: the first call already used the budget → no retry is sent
    tr = MockTransport(Script(_incident))
    app = _app(data_dir, tr, xai_project_limit_usd=LIMIT)
    with TestClient(app) as c:
        pid = _project(c)
        first = _send(c, pid)
        t = _settle(c, pid, first["id"], statuses=("failed_parse",))
        assert len(tr.calls) == 1 and len(_rows(app, pid)) == 1
        assert "limit" in t["error_en"] and "лимит" in t["error_ru"]
    tr2 = MockTransport(Script(_incident))
    app2 = _app(Path(str(data_dir) + "_b"), tr2, xai_auto_retry_failed_parse=False)
    with TestClient(app2) as c:
        pid = _project(c)
        t = _settle(c, pid, _send(c, pid)["id"], statuses=("failed_parse",))
        assert len(tr2.calls) == 1 and "switched off" in t["error_en"]


def test_answer_without_usage_is_not_blindly_resent(data_dir):
    tr = MockTransport(Script(lambda b: _with_content("not json at all {", usage=None)))
    app = _app(data_dir, tr)
    with TestClient(app) as c:
        pid = _project(c)
        t = _settle(c, pid, _send(c, pid)["id"], statuses=("failed_parse",))
        assert len(tr.calls) == 1 and t["error_code"] in ("truncated", "invalid_json")
        assert "console.x.ai" in t["error_en"]


def test_non_json_text_is_invalid_json_not_truncated(data_dir):
    tr = MockTransport(Script(lambda b: _with_content("Sorry, I cannot do that.")))
    app = _app(data_dir, tr, xai_auto_retry_failed_parse=False)
    with TestClient(app) as c:
        pid = _project(c)
        t = _settle(c, pid, _send(c, pid)["id"], statuses=("failed_parse",))
        assert t["error_code"] == "invalid_json"


def test_finish_reason_length_is_truncated_and_retry_gets_a_bigger_cap(data_dir):
    def cut(body):
        return _with_content(_good(body)["choices"][0]["message"]["content"], finish_reason="length")

    tr = MockTransport(Script(cut, _good))
    app = _app(data_dir, tr)
    with TestClient(app) as c:
        pid = _project(c)
        first = _send(c, pid)
        t = _settle(c, pid, first["id"], statuses=("failed_parse",))
        assert t["error_code"] == "truncated"
        _wait(c, t["auto_retry_id"], ("sent",))
    c1, c2 = (call["json"]["max_completion_tokens"] for call in tr.calls)
    assert c2 == min(degen.MAX_COMPLETION_CAP, c1 * 2)


# ---------------------------------------------------------------- 4. parts (chunks)

def test_failed_part_is_retried_once_and_the_parent_completes(data_dir):
    calls = {"n": 0}

    def handler(url, headers, body):
        calls["n"] += 1
        ids = [ln["id"] for ln in _request_lines(body)]
        if calls["n"] == 2:  # the second part degenerates on its first attempt only
            return _incident(body)
        return _good(body)

    tr = MockTransport(handler)
    app = _app(data_dir, tr, xai_chunk_max_lines=2)
    with TestClient(app) as c:
        pid = _project(c, 4)
        parent = _send(c, pid)
        t = _settle(c, pid, parent["id"], statuses=("sent", "partial", "error"))
        assert t["status"] == "sent", t
        assert t["chunk_total"] == 2 and t["chunks_done"] == 2 and not t.get("chunks_failed")
        assert calls["n"] == 3
        rows = [r for r in _rows(app, pid) if r.get("parent_ticket_id") == parent["id"]]
        assert len(rows) == 3 and sum(r["auto_retry"] for r in rows) == 1
        assert [r["chunk_index"] for r in rows].count(2) == 2
        # both calls are in the parent's totals; the diff has every line exactly once
        assert t["total_tokens"] == 120 * 2 + 4259
        assert len({d["line_id"] for d in t["result"]["diff"]}) == len(t["result"]["diff"]) == 4


def test_part_failing_twice_leaves_a_partial_ticket_with_a_clear_reason(data_dir):
    calls = {"n": 0}

    def handler(url, headers, body):
        calls["n"] += 1
        return _good(body) if calls["n"] == 1 else _incident(body)

    tr = MockTransport(handler)
    app = _app(data_dir, tr, xai_chunk_max_lines=2)
    with TestClient(app) as c:
        pid = _project(c, 4)
        parent = _send(c, pid)
        t = _settle(c, pid, parent["id"], statuses=("partial", "sent", "error"))
        assert t["status"] == "partial"
        assert calls["n"] == 3                       # part 1, part 2, ONE retry of part 2 — no more
        assert t["chunks_done"] == 1 and t["chunks_failed"] == 1 and t["chunk_total"] == 2
        assert t["failed_parts"][0]["chunk_index"] == 2 and t["failed_parts"][0]["error_code"] == "degenerate"
        assert "part 2" in t["error_en"] and "Done 1 of 2" in t["error_en"] and "automatic retry failed too" in t["error_en"]
        assert "часть 2" in t["error_ru"] and "Готово 1 из 2" in t["error_ru"]
        assert t["result"]["diff"]                   # the good part is still usable
        polls = tr.polls
        time.sleep(0.3)
        assert tr.polls == polls and calls["n"] == 3


# ---------------------------------------------------------------- 5. restart / stuck ticket

def test_ticket_stuck_waiting_with_a_complete_but_broken_raw_is_handled_on_resume(data_dir):
    handler = Script(_good, _good)        # call 1's answer is never fetched; the retry is fine
    tr = MockTransport(handler, ready_after_polls=10 ** 9)
    app1 = _app(data_dir, tr)
    with TestClient(app1) as c1:
        pid = _project(c1)
        first = _send(c1, pid)
        t = _wait(c1, first["id"], ("waiting",))
        app1.state.xai_worker.stop()
        # the stored deferred answer is on disk (the old build never looked at it) — degenerate
        raw = Path(data_dir) / "projects" / pid / "xai" / first["id"] / "raw.json"
        body = {"id": "x", "choices": [{"message": {"content": '{"lines": [{"id": "a", "splits": [' + " " * 5000}}],
                "usage": {"prompt_tokens": 80, "completion_tokens": 4179, "total_tokens": 4259}}
        raw.write_text(json.dumps(body), encoding="utf-8")
    polls_before = tr.polls
    tr.ready_after_polls = 0
    app2 = _app(data_dir, tr)
    with TestClient(app2) as c2:
        t = _wait(c2, first["id"], ("failed_parse",))
        end = time.monotonic() + 20
        while time.monotonic() < end and not any(r["status"] == "sent" for r in _rows(app2, pid)):
            time.sleep(0.02)
        assert [r["status"] for r in _rows(app2, pid)].count("sent") == 1
        assert t["error_code"] == "degenerate"
    assert len(tr.calls) == 2                      # the original + exactly one retry
    # the stuck ticket was NOT polled again — the stored answer was used
    assert tr.polls - polls_before <= 1


def test_failed_parse_decided_before_a_restart_gets_its_one_retry_after_it(data_dir):
    tr = MockTransport(Script(_incident, _good))
    app1 = _app(data_dir, tr, xai_auto_retry_failed_parse=False)  # "old build": answer judged, retry step never ran
    with TestClient(app1) as c1:
        pid = _project(c1)
        first = _send(c1, pid)
        _settle(c1, pid, first["id"], statuses=("failed_parse",))
        store = app1.state.xai.store
        # the API died between failed_parse and the retry decision: no tail recorded
        t = store.get_xai_log(pid, first["id"])
        failure = dict(t["result"]["failure"])
        failure.pop("tail", None)
        store.update_xai_log(pid, first["id"], result=dict(t["result"], failure=failure))
    assert len(tr.calls) == 1
    app2 = _app(data_dir, tr)
    with TestClient(app2) as c2:
        end = time.monotonic() + 20
        while time.monotonic() < end and not any(r["status"] == "sent" for r in _rows(app2, pid)):
            time.sleep(0.02)
        assert len(tr.calls) == 2
        time.sleep(0.3)
        assert len(tr.calls) == 2


def test_resume_never_creates_a_second_retry(data_dir):
    tr = MockTransport(Script(_incident))
    app1 = _app(data_dir, tr)
    with TestClient(app1) as c1:
        pid = _project(c1)
        first = _send(c1, pid)
        _settle(c1, pid, first["id"], statuses=("failed_parse",))
        _wait(c1, [r for r in _rows(app1, pid) if r["id"] != first["id"]][0]["id"], ("failed_parse",))
    assert len(tr.calls) == 2
    app2 = _app(data_dir, tr)
    with TestClient(app2) as c2:
        time.sleep(0.4)
        assert len(tr.calls) == 2 and len(_rows(app2, pid)) == 2


# ---------------------------------------------------------------- 6. polling that can never end

def test_polling_stops_on_a_status_that_can_never_become_an_answer(data_dir):
    tr = MockTransport(deterministic_markup_handler)
    tr.poll_status = 400
    app = _app(data_dir, tr)
    with TestClient(app) as c:
        pid = _project(c)
        t = _settle(c, pid, _send(c, pid)["id"], statuses=("transport_error_unknown",))
        assert t["spend_state"] == "possible" and "HTTP 400" in t["error"]
        assert tr.polls == xai_service.POLL_ODD_STATUS_LIMIT
        time.sleep(0.2)
        assert tr.polls == xai_service.POLL_ODD_STATUS_LIMIT
        assert (Path(data_dir) / "projects" / pid / "xai" / t["id"] / "poll_last.json").is_file()


def test_202_keeps_polling_for_free(data_dir):
    tr = MockTransport(deterministic_markup_handler, ready_after_polls=12)
    app = _app(data_dir, tr)
    with TestClient(app) as c:
        pid = _project(c)
        assert _settle(c, pid, _send(c, pid)["id"])["status"] == "sent"
        assert len(tr.calls) == 1 and tr.polls == 13
