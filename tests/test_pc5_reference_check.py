"""pc-run-fixes-5 #4: voice reference loudness/length check, normalization, and a hint in the
error when a character's lines keep coming out as silence.

pc_run_2711c §11.4: КИРА's reference was replaced by a 13.3 s clip at RMS −36.5 dBFS (peak
−20 dBFS); the Base clone returned 0.16 s of silence (−93 dBFS) for every line, 3 attempts
each, and the error said only «too short / almost silence».
"""
from __future__ import annotations

import math
import time
import wave
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from localplaytts.api.app import create_app
from localplaytts.audio import refcheck
from localplaytts.audio.wavutil import read_pcm16_mono, write_pcm16_mono
from localplaytts.tts.base import TTSResult
from localplaytts.tts.mock import MockTTS

SR = 24000


def _speechy(seconds: float, rms_dbfs: float, peak_over_rms_db: float = 16.5):
    """Voiced-ish signal with a given RMS (dBFS); bursts make the crest factor realistic."""
    n = int(seconds * SR)
    raw = []
    for i in range(n):
        t = i / SR
        env = 0.25 + 0.75 * max(0.0, math.sin(2 * math.pi * 1.7 * t)) ** 6  # syllable bursts
        raw.append(env * (math.sin(2 * math.pi * 160 * t) + 0.5 * math.sin(2 * math.pi * 320 * t)))
    rms = math.sqrt(sum(v * v for v in raw) / n)
    g = 32768 * 10 ** (rms_dbfs / 20) / rms
    return [int(v * g) for v in raw]


def _kira_wav(path: Path) -> Path:
    write_pcm16_mono(path, _speechy(13.3, -36.5), SR)
    return path


# --- analysis --------------------------------------------------------------------------------

def test_kira_reference_is_flagged_quiet(tmp_path):
    chk = refcheck.check_file(_kira_wav(tmp_path / "kira.wav"))
    assert chk["quiet"] and not chk["ok"]
    assert abs(chk["rms_dbfs"] + 36.5) < 0.2 and chk["duration_sec"] == 13.3
    assert any("quiet" in w and "-36.5" in w for w in chk["warnings"])


def test_normal_reference_passes(tmp_path):
    p = tmp_path / "ok.wav"
    write_pcm16_mono(p, _speechy(6.0, -20.0), SR)
    chk = refcheck.check_file(p)
    assert chk["ok"] and chk["warnings"] == []


def test_normalize_reaches_target_without_clipping():
    out, gain = refcheck.normalize(_speechy(5.0, -36.5))
    st = refcheck.analyze(out, SR)
    assert st["peak_dbfs"] <= -0.9
    assert -21.0 <= st["rms_dbfs"] <= -19.0 or st["peak_dbfs"] >= -1.1  # peak-limited is fine
    assert st["rms_dbfs"] >= -30 and gain > 10


def test_short_and_silent_references_warn():
    chk = refcheck.check([0] * (SR * 2), SR)
    assert any("reference length" in w for w in chk["warnings"]) and any("almost no speech" in w for w in chk["warnings"])


# --- API: upload / check / normalize ---------------------------------------------------------

class SilentCloneTTS(MockTTS):
    """What the Base clone did with КИРА's quiet reference: 0.16 s of near-silence."""

    def generate(self, request, dest):
        if (request.voice_profile or {}).get("mode") == "clone":
            write_pcm16_mono(dest, [0] * int(0.16 * SR), SR)
            return TTSResult(path=Path(dest), duration_ms=160, sample_rate=SR, backend=self.name,
                             cache_hit=False, meta={})
        return super().generate(request, dest)


def _client(data_dir, backend=None):
    app = create_app(data_dir=data_dir, tts_backend=backend or MockTTS(),
                     settings_override={"tts_backend": "mock", "tts_validate_enabled": True,
                                        "tts_retry_attempts": 2})
    return TestClient(app)


def _project(c, text="КИРА: Сколько?\nКИРА: Времени, говорю, сколько.\nКИРА: Берег!\nФЁДОР: Без десяти час.\n"):
    pid = c.post("/api/v1/projects", json={"name": "До утра"}).json()["id"]
    c.post("/api/v1/projects/%s/import" % pid, data={"text": text, "fmt": "txt"})
    chars = {ch["name"].upper(): ch for ch in c.get("/api/v1/projects/%s/characters" % pid).json()}
    return pid, chars


def _upload(c, pid, cid, wav: Path, **data):
    with wav.open("rb") as fh:
        return c.post("/api/v1/projects/%s/characters/%s/reference" % (pid, cid),
                      files={"file": ("ref.wav", fh, "audio/wav")},
                      data=dict({"transcript": "Привет! Это проверка голоса."}, **data))


def test_upload_reports_quiet_reference(data_dir, tmp_path):
    with _client(data_dir) as c:
        pid, chars = _project(c)
        r = _upload(c, pid, chars["КИРА"]["id"], _kira_wav(tmp_path / "kira.wav"))
        assert r.status_code == 200, r.text
        chk = r.json()["reference_check"]
        assert chk["quiet"] and chk["rms_dbfs"] < -30 and chk["warnings"]
        assert r.json()["voice_profile"]["reference_sha"]
        again = c.get("/api/v1/projects/%s/characters/%s/reference/check" % (pid, chars["КИРА"]["id"])).json()
        assert again["quiet"] and abs(again["rms_dbfs"] - chk["rms_dbfs"]) < 0.3


def test_upload_with_normalize(data_dir, tmp_path):
    with _client(data_dir) as c:
        pid, chars = _project(c)
        r = _upload(c, pid, chars["КИРА"]["id"], _kira_wav(tmp_path / "kira.wav"), normalize="true")
        chk = r.json()["reference_check"]
        assert chk["normalized"] and chk["rms_dbfs"] >= -21.5 and not chk["quiet"]
        assert chk["rms_dbfs_before"] < -30


def test_normalize_existing_reference_keeps_original(data_dir, tmp_path):
    with _client(data_dir) as c:
        pid, chars = _project(c)
        cid = chars["КИРА"]["id"]
        sha0 = _upload(c, pid, cid, _kira_wav(tmp_path / "kira.wav")).json()["voice_profile"]["reference_sha"]
        r = c.post("/api/v1/projects/%s/characters/%s/reference/normalize" % (pid, cid))
        assert r.status_code == 200, r.text
        res = r.json()
        assert res["normalized"] and not res["quiet"] and res["rms_dbfs_before"] < -30 and res["gain_db"] > 10
        ref_dir = data_dir / "projects" / pid / "audio" / "reference"
        if not ref_dir.exists():  # layout differs? find it
            ref_dir = next(data_dir.rglob("%s.wav" % cid)).parent
        # pc-run-fixes-6 #1: the backup is named by the content of the upload it keeps
        orig = ref_dir / ("%s.orig.%s.wav" % (cid, sha0))
        assert orig.is_file() and refcheck.check_file(orig)["quiet"]
        ch = c.get("/api/v1/projects/%s/characters/%s" % (pid, cid)).json()
        assert ch["voice_profile"]["reference_sha"] != sha0   # cached takes are not reused
        assert c.get("/api/v1/projects/%s/characters/%s/reference/check" % (pid, chars["ФЁДОР"]["id"])).status_code == 404


# --- queue hint ------------------------------------------------------------------------------

def _run(c, pid, scope, ids):
    c.post("/api/v1/projects/%s/generate" % pid, json={"scope": scope, "target_ids": ids})
    end = time.monotonic() + 30
    while time.monotonic() < end:
        jobs = c.get("/api/v1/projects/%s/jobs" % pid).json()
        if jobs and all(j["status"] in ("done", "error", "cancelled") for j in jobs):
            return
        time.sleep(0.1)
    raise AssertionError("queue did not finish")


def _errors(c, pid, name):
    return [l["params"].get("tts_error", "") for l in c.get("/api/v1/projects/%s/lines" % pid).json()
            if l.get("status") == "error" and l["character_id"] == name]


def test_quiet_reference_every_line_silent_error_points_to_reference(data_dir, tmp_path):
    with _client(data_dir, SilentCloneTTS()) as c:
        pid, chars = _project(c)
        kira = chars["КИРА"]["id"]
        _upload(c, pid, kira, _kira_wav(tmp_path / "kira.wav"))
        _run(c, pid, "character", [kira])
        errs = _errors(c, pid, kira)
        assert len(errs) == 3
        for e in errs:
            assert "almost silence" in e or "too short" in e
            assert "Check the voice reference" in e and "quiet" in e and "КИРА" in e.upper()
        assert "Already 3 lines" in errs[-1] or "Already 3 lines" in "".join(errs)
        logs = c.get("/api/v1/queue/state").json()["logs"]
        assert any(x["level"] == "WARN" and "reference" in x["message"] for x in logs)


def test_loud_reference_silent_lines_streak_hint(data_dir, tmp_path):
    loud = tmp_path / "loud.wav"
    write_pcm16_mono(loud, _speechy(6.0, -20.0), SR)
    with _client(data_dir, SilentCloneTTS()) as c:
        pid, chars = _project(c)
        kira = chars["КИРА"]["id"]
        assert not _upload(c, pid, kira, loud).json()["reference_check"]["warnings"]
        _run(c, pid, "character", [kira])
        errs = _errors(c, pid, kira)
        assert len(errs) == 3
        # pc-run-fixes-6 (do_utra #3): the reference passed the check → not «Проверьте референс»
        # first; the first advice is to voice again (a new seed), the streak is still told.
        assert not any(e.startswith("Check the voice reference") for e in errs)
        assert all(e.startswith(("Short line", "Voice the line again")) for e in errs)
        assert all("new seed" in e for e in errs)
        assert any("Already 2 lines" in e for e in errs) and any("Already 3 lines" in e for e in errs)


def test_no_reference_hint_for_ordinary_quality_errors(data_dir):
    """A take that is too LONG is not silence: no reference hint."""
    class LongTTS(MockTTS):
        def generate(self, request, dest):
            write_pcm16_mono(dest, _speechy(30.0, -20.0), SR)
            return TTSResult(path=Path(dest), duration_ms=30000, sample_rate=SR, backend=self.name,
                             cache_hit=False, meta={})

    with _client(data_dir, LongTTS()) as c:
        pid, chars = _project(c, "КИРА: Сколько?\n")
        _run(c, pid, "character", [chars["КИРА"]["id"]])
        errs = _errors(c, pid, chars["КИРА"]["id"])
        assert errs and all("reference" not in e.lower() for e in errs)
