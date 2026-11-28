"""pc-run-fixes-9: every xAI call is a persisted ticket (SPEC xai_timeout §3, criteria 1-12)
plus the xAI part of fixes-10 (J1-J3). Mock transports only — no network (conftest guards
*.x.ai and forces LOCALPLAYTTS_XAI_TRANSPORT=mock)."""
from __future__ import annotations

import json
import re
import socket
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from localplaytts.api.app import create_app
from localplaytts.paid.journal import ACTIVE
from localplaytts.tts import runpod_guard
from localplaytts.tts.mock import MockTTS
from localplaytts.xai import service as xai_service
from localplaytts.xai.mock import deterministic_markup_handler
from localplaytts.xai.transport import (
    STREAM_TIMEOUTS, SUBMIT_TIMEOUTS, HttpxTransport, MockTransport, StreamGapTimeout, consume_sse,
)
from tests.conftest import RU_HEADERS, api_detail

ROOT = Path(__file__).resolve().parents[1]
FAST = {"xai_poll_first_s": 0, "xai_poll_initial_s": 0.01, "xai_poll_max_s": 0.03}


def _app(data_dir, transport, autostart=True, **settings):
    base = {"tts_backend": "mock", "xai_confirm_threshold_usd": 100, "xai_confirm_threshold_tokens": 10 ** 9}
    base.update(FAST)
    base.update(settings)
    return create_app(data_dir=data_dir, settings_override=base, xai_transport=transport,
                      tts_backend=MockTTS(), xai_worker_autostart=autostart)


def _project(c, n=4):
    pid = c.post("/api/v1/projects", json={"name": "pc9"}).json()["id"]
    text = "Сцена 1\n" + "".join("Анна: Реплика номер %d, сказано тихо.\n" % (i + 1) for i in range(n))
    assert c.post("/api/v1/projects/%s/import" % pid, data={"text": text, "fmt": "txt"}).status_code == 200
    return pid


def _wait(c, tid, statuses, timeout=30.0):
    end = time.monotonic() + timeout
    t = None
    while time.monotonic() < end:
        t = c.get("/api/v1/xai/requests/%s" % tid).json()
        if t["status"] in statuses:
            return t
        time.sleep(0.02)
    raise AssertionError("ticket %s stuck in %s" % (tid, t and t["status"]))


def _send(c, pid, mode="full", **extra):
    body = {"mode": mode, "confirm": True, "scope": "project"}
    body.update(extra)
    r = c.post("/api/v1/projects/%s/xai/requests" % pid, json=body)
    assert r.status_code in (200, 202), r.text
    return r


def _ticket_dir(data_dir, pid, tid):
    return Path(data_dir) / "projects" / pid / "xai" / tid


class FakeClock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


# ---------------------------------------------------------------- 1. no short timeout

def test_1_no_short_timeout_anywhere():
    hits = [str(p) for p in (ROOT / "src/localplaytts/xai").rglob("*.py") if "timeout=120" in p.read_text(encoding="utf-8")]
    assert hits == []
    assert SUBMIT_TIMEOUTS["read"] >= 600 and STREAM_TIMEOUTS["read"] >= 600

    class Client:  # records the per-call timeouts; never opens a socket
        def __init__(self):
            self.timeouts = []

        def post(self, url, headers=None, json=None, timeout=None):
            self.timeouts.append(timeout)
            return httpx.Response(200, json={"request_id": "r1"})

    cl = Client()
    tr = HttpxTransport(cl)
    assert tr.submit_deferred("http://127.0.0.1:9/v1/chat/completions", {}, {"model": "m"}) == "r1"
    assert tr.post_chat("http://127.0.0.1:9/v1/chat/completions", {}, {"model": "m"}).status_code == 200
    for t in cl.timeouts:
        assert t.read is None or t.read >= 600


# ---------------------------------------------------------------- 2. handler returns at once

def test_2_confirm_returns_ticket_in_under_a_second_while_xai_takes_ten_minutes(data_dir):
    clock = FakeClock()
    tr = MockTransport(deterministic_markup_handler, delay_s=600, clock=clock)
    app = _app(data_dir, tr)
    with TestClient(app) as c:
        pid = _project(c)
        t0 = time.monotonic()
        r = _send(c, pid)
        took = time.monotonic() - t0
        assert took < 1.0, took
        assert r.status_code == 202
        t = r.json()
        assert t["id"] and t["status"] in ACTIVE and t["active"] is True
        t = _wait(c, t["id"], ("waiting",))
        assert t["xai_request_id"] and t["status_text"].startswith("The xAI reply is still being prepared")
        clock.t = 601  # ten minutes later the answer is there
        t = _wait(c, t["id"], ("sent",))
        assert len(tr.calls) == 1


# ---------------------------------------------------------------- 3. deferred flow

def test_3_deferred_flow_raw_before_parse_usage_recorded(data_dir):
    tr = MockTransport(deterministic_markup_handler, ready_after_polls=3)
    app = _app(data_dir, tr)
    svc = app.state.xai
    seen = {}
    real = svc._build_diff

    def spy(project_id, selection, parsed, **kw):
        tid = [t for t in app.state.xai.store.list_xai_tickets(project_id) if t["status"] == "received"][0]["id"]
        seen["raw_before_parse"] = (_ticket_dir(data_dir, project_id, tid) / "raw.json").is_file()
        return real(project_id, selection, parsed, **kw)

    svc._build_diff = spy
    with TestClient(app) as c:
        pid = _project(c)
        tid = _send(c, pid).json()["id"]
        t = _wait(c, tid, ("sent", "parse_error", "error"))
        assert t["status"] == "sent"
        assert seen["raw_before_parse"] is True
        assert tr.calls[0]["json"]["messages"][1]["content"]
        assert "authorization" not in json.dumps(tr.calls[0]).lower()
        assert tr.polls == 4                      # 202 ×3, then 200
        d = _ticket_dir(data_dir, pid, tid)
        assert (d / "raw.json").is_file() and (d / "request.json").is_file()
        assert "Authorization" not in (d / "request.json").read_text(encoding="utf-8")
        assert t["prompt_tokens"] == 80 and t["actual_cost"] > 0 and t["usage_json"]["total_tokens"] == 120
        assert t["xai_request_id"] and t["transport"] == "deferred" and t["poll_count"] >= 4
        assert c.get("/api/v1/projects/%s/xai/usage" % pid).json()["project"]["tokens"] == 120


# ---------------------------------------------------------------- 4. restart resume

def test_4_restart_resumes_polling_with_stored_request_id_one_post(data_dir):
    tr = MockTransport(deterministic_markup_handler, ready_after_polls=10 ** 9)
    app1 = _app(data_dir, tr)
    with TestClient(app1) as c1:
        pid = _project(c1)
        tid = _send(c1, pid).json()["id"]
        t = _wait(c1, tid, ("waiting",))
        rid = t["xai_request_id"]
        assert rid
        app1.state.xai_worker.stop()            # the API dies after `submitted`
    assert len(tr.calls) == 1
    tr.ready_after_polls = 0                    # meanwhile xAI finished
    app2 = _app(data_dir, tr)                   # "restart" on the same data dir
    with TestClient(app2) as c2:
        t = _wait(c2, tid, ("sent",))
    assert t["xai_request_id"] == rid
    assert len(tr.calls) == 1                   # exactly one paid POST
    assert (_ticket_dir(data_dir, pid, tid) / "raw.json").is_file()
    assert t["prompt_tokens"] == 80


def test_4b_restart_during_sending_without_id_is_unknown_never_resent(data_dir):
    tr = MockTransport(deterministic_markup_handler)
    app1 = _app(data_dir, tr, autostart=False, xai_confirm_threshold_usd=1e-6)
    with TestClient(app1) as c1:
        pid = _project(c1)
        r = c1.post("/api/v1/projects/%s/xai/requests" % pid, json={"scope": "project", "mode": "full", "confirm": False})
        assert r.status_code == 409
        tid = r.json()["request"]["id"]
        app1.state.xai.store.update_xai_log(pid, tid, status="sending", confirmed=True)  # died mid-POST
    app2 = _app(data_dir, tr)
    with TestClient(app2) as c2:
        t = _wait(c2, tid, ("transport_error_unknown",))
        assert "may have been accepted and billed" in t["error"]
        assert t["possibly_spent_usd"] > 0
    assert tr.calls == []


# ---------------------------------------------------------------- 5. network errors while polling

def test_5_read_errors_while_polling_are_not_failures(data_dir):
    tr = MockTransport(deterministic_markup_handler, fail_polls=5)
    app = _app(data_dir, tr)
    with TestClient(app) as c:
        pid = _project(c)
        tid = _send(c, pid).json()["id"]
        t = _wait(c, tid, ("sent", "error", "transport_error_unknown"))
    assert t["status"] == "sent"
    assert len(tr.calls) == 1 and tr.polls == 6


# ---------------------------------------------------------------- 6. parse error → reparse, free

def test_6_parse_error_keeps_raw_and_reparse_is_free(data_dir, monkeypatch):
    def handler(url, headers, body):
        good = deterministic_markup_handler(url, headers, body)
        good["choices"][0]["message"]["content"] = "Вот разметка:\n" + good["choices"][0]["message"]["content"].replace("{", "{{", 1)
        return good

    tr = MockTransport(handler)
    # an unparsable answer is `failed_parse` (xai-degen-fix); the free reparse still works.
    # The automatic paid retry is off here so this stays a one-call scenario.
    app = _app(data_dir, tr, xai_auto_retry_failed_parse=False)
    with TestClient(app) as c:
        pid = _project(c)
        tid = _send(c, pid).json()["id"]
        t = _wait(c, tid, ("failed_parse", "sent"))
        assert t["status"] == "failed_parse"
        assert (_ticket_dir(data_dir, pid, tid) / "raw.json").is_file()
        assert t["prompt_tokens"] == 80 and t["actual_cost"] > 0      # paid → counted anyway
        calls, polls = len(tr.calls), tr.polls
        real = xai_service._try_parse_json
        monkeypatch.setattr(xai_service, "_try_parse_json", lambda s: real(s.replace("{{", "{", 1)))  # the parser fix
        r = c.post("/api/v1/xai/requests/%s/reparse" % tid)
        assert r.status_code == 200, r.text
        assert r.json()["status"] == "sent" and r.json()["result"]["diff"]
        assert (len(tr.calls), tr.polls) == (calls, polls)               # zero HTTP calls
        usage = c.get("/api/v1/projects/%s/xai/usage" % pid).json()
        assert usage["project"]["tokens"] == 120                         # not counted twice


# ---------------------------------------------------------------- 7. sending failure → unknown, no resend

def test_7_send_failure_unknown_no_resend_retry_needs_confirmation(data_dir):
    state = {"fail": True}

    def handler(url, headers, body):
        if state["fail"]:
            raise httpx.ConnectError("connection reset by peer")
        return deterministic_markup_handler(url, headers, body)

    tr = MockTransport(handler)
    app = _app(data_dir, tr)
    with TestClient(app) as c:
        pid = _project(c)
        tid = _send(c, pid).json()["id"]
        t = _wait(c, tid, ("transport_error_unknown",))
        assert "The connection to xAI dropped" in t["error"] and t["xai_request_id"] is None
        time.sleep(0.3)
        assert len(tr.calls) == 1                                          # never resent by itself
        chk = c.post("/api/v1/xai/requests/%s/check" % tid).json()
        assert chk["console_url"].startswith("https://console.x.ai")       # no id → console
        r = c.post("/api/v1/xai/requests/%s/retry" % tid, json={})
        assert r.status_code == 409, r.text                                # a fresh price confirmation
        new = r.json()["request"]
        assert new["attempt"] == 2 and new["retry_of"] == tid and new["status"] == "pending_confirm"
        assert len(tr.calls) == 1
        state["fail"] = False
        ok = c.post("/api/v1/xai/requests/%s/confirm" % new["id"])
        assert ok.status_code in (200, 202)
        assert _wait(c, new["id"], ("sent",))["attempt"] == 2
        assert len(tr.calls) == 2


# ---------------------------------------------------------------- 8. SSE fallback

def test_8_stream_gap_of_700s_is_fine_and_chunks_are_appended(tmp_path):
    clock = FakeClock()

    def lines():
        yield 'data: {"id":"s1","choices":[{"delta":{"content":"{\\"lines\\": "}}]}'
        clock.t += 700                      # 700 s of silence while xAI thinks
        yield 'data: {"id":"s1","choices":[{"delta":{"content":"[]}"}}]}'
        yield 'data: {"id":"s1","choices":[],"usage":{"prompt_tokens":5,"completion_tokens":3,"total_tokens":8}}'
        yield "data: [DONE]"

    beats = []
    out = consume_sse(lines(), tmp_path / "raw.stream.jsonl", heartbeat=lambda: beats.append(1), clock=clock)
    assert out["choices"][0]["message"]["content"] == '{"lines": []}' and out["usage"]["total_tokens"] == 8
    assert len((tmp_path / "raw.stream.jsonl").read_text(encoding="utf-8").splitlines()) == 4 and len(beats) == 4

    def gap():
        yield 'data: {"choices":[{"delta":{"content":"x"}}]}'
        clock.t += 950
        yield 'data: {"choices":[{"delta":{"content":"y"}}]}'

    with pytest.raises(StreamGapTimeout):
        consume_sse(gap(), tmp_path / "b.jsonl", clock=clock)


def test_8b_stream_mode_end_to_end(data_dir):
    tr = MockTransport(deterministic_markup_handler)
    app = _app(data_dir, tr, xai_transport_mode="stream")
    with TestClient(app) as c:
        pid = _project(c)
        tid = _send(c, pid).json()["id"]
        t = _wait(c, tid, ("sent", "parse_error", "error", "transport_error_unknown"))
    assert t["status"] == "sent" and t["transport"] == "stream"
    d = _ticket_dir(data_dir, pid, tid)
    assert (d / "raw.stream.jsonl").is_file() and (d / "raw.json").is_file()
    assert t["prompt_tokens"] == 80


# ---------------------------------------------------------------- 9. chunking

def test_9_950_lines_12_chunks_failure_of_5_keeps_the_others(data_dir):
    n = {"calls": 0}

    def handler(url, headers, body):
        n["calls"] += 1
        if n["calls"] == 5:
            return {"_status": 500, "error": "upstream overloaded"}
        return deterministic_markup_handler(url, headers, body)

    tr = MockTransport(handler)
    app = _app(data_dir, tr)
    with TestClient(app) as c:
        pid = _project(c, 950)
        est = c.post("/api/v1/projects/%s/xai/estimate" % pid, json={"scope": "project", "mode": "full"}).json()
        assert est["chunks"] == 12 and len(est["chunk_estimates"]) == 12
        assert abs(est["est_cost_usd"] - sum(x["est_cost_usd"] for x in est["chunk_estimates"])) < 1e-6
        assert est["est_wait_s"] > 0
        tid = _send(c, pid).json()["id"]
        t = _wait(c, tid, ("sent", "partial", "error"), timeout=120)
        assert t["status"] == "partial"
        assert t["chunk_total"] == 12 and t["chunks_done"] == 11 and t["chunks_failed"] == 1
        assert "done 11 of 12" in t["status_text"]
        kids = app.state.xai.store.xai_children(pid, tid)
        assert [k["chunk_index"] for k in kids] == list(range(1, 13))
        assert all(len(k["selection"]["ids"]) <= 80 for k in kids)
        assert [k["status"] for k in kids].count("sent") == 11 and kids[4]["status"] == "error"
        assert len(t["result"]["diff"]) == 950 - len(kids[4]["selection"]["ids"])
        acc = c.post("/api/v1/xai/requests/%s/accept" % tid, json={"scope": "project", "mode": "all"})   # diff/accept on parsed chunks
        assert acc.status_code == 200 and len(acc.json()["result"]["applied_line_ids"]) == 950 - 80
        assert len(tr.calls) == 12
        session = c.get("/api/v1/xai/session?project_id=%s" % pid).json()
        # the parent is not counted twice: the session sum = the children (chunk 5: estimate)
        kids = app.state.xai.store.xai_children(pid, tid)
        want = sum(float(k["actual_cost"]) if k.get("actual_cost") is not None else float(k.get("estimated_cost") or 0) for k in kids)
        assert session["session_spent_usd"] == pytest.approx(want, rel=1e-3)


# ---------------------------------------------------------------- 10. auto-expand

def _sparse(url, headers, body):
    out = deterministic_markup_handler(url, headers, body)
    content = json.loads(out["choices"][0]["message"]["content"])
    for ln in content["lines"]:
        ln["marked_text"] = ln["original_text"]          # nothing marked → coverage warning
    out["choices"][0]["message"]["content"] = json.dumps(content, ensure_ascii=False)
    return out


def test_10_auto_expand_needs_its_own_confirmation_and_never_retries(data_dir):
    modes = []

    def handler(url, headers, body):
        modes.append("expand" if "auto-expand" in body["messages"][0]["content"] else "full")
        return _sparse(url, headers, body)

    tr = MockTransport(handler)
    app = _app(data_dir, tr, xai_full_auto_expand=True, xai_confirm_threshold_usd=1e-6)
    with TestClient(app) as c:
        pid = _project(c, 6)
        r = c.post("/api/v1/projects/%s/xai/requests" % pid, json={"scope": "project", "mode": "full", "confirm": True})
        tid = r.json()["id"]
        t = _wait(c, tid, ("sent",))
        time.sleep(0.3)
        assert modes == ["full"]
        exp_id = t["result"]["expand_pending_id"]
        exp = c.get("/api/v1/xai/requests/%s" % exp_id).json()
        assert exp["status"] == "pending_confirm" and exp["kind"] == "auto_expand"

    modes2 = []

    def failing(url, headers, body):
        if "auto-expand" in body["messages"][0]["content"]:
            modes2.append("expand")
            raise httpx.ReadError("dropped")
        modes2.append("full")
        return _sparse(url, headers, body)

    tr2 = MockTransport(failing)
    app2 = _app(data_dir, tr2, xai_full_auto_expand=True)
    with TestClient(app2) as c:
        pid = _project(c, 6)
        tid = _send(c, pid).json()["id"]
        t = _wait(c, tid, ("sent",))
        time.sleep(0.3)
    assert modes2 == ["full", "expand"]                  # one expand attempt, never retried


# ---------------------------------------------------------------- 12. guard

@pytest.mark.runpod_guard_probe
def test_12_xai_hosts_are_blocked_for_any_client():
    assert runpod_guard.xai_offline()
    with pytest.raises(OSError):
        socket.getaddrinfo("api.x.ai", 443)
    with pytest.raises(OSError):
        HttpxTransport(httpx.Client()).submit_deferred("https://api.x.ai/v1/chat/completions", {}, {})
    assert any("x.ai" in a for a in runpod_guard.xai_attempts)


# ---------------------------------------------------------------- fixes-10 J

def test_J1_unknown_outcome_counts_as_possibly_spent_and_blocks_the_limit(data_dir):
    def handler(url, headers, body):
        raise httpx.ReadError("dropped before request_id")

    tr = MockTransport(handler)
    app = _app(data_dir, tr)
    with TestClient(app) as c:
        pid = _project(c)
        tid = _send(c, pid).json()["id"]
        t = _wait(c, tid, ("transport_error_unknown",))
        usage = c.get("/api/v1/projects/%s/xai/usage" % pid).json()
        assert usage["possibly_spent_usd"] == pytest.approx(t["estimated_cost"])
        assert usage["possibly_spent_daily_usd"] == pytest.approx(t["estimated_cost"])
        c.patch("/api/v1/settings", json={"xai_daily_limit_usd": t["estimated_cost"] * 1.5})
        r = c.post("/api/v1/projects/%s/xai/requests" % pid, json={"scope": "project", "mode": "emotion", "confirm": True}, headers=RU_HEADERS)
        assert r.status_code == 402 and "возможно потрачено" in api_detail(r)
        assert len(tr.calls) == 1
        s = c.post("/api/v1/xai/requests/%s/settle" % tid, json={"charged_usd": 0}).json()
        assert s["spend_state"] == "settled" and s["possibly_spent_usd"] == 0
        assert c.get("/api/v1/projects/%s/xai/usage" % pid).json()["possibly_spent_usd"] == 0


def test_J2_two_parallel_confirms_one_post_and_in_flight_409(data_dir):
    clock = FakeClock()
    tr = MockTransport(deterministic_markup_handler, delay_s=10 ** 6, clock=clock)
    app = _app(data_dir, tr, xai_confirm_threshold_usd=1e-6)
    with TestClient(app) as c:
        pid = _project(c)
        r = c.post("/api/v1/projects/%s/xai/requests" % pid, json={"scope": "project", "mode": "full", "confirm": False})
        assert r.status_code == 409
        tid = r.json()["request"]["id"]
        barrier = threading.Barrier(2)
        codes = []

        def go():
            barrier.wait()
            codes.append(c.post("/api/v1/xai/requests/%s/confirm" % tid).status_code)

        ths = [threading.Thread(target=go) for _ in range(2)]
        [t.start() for t in ths]
        [t.join() for t in ths]
        assert sorted(codes)[0] in (200, 202)
        _wait(c, tid, ("waiting",))
        again = c.post("/api/v1/projects/%s/xai/requests" % pid, json={"scope": "project", "mode": "full", "confirm": True})
        assert again.status_code == 409 and again.json()["in_flight"]["id"] == tid
        time.sleep(0.2)
        assert len(tr.calls) == 1
        app.state.xai_worker.stop()


class HtmlTransport(MockTransport):
    def poll_deferred(self, url, headers, raw_path):
        from localplaytts.paid.journal import atomic_write_chunks
        self.polls += 1
        atomic_write_chunks(Path(raw_path), [b"<html><body>502 Bad Gateway</body></html>"])
        return 200


def test_J3_html_body_is_saved_and_becomes_failed_parse(data_dir):
    tr = HtmlTransport(deterministic_markup_handler)
    app = _app(data_dir, tr)
    with TestClient(app) as c:
        pid = _project(c)
        tid = _send(c, pid).json()["id"]
        t = _wait(c, tid, ("failed_parse", "parse_error", "sent", "estimated"))
    assert t["status"] == "failed_parse"
    assert len(tr.calls) == 1  # no usage record in the body → outcome unknown → no blind second charge
    raw = _ticket_dir(data_dir, pid, tid) / "raw.json"
    assert raw.read_text(encoding="utf-8").startswith("<html>")
    assert t["spend_state"] == "possible" and t["possibly_spent_usd"] > 0


def test_J4_diff_crash_after_usage_then_reparse_without_network(data_dir, monkeypatch):
    tr = MockTransport(deterministic_markup_handler)
    app = _app(data_dir, tr)

    def boom(*a, **k):
        raise RuntimeError("diff exploded")

    monkeypatch.setattr(xai_service.XAIService, "_build_diff", boom)
    with TestClient(app) as c:
        pid = _project(c)
        tid = _send(c, pid).json()["id"]
        t = _wait(c, tid, ("parse_error", "sent"))
        assert t["status"] == "parse_error" and "diff exploded" in t["error"]
        assert t["prompt_tokens"] == 80 and t["actual_cost"] > 0
        monkeypatch.undo()
        calls, polls = len(tr.calls), tr.polls
        r = c.post("/api/v1/xai/requests/%s/reparse" % tid).json()
        assert r["status"] == "sent" and (len(tr.calls), tr.polls) == (calls, polls)


def test_expired_after_24h_counts_as_possibly_spent(data_dir):
    tr = MockTransport(deterministic_markup_handler, ready_after_polls=10 ** 9)
    app = _app(data_dir, tr)
    with TestClient(app) as c:
        pid = _project(c)
        tid = _send(c, pid).json()["id"]
        _wait(c, tid, ("waiting",))
        app.state.xai.clock = lambda: datetime.now(timezone.utc) + timedelta(hours=25)
        t = _wait(c, tid, ("expired",))
        assert t["possibly_spent_usd"] > 0 and len(tr.calls) == 1


def test_active_tickets_listed_for_the_ui(data_dir):
    clock = FakeClock()
    tr = MockTransport(deterministic_markup_handler, delay_s=10 ** 6, clock=clock)
    app = _app(data_dir, tr)
    with TestClient(app) as c:
        pid = _project(c)
        tid = _send(c, pid).json()["id"]
        _wait(c, tid, ("waiting",))
        act = c.get("/api/v1/projects/%s/xai/tickets?active=1" % pid).json()
        assert [x["id"] for x in act] == [tid] and act[0]["elapsed_s"] is not None
        app.state.xai_worker.stop()


def test_unmarked_lines_are_sent_once(data_dir):
    tr = MockTransport(deterministic_markup_handler)
    app = _app(data_dir, tr)
    with TestClient(app) as c:
        pid = _project(c)
        tid = _send(c, pid).json()["id"]
        _wait(c, tid, ("sent",))
    payload = json.loads(tr.calls[0]["json"]["messages"][1]["content"])
    assert all("marked_text" not in ln for ln in payload["lines"])
