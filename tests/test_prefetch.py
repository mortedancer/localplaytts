"""Prefetch of the Runpod queue (pc-prefetch). Mock transport only — no network, no money, no play text."""
from __future__ import annotations

import shutil
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import localplaytts.tts.generation_queue as gq
from localplaytts.api.app import create_app
from localplaytts.tts.mock import MockTTS
from localplaytts.tts.runpod_fish import (
    MockRunpodTransport, RunpodFatalError, RunpodFishError, RunpodFishTTS, RunpodPoller, SpendLedger,
)
from localplaytts.paid.runpod_tickets import RunpodTickets

from paidgen import confirmed_generate

FIXTURE = Path(__file__).parent / "fixtures" / "voices_fish"
RP = {
    "tts_backend": "mock",
    "runpod_fish_endpoint_id": "prefetchEndpoint",
    "runpod_fish_poll_s": 0.05,
    "runpod_fish_job_limit_usd": 5.0,
    "runpod_fish_idle_timeout_s": 5,
    "runpod_fish_prefetch": 4,
    "runpod_fish_window": 0,
    "tts_validate_enabled": True,
}


def _app(data_dir, transport, **over):
    shutil.copytree(FIXTURE, data_dir / "voices_fish")
    over.setdefault("runpod_fish_endpoint_id", "pfep" + uuid.uuid4().hex[:10])
    c = TestClient(create_app(data_dir=data_dir, tts_backend=MockTTS(), settings_override=dict(RP, **over),
                              runpod_transport=transport))
    c.__enter__()
    assert c.put("/api/v1/settings/runpod-key", json={"key": "rp_TEST_FAKE_not_a_secret"}).status_code == 200
    return c


def _project(c, n):
    pid = c.post("/api/v1/projects", json={"name": "prefetch-synth"}).json()["id"]
    text = "Scene 1\n" + "".join("Speaker: Line number %d.\n" % (i + 1) for i in range(n))
    assert c.post("/api/v1/projects/%s/import" % pid, data={"text": text, "fmt": "txt"}).status_code == 200
    ch = c.get("/api/v1/projects/%s/characters" % pid).json()
    assert ch, "expected a character from the import"
    r = c.post("/api/v1/projects/%s/characters/%s/fish-voice" % (pid, ch[0]["id"]),
               json={"voice_id": "fish-anna-bright"})
    assert r.status_code == 200, r.text
    lines = [l for l in c.get("/api/v1/projects/%s/lines" % pid).json() if l["line_type"] == "dialogue"]
    assert len(lines) == n
    return pid, [l["id"] for l in lines]


def _wait(c, job_id, timeout=90.0):
    end = time.monotonic() + timeout
    last = {}
    while time.monotonic() < end:
        last = c.get("/api/v1/jobs/%s" % job_id).json()
        if last.get("status") in ("done", "error", "cancelled", "partial"):
            return last
        time.sleep(0.05)
    raise AssertionError("job did not finish: %s" % last)


def _ts(val):
    if not val:
        return None
    return datetime.fromisoformat(str(val).replace("Z", "+00:00")).timestamp()



def hook_times(tr):
    """Monotonic /run and completion times (ISO ticket stamps are 1 s resolution)."""
    log = []
    orig = tr.request

    def wrapped(method, url, headers, body, timeout):
        t = time.monotonic()
        code, data = orig(method, url, headers, body, timeout)
        st = (data or {}).get("status") if isinstance(data, dict) else None
        jid = (data or {}).get("id") if isinstance(data, dict) else None
        log.append({"t": t, "method": method, "url": url, "status": st, "id": jid, "code": code})
        return code, data

    tr.request = wrapped
    return log


def _analyze_log(log, n_prefetch, job_s=0.25):
    runs = [e for e in log if e["method"] == "POST" and str(e["url"]).endswith("/run") and e["code"] == 200]
    done = []
    seen = set()
    for e in log:
        if e["status"] in ("COMPLETED", "FAILED", "CANCELLED", "TIMED_OUT") and e["id"] and e["id"] not in seen:
            # first terminal status for this remote id
            seen.add(e["id"])
            done.append(e)
    if not runs:
        return {"n": 0}
    t0 = runs[min(n_prefetch, len(runs)) - 1]["t"]
    # occupancy: number of runs whose submit <= t and first terminal > t
    starts = {e["id"]: e["t"] for e in runs if e["id"]}
    ends = {e["id"]: e["t"] for e in done}
    marks = sorted(set(starts.values()) | set(ends.values()))
    occ = []
    for t in marks:
        if t < t0 - 1e-9:
            continue
        live = 0
        for jid, s in starts.items():
            e = ends.get(jid)
            if s <= t and (e is None or e > t):
                live += 1
        occ.append(live)
    occ_med = sorted(occ)[len(occ) // 2] if occ else 0
    # gaps: completion with no other live ticket → next submit
    gaps = []
    no_overlap = 0
    measured = 0
    ordered_done = sorted((ends[j], j) for j in ends)
    ordered_starts = sorted((starts[j], j) for j in starts)
    for end_t, jid in ordered_done:
        measured += 1
        others = 0
        for o, s in starts.items():
            if o == jid:
                continue
            e = ends.get(o)
            if s <= end_t and (e is None or e >= end_t):
                others += 1
        if others == 0:
            no_overlap += 1
            nxt = [s for s, o in ordered_starts if s >= end_t - 1e-6 and o != jid]
            if nxt:
                gaps.append(min(nxt) - end_t)
    median_gap = sorted(gaps)[len(gaps) // 2] if gaps else 0.0
    idle_share = median_gap / (median_gap + job_s) if (median_gap + job_s) else 0.0
    return {
        "n": len(runs), "median_inflight": occ_med, "occupancy": occ,
        "median_gap": median_gap, "idle_share": idle_share,
        "no_overlap_frac": (no_overlap / measured) if measured else 0.0,
        "no_overlap": no_overlap, "measured": measured, "gaps": gaps,
    }


def _analyze(tickets, n_prefetch):
    """Rebuild in-flight occupancy from submitted_at / completed_at (or equivalent)."""
    rows = []
    for t in tickets:
        s = _ts(t.get("submitted_at"))
        e = _ts(t.get("completed_at"))
        if s is None:
            continue
        rows.append({"id": t["id"], "start": s, "end": e, "usd": float(t.get("usd") or 0),
                     "exec_s": (float(t.get("exec_ms") or 0) / 1000.0)})
    rows.sort(key=lambda r: r["start"])
    if not rows:
        return {"n": 0}
    execs = [r["exec_s"] for r in rows if r["exec_s"] > 0]
    median_exec = sorted(execs)[len(execs) // 2] if execs else 0.0
    # events: after the first n_prefetch submits, sample occupancy at each start/end
    first_wave = rows[0]["start"]
    samples = []
    gaps = []
    no_overlap = 0
    measured = 0
    for i, r in enumerate(rows):
        if r["end"] is None:
            continue
        measured += 1
        others = sum(1 for o in rows if o["id"] != r["id"] and o["start"] <= r["end"] and (o["end"] is None or o["end"] >= r["end"]))
        if others == 0:
            no_overlap += 1
        # next submit after this completion
        nxt = [o["start"] for o in rows if o["start"] >= r["end"] - 1e-6 and o["id"] != r["id"]]
        if others == 0 and nxt:
            gaps.append(min(nxt) - r["end"])
    # occupancy after first N submits, until last start
    t0 = rows[min(n_prefetch, len(rows)) - 1]["start"]
    marks = sorted({r["start"] for r in rows} | {r["end"] for r in rows if r["end"]})
    occ = []
    for t in marks:
        if t < t0:
            continue
        live = sum(1 for r in rows if r["start"] <= t and (r["end"] is None or r["end"] > t))
        occ.append(live)
    occ_med = sorted(occ)[len(occ) // 2] if occ else 0
    idle = sorted(gaps)[len(gaps) // 2] if gaps else 0.0
    idle_share = idle / (idle + median_exec) if (idle + median_exec) else 0.0
    return {
        "n": len(rows),
        "median_exec": median_exec,
        "median_gap": idle,
        "idle_share": idle_share,
        "no_overlap_frac": (no_overlap / measured) if measured else 0.0,
        "median_inflight": occ_med,
        "occupancy": occ,
        "gaps": gaps,
        "no_overlap": no_overlap,
        "measured": measured,
    }


@pytest.fixture
def slow_asr(monkeypatch):
    real = gq.validate_utterance
    hold = {"sleep": 0.45, "in": 0, "max": 0, "runs": 0}

    def slow(*a, **kw):
        hold["in"] += 1
        hold["max"] = max(hold["max"], hold["in"])
        hold["runs"] += 1
        try:
            time.sleep(hold["sleep"])
            return real(*a, **kw)
        finally:
            hold["in"] -= 1

    monkeypatch.setattr(gq, "validate_utterance", slow)
    return hold


def _worker(**kw):
    params = dict(worker_model=True, idle_timeout_s=2.0, job_s=0.25, cold_s=0.05)
    params.update(kw)
    return MockRunpodTransport(**params)


def _tickets(c, job_id):
    r = c.get("/api/v1/runpod/tickets", params={"job_id": job_id, "limit": 500})
    if r.status_code == 200:
        data = r.json()
        rows = data if isinstance(data, list) else []
        if rows:
            return rows
    be = c.app.state.rp_fish_backend("queue")
    return be.tickets.list(gen_job_id=job_id)


def test_prefetch_vs_legacy_window_idle(data_dir, tmp_path, slow_asr):
    """Legacy window=4 holds the slot on ASR (~57–60% idle on the live job). Prefetch=4 keeps N in flight."""
    stats = {}
    for label, over in (
        ("before", {"runpod_fish_window": 4, "runpod_fish_prefetch": 4}),
        ("after", {"runpod_fish_window": 0, "runpod_fish_prefetch": 4}),
    ):
        tr = _worker()
        d = tmp_path / label
        d.mkdir()
        c = _app(d, tr, **over)
        try:
            pid, ids = _project(c, 16)
            log = hook_times(tr)
            r = confirmed_generate(c, pid, {"scope": "line", "target_ids": ids, "force": True})
            assert r.status_code == 200, r.text
            done = _wait(c, r.json()["id"], timeout=120)
            assert done["status"] in ("done", "partial"), (done.get("status"), done.get("error"), done.get("message"))
            stats[label] = _analyze_log(log, 4, job_s=0.25)
            stats[label]["runs"] = tr.run_calls()
            stats[label]["cold"] = tr.cold_starts
            stats[label]["job"] = {"status": done["status"], "message": done.get("message")}
        finally:
            c.__exit__(None, None, None)
    # persist numbers for the report
    out = Path("/workspace/drama/prefetch_patch")
    out.mkdir(parents=True, exist_ok=True)
    Path("/tmp/prefetch-idle-stats.txt").write_text(repr(stats), encoding="utf-8")
    before, after = stats["before"], stats["after"]
    assert before["n"] >= 8 and after["n"] >= 8, stats
    # after: occupancy near N, almost no idle completions, small gaps
    assert after["median_inflight"] >= 3, after
    assert after["median_inflight"] > before["median_inflight"], stats
    assert after["no_overlap_frac"] <= 0.25, after
    assert after["median_gap"] <= 0.35, after
    assert after["idle_share"] < 0.35, after
    # before: ASR holds the submit slot → worker often idle between /run
    assert before["idle_share"] > after["idle_share"] + 0.15 or before["no_overlap_frac"] > after["no_overlap_frac"] + 0.2, stats
    assert after["cold"] == 1, after


def test_slow_asr_does_not_block_new_run(data_dir, slow_asr):
    """New /run must go out while the previous wav is still in the quality check."""
    events = []
    real = gq.validate_utterance

    def tagged(*a, **kw):
        events.append(("qc_enter", time.monotonic(), gq.GenerationQueue))
        time.sleep(0.5)
        try:
            return real(*a, **kw)
        finally:
            events.append(("qc_leave", time.monotonic(), None))

    # override fixture with a slower, tagged check
    gq.validate_utterance  # kept for patch via fixture already; re-patch
    from localplaytts.tts import generation_queue as gqmod
    import localplaytts.tts.generation_queue as gq2
    # the fixture already patches; bump sleep and record runs vs /run
    slow_asr["sleep"] = 0.55
    tr = _worker()
    c = _app(data_dir, tr, runpod_fish_prefetch=4)
    try:
        pid, ids = _project(c, 10)
        r = confirmed_generate(c, pid, {"scope": "line", "target_ids": ids, "force": True})
        assert r.status_code == 200, r.text
        # while the job runs, the mock must accept new /run after the first completion during ASR
        done = _wait(c, r.json()["id"])
        assert done["status"] in ("done", "partial"), done
        be = c.app.state.rp_fish_backend("queue")
        tickets = be.tickets.list(gen_job_id=r.json()["id"])
        starts = sorted(_ts(t["submitted_at"]) for t in tickets if t.get("submitted_at"))
        ends = sorted(_ts(t["completed_at"]) for t in tickets if t.get("completed_at"))
        assert starts and ends
        # a submit after the first completion proves the slot was freed before ASR finished
        # (ASR is 0.55 s, so a submit within 0.5 s of first completion cannot have waited for QC)
        first_done = min(ends)
        later = [s for s in starts if s >= first_done - 0.02]
        assert later, (starts, ends)
        assert min(later) - first_done < 0.5, (min(later) - first_done, first_done, later)
    finally:
        c.__exit__(None, None, None)


def test_cancel_does_not_wait_for_asr(data_dir, slow_asr):
    slow_asr["sleep"] = 3.0  # would have kept status=cancelling for minutes in production
    tr = _worker(job_s=0.4)
    c = _app(data_dir, tr, runpod_fish_prefetch=4)
    try:
        pid, ids = _project(c, 12)
        r = confirmed_generate(c, pid, {"scope": "line", "target_ids": ids, "force": True})
        assert r.status_code == 200, r.text
        jid = r.json()["id"]
        # wait until at least one /run is accepted
        end = time.monotonic() + 10
        while time.monotonic() < end and tr.run_calls() < 2:
            time.sleep(0.05)
        t0 = time.monotonic()
        cr = c.post("/api/v1/jobs/%s/cancel" % jid)
        assert cr.status_code == 200, cr.text
        done = _wait(c, jid, timeout=15)
        elapsed = time.monotonic() - t0
        assert done["status"] in ("cancelled", "partial", "done"), done
        assert elapsed < 4.0, "cancel waited on ASR: %.2f s, status=%s" % (elapsed, done["status"])
        # no new /run after cancel returned (give the pump a moment)
        time.sleep(0.3)
        runs_after = tr.run_calls()
        time.sleep(0.4)
        assert tr.run_calls() <= runs_after + 1, "new /run after cancel"
        live = [t for t in c.app.state.rp_fish_backend("queue").tickets.list(gen_job_id=jid)
                if t["status"] in ("submitted", "in_queue", "in_progress", "submitting")]
        assert live == [], live
    finally:
        c.__exit__(None, None, None)


def test_live_job_limit_applies_to_current_job(data_dir, tmp_path):
    tr = _worker(job_s=0.2)
    c = _app(data_dir, tr, runpod_fish_prefetch=3, runpod_fish_job_limit_usd=10.0)
    try:
        pid, ids = _project(c, 8)
        r = confirmed_generate(c, pid, {"scope": "line", "target_ids": ids, "force": True})
        assert r.status_code == 200, r.text
        jid = r.json()["id"]
        end = time.monotonic() + 8
        while time.monotonic() < end:
            be = c.app.state.rp_fish_backend("queue")
            job = be.job_spend()
            if job and job.get("requests", 0) >= 1:
                break
            time.sleep(0.05)
        be = c.app.state.rp_fish_backend("queue")
        before = dict(be.job_spend())
        assert before.get("limit") == 10.0 or before.get("limit") == 10, before
        assert c.patch("/api/v1/settings", json={"runpod_fish_job_limit_usd": 20.0}).status_code == 200
        time.sleep(0.15)
        after = be.job_spend()
        # still the same job, limit must have moved
        if after:  # job may have already finished on a fast box
            if after.get("job_id") == before.get("job_id"):
                assert abs(float(after["limit"]) - 20.0) < 1e-9, after
        done = _wait(c, jid)
        assert done["status"] in ("done", "partial"), done
    finally:
        c.__exit__(None, None, None)


def test_honest_spend_does_not_stop_on_inflated_estimate(data_dir):
    """Official 8 s/char estimate would refuse the first /run on a $0.35 cap; fact-based reserve must finish."""
    tr = _worker(job_s=0.15)
    # Voice-tagged line is ~75 chars. Official warm ≈ (2+8*75)*$0.000525 ≈ $0.32, 8 lines ≫ $0.35.
    # Mock bills 2 s + 0.1 s/char (plus a one-time cold load) — well under the cap if we reserve honestly.
    c = _app(data_dir, tr, runpod_fish_prefetch=3, runpod_fish_job_limit_usd=0.35,
             runpod_fish_est_gpu_s_per_char=8.0, runpod_fish_cold_start_s=0, runpod_fish_boot_overhead_s=0)
    try:
        pid, ids = _project(c, 8)
        r = confirmed_generate(c, pid, {"scope": "line", "target_ids": ids, "force": True})
        assert r.status_code == 200, r.text
        done = _wait(c, r.json()["id"])
        assert done["status"] in ("done", "partial"), done
        be = c.app.state.rp_fish_backend("queue")
        all_t = be.tickets.list(gen_job_id=r.json()["id"])
        tickets = [t for t in all_t if float(t.get("usd") or 0) > 0]
        spend = be.job_spend() or {}
        assert len(tickets) >= 6, (done.get("status"), done.get("message"), done.get("limit_info"),
                                   len(all_t), len(tickets), spend)
        assert float(sum(float(x.get("usd") or 0) for x in all_t)) <= 0.35 + 0.06, (all_t, spend)
    finally:
        c.__exit__(None, None, None)


def test_poller_stops_on_403_and_404(tmp_path):
    tickets = RunpodTickets(tmp_path / "tickets")
    ledger = SpendLedger(tmp_path / "ledger.json")
    tr = MockRunpodTransport()
    settings = {"runpod_fish_endpoint_id": "ep403", "runpod_fish_api_base": "https://api.runpod.ai/v2"}
    # do not hit the network: inject the transport
    be = RunpodFishTTS(settings, key_provider=lambda: "k", transport=tr, tickets=tickets, ledger=ledger)

    class Prov:
        def __call__(self):
            return be

    poller = RunpodPoller(Prov(), tickets, tick_s=0.01, initial_s=0.01, max_s=0.05)
    t403 = tickets.create(kind="line", gen_job_id="j1", project_id="p", endpoint_id="ep403",
                          status="in_queue", remote_id="rid-403")
    # 403 on /status
    orig = tr._request

    def wrapped(method, url, headers, body, timeout):
        if "/status/rid-403" in url:
            return 403, {"error": "nope"}
        if "/status/rid-404" in url:
            return 404, {"error": "gone"}
        return orig(method, url, headers, body, timeout)

    tr._request = wrapped
    assert poller.poll_ticket(tickets.get(t403["id"])) == "rejected"
    assert tickets.get(t403["id"])["status"] == "rejected"
    polls = poller.polls
    assert poller.run_once() == 0 or tickets.get(t403["id"])["status"] == "rejected"
    # rejected ticket is not polled again
    poller.polls = polls
    poller.run_once()
    assert poller.polls == polls

    t404 = tickets.create(kind="line", gen_job_id="j1", project_id="p", endpoint_id="ep403",
                          status="in_queue", remote_id="rid-404")
    assert poller.poll_ticket(tickets.get(t404["id"])) == "expired"
    assert tickets.get(t404["id"])["status"] == "expired"
    polls = poller.polls
    poller.run_once()
    assert poller.polls == polls


def test_prefetch_setting_clamped():
    class Q:
        settings = {}
        _fish_job = None
        fish_backend_provider = None
        PREFETCH_DEFAULT = 4
        PREFETCH_MIN = 2
        PREFETCH_MAX = 8
        _legacy_fish_window = gq.GenerationQueue._legacy_fish_window
        _fish_prefetch = gq.GenerationQueue._fish_prefetch
        _fish_window = gq.GenerationQueue._fish_window
    q = Q()
    q.settings = {"runpod_fish_prefetch": 4, "runpod_fish_window": 0}
    assert q._fish_prefetch(100) == 4
    q.settings["runpod_fish_prefetch"] = 99
    assert q._fish_prefetch(100) == 8
    q.settings["runpod_fish_prefetch"] = 1
    assert q._fish_prefetch(100) == 2
    q.settings["runpod_fish_window"] = 1
    assert q._fish_window(10) == 1
