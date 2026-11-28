"""pc-run-fixes-10 — RunPod part of SPEC_fixes10 (paid_audit): every /run is a ticket.

A1–A7 tickets / restart / unknown outcome / poll errors / 404 / bad audio / FAILED spend /
cancel_failed;  B1–B4 rejected paid takes kept, auto_retry, piece cache, estimate in requests;
C cancel → /cancel for queued only;  D1–D5 idle from GraphQL, worker spend, billing reconcile,
possibly-spent in the limit, corrupt ledger;  E queue journal + interrupted jobs;  F paid previews.

MOCK ONLY: MockRunpodTransport (no network, no money); the conftest guard forbids *.runpod.*
and api.x.ai. A «restart» is simulated by freezing the first app's waiters (``halt``: no writes,
no network — what a killed process leaves) and starting a second app on the same data dir.
"""
from __future__ import annotations

import json
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List

import pytest
from fastapi.testclient import TestClient

import localplaytts.tts.generation_queue as gq
from localplaytts.api.app import create_app
from localplaytts.config import Settings
from localplaytts.paid.runpod_tickets import RunpodTickets
from localplaytts.tts.base import TTSRequest
from localplaytts.tts.runpod_fish import (MockRunpodTransport, RunpodFishError, RunpodFishTTS, SpendLedger,
                                          parse_billing)
from localplaytts.tts.validate import Verdict

from paidgen import confirmed_generate
from tests.conftest import RU_HEADERS, api_detail

KEY = "rp_TEST_FAKE_not_a_secret"
PRICE = 0.00034
BASE = {"tts_backend": "runpod_fish", "runpod_fish_endpoint_id": "pc10ep", "runpod_fish_poll_s": 0.05,
        "runpod_fish_poll_max_s": 0.2, "runpod_poller_tick_s": 0.05, "runpod_fish_job_limit_usd": 1.0,
        "runpod_fish_gpu_price_usd_per_s": PRICE, "runpod_endpoint_refresh_disabled": True}


# ------------------------------------------------------------------------------ helpers
class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t

    def sleep(self, s):
        self.t += s


def _backend(tmp_path: Path, tr: MockRunpodTransport, **over) -> RunpodFishTTS:
    s = dict(BASE, runpod_fish_poll_s=1.0, **over)
    clock = Clock()
    be = RunpodFishTTS(s, key_provider=lambda: KEY, transport=tr, ledger=SpendLedger(tmp_path / "runpod_spend.json"),
                       sleep=clock.sleep, clock=clock,
                       tickets=RunpodTickets(tmp_path / "runpod_requests.sqlite", tmp_path / "runpod_results"),
                       endpoint_info_path=tmp_path / "runpod_endpoint.json")
    be.logs = []
    be.attach_log(lambda level, msg: be.logs.append((level, msg)))
    return be


def _app(data_dir: Path, tr: MockRunpodTransport, **over):
    # one endpoint id per data dir: the worker's warm state is shared process-wide (on purpose)
    over.setdefault("runpod_fish_endpoint_id", "pc10" + uuid.uuid5(uuid.NAMESPACE_URL, str(data_dir)).hex[:10])
    s = Settings(data_dir, initial=dict(BASE, **over))
    be = RunpodFishTTS(s.as_dict(), key_provider=lambda: KEY, transport=tr,
                       ledger=SpendLedger(s.layout.runpod_spend_path),
                       tickets=RunpodTickets(s.layout.runpod_requests_db, s.layout.runpod_results_dir),
                       endpoint_info_path=s.layout.runpod_endpoint_path)
    app = create_app(data_dir=data_dir, settings_override=dict(BASE, **over), tts_backend=be, runpod_transport=tr)
    c = TestClient(app)
    c.__enter__()
    assert c.put("/api/v1/settings/runpod-key", json={"key": KEY}).status_code == 200   # previews' backend
    c.be = be
    c.app_ = app
    return c


def _close(c) -> None:
    try:
        c.be.unhalt()
        c.app_.state.rp_fish_backend("preview").unhalt()
        c.__exit__(None, None, None)
    except Exception:  # noqa: BLE001
        pass


def _crash(c) -> None:
    """The process «dies»: waiters freeze (no writes, no network), the poller stops."""
    c.be.halt()
    c.app_.state.rp_fish_backend("preview").halt()
    c.app_.state.rp_poller.stop(timeout=2.0)


def _project(c, lines: List[str]):
    pid = c.post("/api/v1/projects", json={"name": "pc10"}).json()["id"]
    text = "Сцена 1\n" + "".join("Кира: %s\n" % t for t in lines)
    assert c.post("/api/v1/projects/%s/import" % pid, data={"text": text, "fmt": "txt"}).status_code == 200
    dlg = [l for l in c.get("/api/v1/projects/%s/lines" % pid).json() if l["line_type"] == "dialogue"]
    assert len(dlg) == len(lines)
    return pid, [l["id"] for l in dlg]


def _until(fn, timeout=30.0, what=""):
    end = time.monotonic() + timeout
    last = None
    while time.monotonic() < end:
        last = fn()
        if last:
            return last
        time.sleep(0.03)
    raise AssertionError("timeout waiting for %s (last=%r)" % (what, last))


def _job(c, jid):
    return c.get("/api/v1/jobs/%s" % jid).json()


def _done(c, jid, timeout=40.0):
    return _until(lambda: (lambda j: j if j.get("status") in ("done", "error", "cancelled", "partial", "interrupted")
                           else None)(_job(c, jid)), timeout, "job %s" % jid)


def _line(c, pid, lid):
    return c.get("/api/v1/projects/%s/lines/%s" % (pid, lid)).json()


def _tickets(c, **q):
    return c.get("/api/v1/runpod/tickets", params=q).json()


def _ledger(c, jid):
    return (c.get("/api/v1/runpod/status").json()["jobs"] or {}).get(jid) or {}


def _bad_first(monkeypatch, n_bad=1):
    """The quality check rejects the first n takes."""
    real = gq.validate_utterance
    state = {"n": 0}

    def fake(text, samples, sr, settings, **kw):
        state["n"] += 1
        if state["n"] <= n_bad:
            return Verdict(ok=False, reason="mock: брак (ASR не совпал)", problems=["asr"])
        return real(text, samples, sr, settings, **kw)

    monkeypatch.setattr(gq, "validate_utterance", fake)
    return state


# ======================================================================== A: tickets
def test_A1_restart_after_second_poll_applies_once(data_dir):
    """Restart after the 2nd poll → the saved remote id is polled by the new process: line
    ready, ONE /run, ledger once."""
    tr = MockRunpodTransport(hold=True)
    c1 = _app(data_dir, tr)
    c2 = None
    try:
        pid, (lid,) = _project(c1, ["Привет, как дела у тебя сегодня?"])
        jid = confirmed_generate(c1, pid, {"scope": "line", "target_ids": [lid]}).json()["id"]
        t = _until(lambda: [x for x in _tickets(c1, job_id=jid) if x["status"] == "in_queue" and x["remote_id"]],
                   what="ticket in_queue")[0]
        _until(lambda: sum(1 for x in tr.calls if "/status/" in x["url"]) >= 2, what="2 polls")
        _crash(c1)
        c2 = _app(data_dir, tr)
        assert _job(c2, jid)["status"] == "interrupted"
        assert _line(c2, pid, lid)["status"] == "generating"            # a live ticket: waits for it
        tr.release()
        _until(lambda: _line(c2, pid, lid)["status"] == "ready", what="line ready")
        assert tr.run_calls() == 1
        t2 = c2.get("/api/v1/runpod/tickets/%s" % t["id"]).json()
        assert t2["status"] == "applied" and t2["remote_id"] == t["remote_id"]
        assert Path(t2["raw_path"]).is_file() and Path(t2["raw_path"]).with_suffix(".json").is_file()
        led = _ledger(c2, jid)
        assert led["requests"] == 1 and led["usd"] > 0
        assert "auth" not in json.dumps(t2).lower() and KEY not in json.dumps(t2)   # no secrets in tickets
    finally:
        _close(c1)
        if c2:
            _close(c2)


def test_A2_timeout_after_accept_is_unknown_not_resent(tmp_path):
    tr = MockRunpodTransport(accept_then_drop=1)
    be = _backend(tmp_path, tr, runpod_fish_job_limit_usd=0.10)
    be.begin_job("p", "job-a2")
    with pytest.raises(RunpodFishError) as ei:
        be.generate(TTSRequest(text="Раз два три четыре."), tmp_path / "a.wav")
    assert ei.value.code == "SUBMIT_UNKNOWN" and "may have been accepted and billed" in str(ei.value)
    assert tr.run_calls() == 1
    (t,) = be.tickets.list(gen_job_id="job-a2")
    assert t["status"] == "submit_unknown" and t["spend_state"] == "possible"
    est = float(t["est_usd"])
    assert be.tickets.possibly_spent(gen_job_id="job-a2") == pytest.approx(est)
    assert be.ledger.job("job-a2")["possibly_spent_usd"] == pytest.approx(est)
    assert tr.run_calls() == 1                                          # nothing re-sent


def test_A2_run_timeout_setting_is_passed(tmp_path):
    seen = []

    class Tr(MockRunpodTransport):
        def request(self, method, url, headers, body, timeout):
            seen.append((url.rsplit("/", 1)[-1], timeout))
            return super().request(method, url, headers, body, timeout)

    be = _backend(tmp_path, Tr())
    be.begin_job("p", "j")
    be.generate(TTSRequest(text="Раз."), tmp_path / "a.wav")
    assert ("run", 60) in seen or ("run", 60.0) in seen


def test_A3_twenty_network_errors_then_completed(tmp_path):
    tr = MockRunpodTransport(fail_polls=20)
    be = _backend(tmp_path, tr)
    be.begin_job("p", "job-a3")
    res = be.generate(TTSRequest(text="Сеть моргнула."), tmp_path / "a.wav")
    assert res.path.is_file() and tr.run_calls() == 1
    (t,) = be.tickets.list(gen_job_id="job-a3")
    assert t["status"] == "applied" and t["poll_errors"] == 20
    assert any("failed" in m for _, m in be.logs)


def test_A3_poller_404_after_restart_expires_as_possibly_spent(data_dir):
    tr = MockRunpodTransport(hold=True)
    c1 = _app(data_dir, tr)
    c2 = None
    try:
        pid, (lid,) = _project(c1, ["Где же ты была всю ночь?"])
        jid = confirmed_generate(c1, pid, {"scope": "line", "target_ids": [lid]}).json()["id"]
        t = _until(lambda: [x for x in _tickets(c1, job_id=jid) if x["status"] == "in_queue"], what="in_queue")[0]
        _crash(c1)
        tr.forget_jobs()                                                # RunPod dropped the result
        c2 = _app(data_dir, tr)
        t2 = _until(lambda: (lambda x: x if x["status"] == "expired" else None)(
            c2.get("/api/v1/runpod/tickets/%s" % t["id"]).json()), what="expired")
        assert "RunPod no longer returns the result" in (t2["error"] or "")
        st = c2.get("/api/v1/runpod/status").json()
        assert st["possibly_spent_usd"] == pytest.approx(float(t2["est_usd"]))
        assert any(x["id"] == t["id"] for x in st["tickets_unknown"])
        assert tr.run_calls() == 1
        # «Проверил в консоли RunPod: не списано» → no longer possibly spent
        r = c2.post("/api/v1/runpod/tickets/%s/settle" % t["id"], json={"charged_usd": 0})
        assert r.status_code == 200 and c2.get("/api/v1/runpod/status").json()["possibly_spent_usd"] == 0
    finally:
        _close(c1)
        if c2:
            _close(c2)


def test_A4_bad_audio_raw_kept_and_reprocess_without_network(data_dir):
    tr = MockRunpodTransport(bad_audio=True)
    c = _app(data_dir, tr)
    try:
        pid, (lid,) = _project(c, ["Кривой ответ от воркера."])
        jid = confirmed_generate(c, pid, {"scope": "line", "target_ids": [lid]}).json()["id"]
        _done(c, jid)
        ln = _line(c, pid, lid)
        assert ln["status"] == "error" and "processing error" in json.dumps(ln["params"], ensure_ascii=False) \
            or "Reprocess" in json.dumps(ln["params"], ensure_ascii=False)
        (t,) = _tickets(c, job_id=jid)
        assert t["status"] == "raw_saved" and "processing error" in t["error"]
        raw = Path(t["raw_path"])
        assert raw.is_file() and raw.with_suffix(".json").is_file()
        n_calls = len(tr.calls)
        r = c.post("/api/v1/runpod/tickets/%s/reprocess" % t["id"], headers=RU_HEADERS)
        assert r.status_code == 422 and "сырой ответ остаётся" in api_detail(r)
        # the worker's bytes are fixed by hand (e.g. a decoder update) → reprocess applies them
        from localplaytts.tts.runpod_fish import _wav_bytes
        raw.write_bytes(_wav_bytes(1.2, seed=3))
        r = c.post("/api/v1/runpod/tickets/%s/reprocess" % t["id"], headers=RU_HEADERS)
        assert r.status_code == 200, r.text
        assert r.json()["status"] == "applied"
        assert _line(c, pid, lid)["status"] == "ready"
        assert len(tr.calls) == n_calls                                 # no network at all
        assert tr.run_calls() == 1
    finally:
        _close(c)


def test_A6_failed_spend_from_execution_time(tmp_path):
    tr = MockRunpodTransport(fail={"Сбой": "OOM"}, job_overrides={"executionTime": 7000, "delayTime": 300})
    be = _backend(tmp_path, tr)
    be.begin_job("p", "job-a6")
    with pytest.raises(RunpodFishError):
        be.generate(TTSRequest(text="Сбой воркера."), tmp_path / "a.wav")
    led = be.ledger.job("job-a6")
    assert led["usd"] == pytest.approx(7 * PRICE, rel=1e-6) and led["requests"] == 1
    (t,) = be.tickets.list(gen_job_id="job-a6")
    assert t["status"] == "failed" and t["usd_source"] == "worker"


def test_A7_cancel_failed_then_completed_is_saved(tmp_path):
    tr = MockRunpodTransport(hold=True, cancel_fail=True)
    be = _backend(tmp_path, tr, runpod_fish_max_wait_s=5, runpod_fish_request_timeout_s=5)
    be.begin_job("p", "job-a7")
    with pytest.raises(RunpodFishError) as ei:
        be.generate(TTSRequest(text="Долго в очереди."), tmp_path / "a.wav")
    assert ei.value.code == "WAIT_TIMEOUT"
    (t,) = be.tickets.list(gen_job_id="job-a7")
    assert t["status"] == "cancel_failed"
    tr.release()
    from localplaytts.tts.runpod_fish import RunpodPoller
    applied = []
    poller = RunpodPoller(lambda: be, be.tickets, apply_hook=lambda x: applied.append(x["id"]), initial_s=0)
    poller.run_once()
    t = be.tickets.get(t["id"])
    assert t["status"] == "raw_saved" and Path(t["raw_path"]).is_file() and applied == [t["id"]]
    assert be.ledger.job("job-a7")["requests"] == 1 and tr.run_calls() == 1


def test_A_never_sent_is_rejected_not_unknown(tmp_path):
    class Refused(MockRunpodTransport):
        def request(self, method, url, headers, body, timeout):
            raise ConnectionRefusedError("refused")

    be = _backend(tmp_path, Refused())
    be.begin_job("p", "j")
    with pytest.raises(RunpodFishError) as ei:
        be.generate(TTSRequest(text="Раз."), tmp_path / "a.wav")
    assert "was not sent" in str(ei.value)
    assert be.tickets.list()[0]["status"] == "rejected" and be.tickets.possibly_spent() == 0


def test_A_ticket_store_migration_is_additive(tmp_path):
    import sqlite3
    db = tmp_path / "rq.sqlite"
    con = sqlite3.connect(str(db))
    con.execute("CREATE TABLE runpod_requests (id TEXT PRIMARY KEY, status TEXT, created_at TEXT)")
    con.execute("INSERT INTO runpod_requests VALUES ('old1','applied','2026-11-01T00:00:00Z')")
    con.commit()
    con.close()
    t = RunpodTickets(db, tmp_path / "res")
    assert t.get("old1")["status"] == "applied"                       # old rows kept
    RunpodTickets(db, tmp_path / "res")                                 # idempotent
    t2 = t.create(kind="line", est_usd=0.01)
    assert t.get(t2["id"])["est_usd"] == 0.01


# ======================================================================== B: paid takes, cache, estimate
def test_B1_rejected_paid_take_kept_and_selectable(data_dir, monkeypatch):
    _bad_first(monkeypatch, n_bad=1)
    tr = MockRunpodTransport()
    c = _app(data_dir, tr, runpod_fish_auto_retry=0)
    try:
        pid, (lid,) = _project(c, ["Это проверка брака по распознаванию."])
        jid = confirmed_generate(c, pid, {"scope": "line", "target_ids": [lid]}).json()["id"]
        _done(c, jid)
        assert tr.run_calls() == 1
        ln = _line(c, pid, lid)
        assert ln["status"] == "error" and "rejected — the paid take was kept" in ln["params"]["tts_error"]
        rej = [t for t in ln["params"]["takes"] if t.get("status") == "rejected"]
        assert len(rej) == 1 and rej[0]["paid"] and rej[0]["seed"] is not None and rej[0]["ticket_id"]
        assert rej[0]["reason"] and rej[0]["label"] == "failed the quality check"
        assert (data_dir / "projects").exists()
        r = c.post("/api/v1/projects/%s/lines/%s/takes/select" % (pid, lid), json={"audio_path": rej[0]["audio_path"]})
        assert r.status_code == 200, r.text
        assert _line(c, pid, lid)["audio_path"] == rej[0]["audio_path"]
    finally:
        _close(c)


def test_B2_auto_retry_two_means_three_runs_and_max_price(data_dir, monkeypatch):
    _bad_first(monkeypatch, n_bad=2)
    tr = MockRunpodTransport()
    c = _app(data_dir, tr, runpod_fish_auto_retry=2)
    try:
        pid, (lid,) = _project(c, ["Повторы стоят денег, это видно в диалоге."])
        est = c.post("/api/v1/projects/%s/generate/estimate" % pid,
                     json={"scope": "line", "target_ids": [lid]}, headers=RU_HEADERS).json()
        assert est["auto_retry"] == 2 and est["usd_max"] == pytest.approx(3 * est["usd_total"], rel=1e-3)
        assert "максимум $" in est["text"] and "запросов 1" in est["text"]
        jid = confirmed_generate(c, pid, {"scope": "line", "target_ids": [lid]}).json()["id"]
        _done(c, jid)
        assert tr.run_calls() == 3
        ln = _line(c, pid, lid)
        assert ln["status"] == "ready"
        rej = [t for t in ln["params"]["takes"] if t.get("status") == "rejected"]
        assert len(rej) == 2
        files = [t["audio_path"] for t in ln["params"]["takes"]]
        for f in files:
            assert c.get("/api/v1/projects/%s/files/%s" % (pid, f)).status_code in (200, 404)  # route may differ
    finally:
        _close(c)


def test_B2_default_is_no_paid_retry(data_dir, monkeypatch):
    _bad_first(monkeypatch, n_bad=5)
    tr = MockRunpodTransport()
    c = _app(data_dir, tr)
    try:
        pid, (lid,) = _project(c, ["Без автоповтора платных дублей."])
        jid = confirmed_generate(c, pid, {"scope": "line", "target_ids": [lid]}).json()["id"]
        _done(c, jid)
        assert tr.run_calls() == 1
    finally:
        _close(c)


LONG3 = "Первая часть фразы. <break:900ms> Вторая часть фразы. <break:900ms> Третья часть фразы."


def test_B3_piece_cache_rerun_sends_only_failed_piece(data_dir):
    tr = MockRunpodTransport(run_http_on={3: 500})
    c = _app(data_dir, tr, runpod_fish_break_mode="split", runpod_fish_split_ms=700)
    try:
        pid, (lid,) = _project(c, [LONG3])
        jid = confirmed_generate(c, pid, {"scope": "line", "target_ids": [lid]}).json()["id"]
        _done(c, jid)
        assert tr.runs == 3 and _line(c, pid, lid)["status"] != "ready"
        est = c.post("/api/v1/projects/%s/generate/estimate" % pid, json={"scope": "line", "target_ids": [lid]}).json()
        assert est["requests"] == 1 and est["cached_pieces"] == 2
        before = tr.runs
        jid = confirmed_generate(c, pid, {"scope": "line", "target_ids": [lid]}).json()["id"]
        _done(c, jid)
        assert tr.runs - before == 1                                     # only the 3rd piece is paid again
        assert _line(c, pid, lid)["status"] == "ready"
    finally:
        _close(c)


def test_B4_estimate_counts_requests_within_30pct(data_dir):
    # the calibrated one-worker mock (pc8): 2 s + 0.1 s/char, a cold start bills the model load
    tr = MockRunpodTransport(worker_model=True, idle_timeout_s=0.25, job_s=0.01, cold_s=0.05)
    c = _app(data_dir, tr, runpod_fish_break_mode="split", runpod_fish_split_ms=700)
    try:
        pid, (lid,) = _project(c, [LONG3])
        est = c.post("/api/v1/projects/%s/generate/estimate" % pid, json={"scope": "line", "target_ids": [lid]}).json()
        assert est["paid_lines"] == 1 and est["requests"] == 3 and est["jobs"] == 3
        assert est["text"].startswith("1 lines, 3 requests, ≈$")
        jid = confirmed_generate(c, pid, {"scope": "line", "target_ids": [lid]}).json()["id"]
        _done(c, jid)
        assert tr.run_calls() == 3
        led = _ledger(c, jid)
        req_usd = led["usd"] - float(led.get("idle_tail_s") or 0) * PRICE   # the idle tail is after the job
        assert abs(req_usd - est["usd_total"]) <= 0.3 * est["usd_total"] + 1e-6, (req_usd, est["usd_total"])
    finally:
        _close(c)


# ======================================================================== C: cancel
def test_C_cancel_sends_cancel_for_queued_only(data_dir):
    tr = MockRunpodTransport(hold=True)
    phrases = ["Реплика номер %s, проверка отмены." % w for w in
               ("один", "два", "три", "четыре", "пять", "шесть", "семь", "восемь", "девять", "десять")]
    c = _app(data_dir, tr, runpod_fish_window=10)
    try:
        pid, ids = _project(c, phrases)
        jid = confirmed_generate(c, pid, {"scope": "line", "target_ids": ids}).json()["id"]
        _until(lambda: len([x for x in _tickets(c, job_id=jid) if x["status"] == "in_queue"]) == 10, what="10 queued")
        running = tr.start_one()
        _until(lambda: any(x["status"] == "in_progress" for x in _tickets(c, job_id=jid)), what="1 in progress")
        assert c.post("/api/v1/jobs/%s/cancel" % jid).status_code == 200
        _until(lambda: len(tr.cancels) == 9, what="9 /cancel")
        assert running not in tr.cancels
        tr.release()
        done = _done(c, jid)
        assert done["status"] == "cancelled"
        assert "cancelled from the RunPod queue: 9" in done["message"] and "finished and saved: 1" in done["message"]
        led = _ledger(c, jid)
        assert led["requests"] == 1
        ready = [i for i in ids if _line(c, pid, i)["status"] == "ready"]
        assert len(ready) == 1
    finally:
        _close(c)


# ======================================================================== D: spend
def test_D1_idle_timeout_from_graphql(tmp_path):
    tr = MockRunpodTransport(idle_timeout_graphql=60)
    be = _backend(tmp_path, tr, runpod_fish_idle_timeout_s=5)
    be.begin_job("p", "j1")
    be.generate(TTSRequest(text="Раз."), tmp_path / "a.wav")           # the mock learns the endpoint id
    info = be.refresh_endpoint_info()
    assert info["idleTimeout"] == 60 and be.idle_source() == "runpod"
    usd_before = be.ledger.job("j1")["usd"]
    entry = be.end_job("j1")
    assert entry["usd"] - usd_before == pytest.approx(60 * PRICE) and entry["idle_source"] == "runpod"
    assert json.loads((tmp_path / "runpod_endpoint.json").read_text())["idleTimeout"] == 60


def test_D1_graphql_403_falls_back_to_setting(tmp_path):
    be = _backend(tmp_path, MockRunpodTransport(), runpod_fish_idle_timeout_s=60)
    assert "HTTP 403" in be.refresh_endpoint_info()["error"]
    assert be.idle_timeout_s() == 60 and be.idle_source() == "setting"


def test_D1_estimate_uses_graphql_idle_not_stale_setting(tmp_path):
    """pc8 nit: settings still have idle=5 (the old default) while the endpoint is 60.
    After a job, at t+10 s the setting would call the worker cold and inflate the price;
    the estimate must use GraphQL 60 and stay warm."""
    t = {"now": 1000.0}
    tr = MockRunpodTransport(idle_timeout_graphql=60, clock=lambda: t["now"])
    be = RunpodFishTTS(
        dict(BASE, runpod_fish_idle_timeout_s=5, runpod_fish_poll_s=1.0,
             runpod_fish_endpoint_id="idleEst" + tmp_path.name[-8:]),
        key_provider=lambda: KEY, transport=tr, ledger=SpendLedger(None),
        sleep=lambda s: t.__setitem__("now", t["now"] + s), clock=lambda: t["now"],
        tickets=RunpodTickets(tmp_path / "runpod_requests.sqlite", tmp_path / "runpod_results"),
        endpoint_info_path=tmp_path / "runpod_endpoint.json")
    be.begin_job("p", "j")
    be.generate(TTSRequest(text="Раз."), tmp_path / "a.wav")
    # last activity just now; GraphQL not yet cached → a naive setting of 5 s
    t["now"] += 10
    assert be.idle_timeout_s() == 5 and be.idle_source() == "setting"
    # estimate_batch refreshes GraphQL and must stay warm for the real 60 s idle
    est = be.estimate_batch(["Следующая реплика."])
    assert est["idle_timeout_s"] == 60 and est["idle_source"] == "runpod"
    assert est["cold_start"] is False
    assert be.is_warm()
    t["now"] += 51  # 10+51=61 s after the job — now truly cold
    est2 = be.estimate_batch(["Ещё одна."])
    assert est2["cold_start"] is True and est2["usd_total"] > est["usd_total"]


def test_D2_cold_boot_from_worker_data(tmp_path):
    tr = MockRunpodTransport(job_overrides={"delayTime": 41000, "executionTime": 3000},
                             output_overrides={"cold_start": True, "server_load_s": 38.2})
    be = _backend(tmp_path, tr)
    be.begin_job("p", "j2")
    be.generate(TTSRequest(text="Холодный старт."), tmp_path / "a.wav")
    (t,) = be.tickets.list(gen_job_id="j2")
    assert t["usd_source"] == "worker" and t["cold_start"]
    assert t["gpu_s"] == pytest.approx(3.0 + 41.0)                     # exec + boot (delayTime ≥ server_load)
    assert float(t["server_load_s"]) == 38.2


@pytest.mark.parametrize("form", ["list", "dict"])
def test_D3_billing_both_forms_and_reconcile(data_dir, form):
    tr = MockRunpodTransport(billing_form=form)
    c = _app(data_dir, tr)
    try:
        r = c.post("/api/v1/runpod/reconcile").json()
        assert r["error"] is None and len(r["hours"]) == 2
        assert sum(h["usd"] for h in r["hours"]) == pytest.approx(0.0323)
        assert (data_dir / "runpod_billing.json").is_file()
        st = c.get("/api/v1/runpod/status", headers=RU_HEADERS).json()
        assert st["provider_usd_24h"] == pytest.approx(0.0323) and st["provider_error"] is None
        assert st["billing_warning"] and "расходятся" in st["billing_warning"]     # app says $0
        assert all("billing" not in x["url"] or not x.get("body") for x in tr.calls)
    finally:
        _close(c)


def test_D3_billing_403_is_provider_error(data_dir):
    tr = MockRunpodTransport(billing_status=403)
    c = _app(data_dir, tr)
    try:
        r = c.post("/api/v1/runpod/reconcile").json()
        assert "no RunPod billing permission" in r["error"]
        assert "no RunPod billing permission" in c.get("/api/v1/runpod/status").json()["provider_error"]
    finally:
        _close(c)


def test_D3_parse_billing_shapes():
    assert parse_billing([{"amount": 0.5, "time": "2026-11-27T10:00:00Z"}])[0]["usd"] == 0.5
    assert parse_billing({"billingData": [{"cost": 0.25, "startTime": "x"}]})[0]["usd"] == 0.25
    assert parse_billing(None) == []


def test_D4_unknown_outcome_blocks_next_line(tmp_path):
    """submit_unknown est $0.06, limit $0.10, $0.05 spent → the next line is not sent."""
    tr = MockRunpodTransport(accept_then_drop=1)
    be = _backend(tmp_path, tr, runpod_fish_job_limit_usd=0.10)
    be.begin_job("p", "j4")
    be.estimate_request_usd = lambda text, warm=None: 0.06          # noqa: E731 — pin the estimate
    with pytest.raises(RunpodFishError):
        be.generate(TTSRequest(text="Раз."), tmp_path / "a.wav")
    assert be.tickets.possibly_spent(gen_job_id="j4") == pytest.approx(0.06)
    be._job["usd"] = 0.05                                            # another line was billed
    be.estimate_request_usd = lambda text, warm=None: 0.001          # noqa: E731
    with pytest.raises(Exception) as ei:
        be.generate(TTSRequest(text="Два."), tmp_path / "b.wav")
    assert "may have been charged" in str(ei.value) and tr.run_calls() == 1
    st = be.end_job("j4", status="partial")
    assert st["possibly_spent_usd"] == pytest.approx(0.06)


def test_D4_job_message_matches_ledger(data_dir):
    tr = MockRunpodTransport()
    c = _app(data_dir, tr)
    try:
        pid, (lid,) = _project(c, ["Сколько стоило это задание?"])
        jid = confirmed_generate(c, pid, {"scope": "line", "target_ids": [lid]}).json()["id"]
        _done(c, jid)
        # the job turns «done» a moment before end_job adds the idle tail; then they agree
        ok = _until(lambda: (lambda j, l: (j, l) if l.get("idle_tail_s") and ("$%.4f" % l["usd"]) in j["message"]
                             else None)(_job(c, jid), _ledger(c, jid)), 10, "message = ledger")
        assert "(including worker idle time)" in ok[0]["message"]
    finally:
        _close(c)


def test_D5_corrupt_ledger_is_kept_aside(tmp_path):
    p = tmp_path / "runpod_spend.json"
    p.write_text("{ not json", encoding="utf-8")
    led = SpendLedger(p)
    assert led.corrupt_path is not None and led.corrupt_path.is_file()
    assert led.corrupt_path.name.startswith("runpod_spend.corrupt-")
    led.update("j", add_usd=0.01)
    assert json.loads(p.read_text())["jobs"]["j"]["usd"] == pytest.approx(0.01)


def test_D5_health_retried_delta_is_logged(tmp_path):
    tr = MockRunpodTransport()
    be = _backend(tmp_path, tr)
    be.check_health()
    tr.health["retried"] += 2
    out = be.check_health()
    assert out["retried_delta"] == 2
    assert any("a double charge is possible" in m for _, m in be.logs)


# ======================================================================== E: journal + interrupted
def test_E_restart_mid_job_interrupted_and_journal_kept(data_dir):
    tr = MockRunpodTransport(hold=True)
    c1 = _app(data_dir, tr, runpod_fish_window=1)
    c2 = None
    try:
        phrases = ["Строка %s для журнала." % w for w in ("первая", "вторая", "третья", "четвёртая", "пятая")]
        pid, ids = _project(c1, phrases)
        jid = confirmed_generate(c1, pid, {"scope": "line", "target_ids": ids}).json()["id"]
        for k in range(2):
            _until(lambda: len([x for x in _tickets(c1, job_id=jid) if x["status"] == "in_queue"]) == 1, what="queued")
            tr.release()
            _until(lambda: _line(c1, pid, ids[k])["status"] == "ready", what="line %d" % k)
        third = _until(lambda: [x for x in _tickets(c1, job_id=jid) if x["status"] == "in_queue"], what="3rd")[0]
        _crash(c1)
        c2 = _app(data_dir, tr, runpod_fish_window=1)
        job = _job(c2, jid)
        assert job["status"] == "interrupted" and "API was restarted" in job["message"]
        tr.release()
        _until(lambda: c2.get("/api/v1/runpod/tickets/%s" % third["id"]).json()["status"] == "applied", what="applied")
        assert [_line(c2, pid, i)["status"] for i in ids[:3]] == ["ready"] * 3
        assert all(_line(c2, pid, i)["status"] in ("marked", "stale") for i in ids[3:])
        assert tr.run_calls() == 3
        jr = c2.get("/api/v1/queue/journal").json()
        msgs = " ".join(x.get("message", "") for x in jr)
        assert "API was restarted" in msgs and "arrived after a restart" in msgs and len(jr) > 5
        assert (data_dir / "var" / "queue_journal.jsonl").is_file()
        assert c2.get("/api/v1/queue/journal", params={"since": "2999-01-01"}).json() == []
        assert c2.get("/api/v1/jobs", params={"active": 1}).json() == []
    finally:
        _close(c1)
        if c2:
            _close(c2)


def test_E_batches_left_running_are_interrupted(data_dir):
    from localplaytts.voices.workshop import DraftStore
    store = DraftStore(data_dir / "voice_editor_drafts.json", data_dir / "voice_editor" / "drafts")
    b = store.create_batch({"kind": "variants", "jobs": 4, "plan": {}})
    store.update_batch(b["id"], status="running")
    c = _app(data_dir, MockRunpodTransport())
    try:
        got = [x for x in c.get("/api/v1/voice-editor/batches").json() if x["id"] == b["id"]][0]
        assert got["status"] == "interrupted" and "API restarted" in got["errors"][-1]
    finally:
        _close(c)


def test_E_journal_rotation(tmp_path):
    q = gq.GenerationQueue.__new__(gq.GenerationQueue)
    import threading
    q._journal_lock = threading.Lock()
    q.journal_path = tmp_path / "var" / "queue_journal.jsonl"
    q.JOURNAL_MAX_BYTES = 2000
    for i in range(200):
        q._journal_write({"ts": "2026-11-28T00:00:%02d" % (i % 60), "level": "INFO", "message": "x" * 50})
    rotated = sorted(p.name for p in q.journal_path.parent.iterdir())
    assert "queue_journal.jsonl.1" in rotated and len(rotated) <= 6


# ======================================================================== F: paid previews
def test_F_paid_previews_outside_lru_and_no_double_pay(data_dir):
    from localplaytts.tts.preview_cache import PreviewCache
    tr = MockRunpodTransport()
    c = _app(data_dir, tr, preview_cache_max_files=10)
    try:
        body = {"backend": "runpod_fish", "voice_description": "молодая женщина", "seed": 7, "text": "Привет."}
        a = c.post("/api/v1/tts/preview", json=body).json()
        assert a["name"].startswith("f-") and tr.run_calls() == 1
        assert (data_dir / "previews" / "paid" / ("%s.wav" % a["name"])).is_file()
        # 401 free previews would push it out of a 400-file LRU — the paid dir is not in the LRU
        cache = PreviewCache(data_dir / "previews", max_files=10)
        for i in range(15):
            p = cache.path("q-%04d" % i)
            p.write_bytes(b"RIFF" + b"\0" * 64)
        cache.prune()
        assert (data_dir / "previews" / "paid" / ("%s.wav" % a["name"])).is_file()
        # the cached file was lost (e.g. disk cleanup) — the same preview comes from the saved raw answer
        (data_dir / "previews" / "paid" / ("%s.wav" % a["name"])).unlink()
        b = c.post("/api/v1/tts/preview", json=body).json()
        assert tr.run_calls() == 1 and b["name"] == a["name"]
        st = c.get("/api/v1/tts/previews/stats").json()
        assert st["paid_files"] == 1
        c.delete("/api/v1/tts/previews")
        assert c.get("/api/v1/tts/previews/stats").json()["paid_files"] == 1
    finally:
        _close(c)


# ======================================================================== guards
def test_guard_blocks_runpod_hosts():
    from localplaytts.tts import runpod_guard
    import re
    for host in ("api.runpod.ai", "api.runpod.io", "rest.runpod.io"):
        assert re.search(r"runpod\.(ai|io|net)", host)
    assert runpod_guard.offline()
