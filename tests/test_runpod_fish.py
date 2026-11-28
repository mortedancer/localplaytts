"""runpod-fish: Fish Audio Drama 3 on Runpod — backend, money, limit, key, queue (all offline).

Every test uses MockRunpodTransport: no network, no Runpod account, no money.
"""
from __future__ import annotations

import base64
import json
import math
import struct
import time
import wave
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from localplaytts.api.app import create_app
from localplaytts.audio.wavutil import read_pcm16_mono
from localplaytts.config import Settings
from localplaytts.paths import DataLayout
from localplaytts.tts.base import TTSRequest
from localplaytts.tts.fish_markup import pause_tag, to_drama3
from localplaytts.tts.generation_queue import build_backend
from localplaytts.tts.runpod_fish import (
    MockRunpodTransport, RunpodFatalError, RunpodFishError, RunpodFishTTS, RunpodSpendLimitError,
    SpendLedger, UrllibTransport, transport_from_env,
)
from paidgen import confirmed_generate  # pc8: paid runs are confirmed (estimate → token)

KEY = "rp_TEST_KEY_never_shown_123"


def _wav(path: Path, seconds: float = 4.0, rate: int = 24000) -> Path:
    with wave.open(str(path), "w") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(b"".join(struct.pack("<h", int(6000 * math.sin(2 * math.pi * 200 * i / rate)))
                               for i in range(int(seconds * rate))))
    return path


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t

    def sleep(self, s):
        self.t += s


def _backend(tmp_path, transport=None, key=KEY, **settings):
    base = {"runpod_fish_endpoint_id": "abc123xyz", "runpod_fish_gpu_price_usd_per_s": 0.00034,
            "runpod_fish_job_limit_usd": 1.0, "runpod_fish_poll_s": 1.0}
    base.update(settings)
    clock = Clock()
    be = RunpodFishTTS(base, key_provider=lambda: key, transport=transport or MockRunpodTransport(),
                       ledger=SpendLedger(tmp_path / "runpod_spend.json"), sleep=clock.sleep, clock=clock)
    logs = []
    be.attach_log(lambda level, msg: logs.append((level, msg)))
    be.logs = logs
    be.clock_obj = clock
    return be


# ------------------------------------------------------------------ fish_markup
def test_markup_emotions_pauses_and_word_tags():
    p = to_drama3("[устало] Я больше не могу так... <break:500ms> <emphasis>Совсем</emphasis>.")
    assert len(p) == 1
    assert p[0]["text"] == "[устало] Я больше не могу так… [pause] <emphasis>Совсем</emphasis>."
    assert p[0]["spoken"] == "Я больше не могу так… Совсем."


@pytest.mark.parametrize("ms,tag", [(150, "[short pause]"), (300, "[short pause]"), (301, "[pause]"),
                                    (1000, "[pause]"), (1500, "[long pause]")])
def test_pause_tags(ms, tag):
    assert pause_tag(ms) == tag


def test_split_mode_gives_exact_silence():
    p = to_drama3("Кира. Ты в порядке? <break:1500ms> Отвечай! <break:200ms> Ну?", break_mode="split")
    assert [x["silence_after_ms"] for x in p] == [1500, 0]
    assert p[0]["text"] == "Кира. Ты в порядке?"          # the vocative stays
    assert p[1]["text"] == "Отвечай! [short pause] Ну?"


def test_instruct_and_default_direction():
    assert to_drama3("instruct: «тихо, с угрозой» Не подходи.")[0]["text"] == "[тихо, с угрозой] Не подходи."
    assert to_drama3("Фраза.", default_instruct="Говорит спокойно.")[0]["text"] == "[Говорит спокойно] Фраза."
    # the line's own leading direction wins over the character default
    assert to_drama3("[кричит] Стой!", default_instruct="спокойно")[0]["text"] == "[кричит] Стой!"


def test_rate_maps_to_fast_slow():
    assert to_drama3("Быстро. <rate:1.0> Обычно.", rate=1.3)[0]["text"].startswith("<fast>Быстро.</fast>")
    assert to_drama3("Медленно.", rate=0.8)[0]["text"] == "<slow>Медленно.</slow>"
    assert to_drama3("Обычно.", rate=1.0)[0]["text"] == "Обычно."
    assert "<fast>" in to_drama3("<rate:1.4>Скорее</rate> всё")[0]["text"]


def test_no_nested_tags_and_unknown_tags_dropped():
    t = to_drama3("<emphasis>Да <whisper>тихо</whisper> громко</emphasis> <foo>x</foo>")[0]["text"]
    assert t == "<emphasis>Да</emphasis> <whisper>тихо</whisper> <emphasis>громко</emphasis> x"


def test_stress_strip_and_keep():
    assert to_drama3("Э́то зам+ок.")[0]["text"] == "Это замок."
    assert to_drama3("Э́то зам+ок.", stress_mode="keep")[0]["text"] == "Э́то замо́к."
    assert to_drama3("Всё ещё.")[0]["text"] == "Всё ещё."  # ё is never touched


def test_notes_dropped_and_whisper_label_kept():
    assert to_drama3("[шёпотом] Тише. // note: важно")[0]["text"] == "[шёпотом] Тише."


def test_nothing_to_say():
    assert to_drama3("<break:500ms>") == [] or all(not p["spoken"] for p in to_drama3("<break:500ms>"))


# ------------------------------------------------------------------ backend unit
def test_config_problems(tmp_path):
    with pytest.raises(RunpodFatalError, match="endpoint_id"):
        _backend(tmp_path, runpod_fish_endpoint_id="").generate(TTSRequest(text="x"), tmp_path / "o.wav")
    with pytest.raises(RunpodFatalError, match="looks invalid"):
        _backend(tmp_path, runpod_fish_endpoint_id="bad id!").generate(TTSRequest(text="x"), tmp_path / "o.wav")
    with pytest.raises(RunpodFatalError, match="no API key"):
        _backend(tmp_path, key=None).generate(TTSRequest(text="x"), tmp_path / "o.wav")


def test_generate_payload_cost_and_audio(tmp_path):
    tr = MockRunpodTransport(exec_ms_per_char=50, cold_start_ms=100_000)
    be = _backend(tmp_path, tr, runpod_fish_boot_overhead_s=15)
    ref = _wav(tmp_path / "ref.wav")
    be.begin_job("p1", "job1")
    res = be.generate(TTSRequest(text="[тихо] Кира. Ты в порядке?", seed=42, temperature=1.7, top_p=0.9,
                                 reference_audio=ref, reference_transcript="Это мой голос.", sample_rate=24000),
                      tmp_path / "out.wav")
    run = [c for c in tr.calls if c["url"].endswith("/run")][0]
    # hard guard (conftest: LOCALPLAYTTS_RUNPOD_OFFLINE=1): the base is forced to localhost
    assert run["url"] == "http://127.0.0.1:9/v2/abc123xyz/run" and run["auth"]
    inp = run["body"]["input"]
    assert inp["text"] == "[тихо] Кира. Ты в порядке?" and inp["format"] == "wav" and inp["seed"] == 42
    assert inp["temperature"] == 1.0 and inp["top_p"] == 0.9            # clamped to the worker range
    assert base64.b64decode(inp["reference_audio"][0]) == ref.read_bytes()
    assert inp["reference_text"] == ["Это мой голос."]
    assert run["body"]["policy"]["executionTimeout"] == 600_000          # budget allows the full timeout
    # money: executionTime + the cold boot the WORKER reported (pc-run-fixes-10 D2: server_load_s /
    # delayTime of the cold request; the 15 s setting is only the fallback when the worker is silent)
    exec_s = (400 + 50 * len(inp["text"]) + 100_000) / 1000.0
    boot = 100.0  # the mock worker reports server_load_s = 100 s for this cold start
    assert res.meta["gpu_s"] == pytest.approx(exec_s + boot, abs=1e-3)
    assert res.meta["usd"] == pytest.approx((exec_s + boot) * 0.00034, abs=1e-6) and res.meta["cold_start"]
    assert be.tickets.get(res.meta["ticket_id"])["usd_source"] == "worker"
    samples, rate = read_pcm16_mono(res.path)
    assert rate == 24000 and len(samples) > 0                            # 44.1 kHz -> project rate
    entry = be.end_job("job1")
    # + idle timeout (pc-run-fixes-10 D1: no RunPod GraphQL here → the setting, default 60 s)
    assert entry["usd"] == pytest.approx((exec_s + boot + 60) * 0.00034, abs=1e-5)
    assert entry["requests"] == 1 and entry["project_id"] == "p1"
    saved = (tmp_path / "runpod_spend.json").read_text(encoding="utf-8")
    assert KEY not in saved and json.loads(saved)["jobs"]["job1"]["requests"] == 1
    assert all(KEY not in m for _, m in be.logs)
    assert any("cold start" in m for _, m in be.logs)


def test_clone_needs_transcript(tmp_path):
    be = _backend(tmp_path)
    with pytest.raises(RunpodFishError, match="transcript") as e:
        be.generate(TTSRequest(text="x", reference_audio=_wav(tmp_path / "r.wav")), tmp_path / "o.wav")
    assert not isinstance(e.value, RunpodFatalError)


def test_limit_blocks_before_sending(tmp_path):
    tr = MockRunpodTransport()
    be = _backend(tmp_path, tr, runpod_fish_job_limit_usd=0.01)
    be.begin_job("p", "j")
    with pytest.raises(RunpodSpendLimitError, match="spend limit"):
        be.generate(TTSRequest(text="Длинная реплика " * 5), tmp_path / "o.wav")  # cold estimate > $0.01
    assert tr.calls == []


def test_execution_timeout_follows_remaining_budget(tmp_path):
    tr = MockRunpodTransport(exec_ms_per_char=2000)
    be = _backend(tmp_path, tr, runpod_fish_job_limit_usd=0.2, runpod_fish_cold_start_s=0,
                  runpod_fish_boot_overhead_s=0, runpod_fish_est_gpu_s_per_char=0.01)
    be.begin_job("p", "j")
    with pytest.raises(RunpodSpendLimitError, match="remaining limit"):
        be.generate(TTSRequest(text="очень долгая генерация " * 20), tmp_path / "o.wav")  # ~920 s > 588 s
    policy = tr.calls[0]["body"]["policy"]["executionTimeout"]
    assert policy == int(0.2 / 0.00034) * 1000                       # 588 s, not 600
    assert be.job_spend()["usd"] <= 0.2 + 1e-9


@pytest.mark.parametrize("code,fatal", [("BAD_REFERENCE", False), ("CUDA_OOM", False), ("TEXT_TOO_LONG", False),
                                        ("WEIGHTS_MISSING", True), ("SERVER_START_TIMEOUT", True)])
def test_worker_errors_mapped(tmp_path, code, fatal):
    be = _backend(tmp_path, MockRunpodTransport(fail={"BOOM": code}))
    be.begin_job("p", "j")
    with pytest.raises(RunpodFishError) as e:
        be.generate(TTSRequest(text="BOOM"), tmp_path / "o.wav")
    assert e.value.code == code and isinstance(e.value, RunpodFatalError) is fatal
    assert "[%s]" % code in str(e.value)
    assert be.job_spend()["requests"] == 1          # a failed job is still billed and counted


@pytest.mark.parametrize("http,code", [(401, "AUTH"), (403, "AUTH"), (404, "ENDPOINT")])
def test_http_errors_are_fatal(tmp_path, http, code):
    be = _backend(tmp_path, MockRunpodTransport(http_status=http))
    with pytest.raises(RunpodFatalError) as e:
        be.generate(TTSRequest(text="x"), tmp_path / "o.wav")
    assert e.value.code == code and KEY not in str(e.value)


def test_wait_timeout_cancels(tmp_path):
    tr = MockRunpodTransport(polls_before_done=10 ** 6)
    be = _backend(tmp_path, tr, runpod_fish_max_wait_s=10, runpod_fish_request_timeout_s=5)
    with pytest.raises(RunpodFishError, match="cancelled"):
        be.generate(TTSRequest(text="x"), tmp_path / "o.wav")
    assert any("/cancel/" in c["url"] for c in tr.calls)


def test_no_blind_retry_on_network_error(tmp_path):
    class Down:
        calls = 0

        def request(self, *a, **k):
            Down.calls += 1
            raise ConnectionError("down")

    be = _backend(tmp_path, Down())
    # pc-run-fixes-10 A2: a dropped connection on /run = outcome unknown (RunPod may have taken
    # the job) — ticket submit_unknown, «may have been charged», never re-sent
    with pytest.raises(RunpodFishError, match="may have been accepted and billed"):
        be.generate(TTSRequest(text="x"), tmp_path / "o.wav")
    assert Down.calls == 1
    assert [t["status"] for t in be.tickets.list()] == ["submit_unknown"]

    class Refused:
        calls = 0

        def request(self, *a, **k):
            Refused.calls += 1
            raise ConnectionRefusedError("refused")

    be = _backend(tmp_path, Refused())
    with pytest.raises(RunpodFishError, match="unavailable"):   # certainly not sent: not «may have been charged»
        be.generate(TTSRequest(text="x"), tmp_path / "o.wav")
    assert Refused.calls == 1 and [t["status"] for t in be.tickets.list()] == ["rejected"]


def test_transport_from_env(monkeypatch):
    # selection logic only (constructing a transport makes no call); offline is restored after
    monkeypatch.delenv("LOCALPLAYTTS_RUNPOD_OFFLINE")
    monkeypatch.setenv("LOCALPLAYTTS_RUNPOD_TRANSPORT", "mock")
    assert isinstance(transport_from_env(), MockRunpodTransport)
    monkeypatch.delenv("LOCALPLAYTTS_RUNPOD_TRANSPORT")
    assert isinstance(transport_from_env(), UrllibTransport)


def test_build_backend_runpod(tmp_path):
    layout = DataLayout(tmp_path)
    be = build_backend({"tts_backend": "runpod_fish", "runpod_fish_endpoint_id": "e1x2"}, layout=layout,
                       key_provider=lambda: KEY)
    assert isinstance(be, RunpodFishTTS) and be.ledger.path == tmp_path / "runpod_spend.json"
    assert be.config_problem() is None


# ------------------------------------------------------------------ settings / key API
@pytest.fixture
def plain_client(data_dir, monkeypatch):
    monkeypatch.delenv("RUNPOD_API_KEY", raising=False)
    from localplaytts.tts.mock import MockTTS
    app = create_app(data_dir=data_dir, settings_override={"tts_backend": "mock"}, tts_backend=MockTTS())
    with TestClient(app) as c:
        yield c


def test_runpod_key_api_never_returns_the_key(plain_client, data_dir):
    c = plain_client
    assert c.get("/api/v1/settings/runpod-key/status").json()["has_key"] is False
    r = c.put("/api/v1/settings/runpod-key", json={"key": KEY})
    assert r.status_code == 200 and r.json()["has_key"] is True and r.json()["source"] == "file"
    assert KEY not in r.text
    assert (data_dir / "secrets" / "runpod_key").read_text(encoding="utf-8") == KEY
    for path in ("/api/v1/settings/runpod-key/status", "/api/v1/settings", "/api/v1/runpod/status",
                 "/api/v1/system/status"):
        assert KEY not in c.get(path).text, path
    assert c.put("/api/v1/settings/runpod-key", json={"key": "  "}).status_code == 400
    assert c.delete("/api/v1/settings/runpod-key").json()["has_key"] is False
    assert not (data_dir / "secrets" / "runpod_key").exists()


def test_runpod_key_from_env(plain_client, monkeypatch):
    monkeypatch.delenv("LOCALPLAYTTS_RUNPOD_OFFLINE")  # only reads the env key, no call
    monkeypatch.setenv("RUNPOD_API_KEY", KEY)
    st = plain_client.get("/api/v1/settings/runpod-key/status").json()
    assert st["has_key"] and st["source"] == "env" and KEY not in json.dumps(st)


def test_settings_patch_cannot_store_key(plain_client, data_dir):
    c = plain_client
    r = c.patch("/api/v1/settings", json={"runpod_api_key": KEY, "runpod_key": KEY,
                                         "runpod_fish_endpoint_id": "ep42", "tts_backend": "runpod_fish"})
    assert r.status_code == 200, r.text
    saved = (data_dir / "settings.json").read_text(encoding="utf-8")
    assert KEY not in saved and '"runpod_fish_endpoint_id": "ep42"' in saved
    body = r.json()
    assert body["tts_backend_saved"] == "runpod_fish"   # running backend is pinned by the test override


def test_settings_defaults_for_runpod(data_dir):
    s = Settings(data_dir)
    assert s.get("runpod_fish_gpu_price_usd_per_s") == 0.000525      # L40S, verified live 27.11.2026
    assert s.get("runpod_fish_boot_overhead_s") == 45                 # measured cold-worker billing
    assert s.get("runpod_fish_job_limit_usd") == 1.0
    assert s.get("runpod_fish_break_mode") == "tag" and s.get("runpod_fish_stress_mode") == "strip"


# ------------------------------------------------------------------ queue end-to-end (mock Runpod)
def _wait(c, job_id, timeout=20.0):
    deadline = time.time() + timeout
    last = {}
    while time.time() < deadline:
        last = c.get("/api/v1/jobs/%s" % job_id).json()
        if last.get("status") in {"done", "error", "cancelled"}:
            return last
        time.sleep(0.05)
    return last


def _rp_client(data_dir, transport, **settings):
    base = {"tts_backend": "runpod_fish", "runpod_fish_endpoint_id": "abc123xyz", "runpod_fish_poll_s": 0.2,
            "runpod_fish_job_limit_usd": 1.0}
    base.update(settings)
    s = Settings(data_dir, initial=base)
    be = RunpodFishTTS(s.as_dict(), key_provider=lambda: KEY, transport=transport,
                       ledger=SpendLedger(s.layout.runpod_spend_path), sleep=lambda x: None)
    app = create_app(data_dir=data_dir, settings_override=base, tts_backend=be)
    return TestClient(app), be


SCRIPT = ("Кира: [тревожно] Фёдор, ты здесь?\n"
          "Фёдор: Кира. Ты в порядке? <break:600ms> <emphasis>Отвечай</emphasis>.\n"
          "Кира: Да... наверное.\n")


def _project(c):
    pid = c.post("/api/v1/projects", json={"name": "Runpod"}).json()["id"]
    r = c.post("/api/v1/projects/%s/import" % pid, data={"text": SCRIPT, "fmt": "txt"})
    assert r.status_code == 200, r.text
    return pid, c.get("/api/v1/projects/%s/lines" % pid).json()


def test_queue_generates_with_drama3_text_and_counts_money(data_dir):
    tr = MockRunpodTransport(exec_ms_per_char=40)
    client, be = _rp_client(data_dir, tr)
    with client as c:
        pid, lines = _project(c)
        job = confirmed_generate(c, pid, {"scope": "project"}).json()
        done = _wait(c, job["id"])
        assert done["status"] == "done", done
        assert "RunPod ≈ $" in done["message"]
        texts = [x["body"]["input"]["text"] for x in tr.calls if x["url"].endswith("/run")]
        assert any(t.startswith("[тревожно]") for t in texts)
        assert any("Кира. Ты в порядке? [pause] <emphasis>Отвечай</emphasis>." in t for t in texts)
        assert any("…" in t for t in texts)
        lines = c.get("/api/v1/projects/%s/lines" % pid).json()
        assert all(l["status"] == "ready" and l["audio_path"] for l in lines if l["line_type"] == "dialogue")
        st = c.get("/api/v1/runpod/status").json()
        assert st["backend_active"] and st["requests"] == len(texts) and st["spent_total_usd"] > 0
        assert st["jobs"][job["id"]]["usd"] == pytest.approx(st["spent_total_usd"])
        assert st["jobs"][job["id"]]["status"] == "done"
        logs = c.get("/api/v1/queue/state").json().get("logs") or []
        joined = json.dumps(logs, ensure_ascii=False)
        assert "RunPod: job" in joined and KEY not in joined
        assert "has no voice reference" in joined


def test_queue_stops_at_the_hard_limit(data_dir):
    tr = MockRunpodTransport(exec_ms_per_char=40)
    # first request fits (warm estimate is tiny), the second does not
    client, be = _rp_client(data_dir, tr, runpod_fish_job_limit_usd=0.001, runpod_fish_cold_start_s=0,
                            runpod_fish_boot_overhead_s=0, runpod_fish_est_gpu_s_per_char=0.01,
                            runpod_fish_gpu_price_usd_per_s=0.00034)  # the stop position below depends on it
    with client as c:
        pid, lines = _project(c)
        job = confirmed_generate(c, pid, {"scope": "project"}).json()
        done = _wait(c, job["id"])
        # pc-run-fixes-8: a limit stop is «partial» (not «error»); the lines left are «не
        # отправлено (лимит)», not «ошибка синтеза»
        assert done["status"] == "partial" and "RunPod job spend limit" in done["error"], done
        runs = [x for x in tr.calls if x["url"].endswith("/run")]
        assert len(runs) == 1   # pc8: estimates are reserved before /run (lines go out together)
        after = c.get("/api/v1/projects/%s/lines" % pid).json()
        dlg = [l for l in after if l["line_type"] == "dialogue"]
        pending = [l for l in dlg if (l.get("params") or {}).get("tts_pending") == "limit"]
        ready = [l for l in dlg if l["status"] == "ready"]
        assert len(ready) == len(runs) and len(pending) == len(dlg) - len(runs)
        assert all(l["status"] != "error" for l in pending)
        info = done["limit_info"]
        assert info["done"] == len(runs) and info["total"] == len(dlg) and info["remaining"] == len(pending)
        spent = c.get("/api/v1/runpod/status").json()["jobs"][job["id"]]["usd"]
        # limit + the idle tail (billed after the last request); pc-run-fixes-10 D1: the idle
        # fallback is RunPod's default 60 s (the endpoint's real value is read via GraphQL)
        assert spent <= 0.001 + 60 * 0.00034 + 1e-9


def test_queue_clone_reference_and_fatal_stop(data_dir):
    tr = MockRunpodTransport(fail={"Да": "WEIGHTS_MISSING"})
    client, be = _rp_client(data_dir, tr)
    with client as c:
        pid, lines = _project(c)
        chars = c.get("/api/v1/projects/%s/characters" % pid).json()
        kira = [ch for ch in chars if ch["name"] == "Кира"][0]
        ref_rel = "audio/reference/%s.wav" % kira["id"]
        ref = data_dir / "projects" / pid / ref_rel
        ref.parent.mkdir(parents=True, exist_ok=True)
        _wav(ref)
        vp = dict(kira.get("voice_profile") or {}, reference_audio_path=ref_rel, mode="clone",
                  reference_transcript="Привет, это Кира.")
        assert c.patch("/api/v1/projects/%s/characters/%s" % (pid, kira["id"]), json={"voice_profile": vp}).status_code == 200
        job = confirmed_generate(c, pid, {"scope": "project"}).json()
        done = _wait(c, job["id"])
        runs = [x["body"]["input"] for x in tr.calls if x["url"].endswith("/run")]
        kira_runs = [r for r in runs if "reference_audio" in r]
        assert kira_runs and kira_runs[0]["reference_text"] == ["Привет, это Кира."]
        assert base64.b64decode(kira_runs[0]["reference_audio"][0]) == ref.read_bytes()
        assert done["status"] == "error" and "WEIGHTS_MISSING" in done["error"]
