"""pc-run-fixes-6 D — the maintainer's «До утра» defects (do_utra_scene1/REPORT.md §6), end to end on the API.

#1 «Озвучить» again on a failed line starts from a new base seed (not the same 3 bad takes);
   a line's own seed stays. #2 noisy reference → warning + «Очистить от шума» with a backup.
#3 «Проверьте референс» only when the reference failed its check. #4 a 31 s recording → 422
with the best 12 s + peaks, then trim. #5 the maintainer's exact .orig flow."""
from __future__ import annotations

import random
import time
from pathlib import Path

from fastapi.testclient import TestClient

from localplaytts.api.app import create_app
from localplaytts.audio import refcheck
from localplaytts.audio.wavutil import write_pcm16_mono
from localplaytts.tts.mock import MockTTS
from localplaytts.tts.validate import retry_seed

from tests.test_pc5_reference_check import SR, _speechy
from tests.test_tts_validate_seed import ScriptedBackend
from tests.conftest import RU_HEADERS, api_detail


def _wait(c, pid, n=1):
    end = time.monotonic() + 30
    while time.monotonic() < end:
        jobs = c.get("/api/v1/projects/%s/jobs" % pid).json()
        if len(jobs) >= n and all(j["status"] in ("done", "error", "cancelled", "partial") for j in jobs):
            return sorted(jobs, key=lambda j: j.get("created_at") or "")
        time.sleep(0.05)
    raise AssertionError("queue did not finish")


def _project(c, text="КИРА: Сколько?\nФЁДОР: Час, наверное, или полтора, не помню уже.\n"):
    pid = c.post("/api/v1/projects", json={"name": "До утра"}).json()["id"]
    c.post("/api/v1/projects/%s/import" % pid, data={"text": text, "fmt": "txt"})
    chars = {ch["name"].upper(): ch["id"] for ch in c.get("/api/v1/projects/%s/characters" % pid).json()}
    for cid in chars.values():
        c.patch("/api/v1/projects/%s/characters/%s" % (pid, cid), json={"voice_profile": {"mode": "custom_voice", "qwen_speaker": "Ryan"}})
    return pid, chars


def _upload(c, pid, cid, path, headers=None, **data):
    with Path(path).open("rb") as fh:
        return c.post("/api/v1/projects/%s/characters/%s/reference" % (pid, cid),
                      files={"file": (Path(path).name, fh, "audio/wav")},
                      data=dict({"transcript": "Проверка."}, **{k: str(v).lower() if isinstance(v, bool) else str(v) for k, v in data.items()}),
                      headers=headers)


def _noisy(seconds, speech_db, noise_db, seed=3):
    rnd = random.Random(seed)
    sp = _speechy(seconds, speech_db)
    amp = 32768 * 10 ** (noise_db / 20)
    return [max(-32768, min(32767, int(v + rnd.gauss(0, amp)))) for v in sp]


# --- #1 -------------------------------------------------------------------------------------------

def test_revoice_failed_line_uses_new_base_seed_but_own_seed_is_kept(data_dir):
    kira_text = "Сколько?"
    be = ScriptedBackend(always_bad_texts=())
    with TestClient(create_app(data_dir=data_dir, tts_backend=be, settings_override={"tts_backend": "mock", "tts_retry_attempts": 2})) as c:
        pid, ch = _project(c)
        line = next(l for l in c.get("/api/v1/projects/%s/lines" % pid).json() if l["character_id"] == ch["КИРА"])
        be.always_bad = {t for t in [kira_text]}
        c.post("/api/v1/projects/%s/generate" % pid, json={"scope": "line", "target_ids": [line["id"]]})
        _wait(c, pid, 1)
        first = [s for t, s in be.calls if kira_text in t]
        assert len(first) == 3 and first == [retry_seed(first[0], a) for a in range(3)]
        be.calls.clear()
        c.post("/api/v1/projects/%s/generate" % pid, json={"scope": "line", "target_ids": [line["id"]], "force": True})
        _wait(c, pid, 2)
        second = [s for t, s in be.calls if kira_text in t]
        assert len(second) == 3 and not set(second) & set(first)   # not the same 3 bad takes again
        # the user's own seed: same seed → same take, always
        c.patch("/api/v1/projects/%s/lines/%s" % (pid, line["id"]), json={"seed": 777})
        be.calls.clear()
        c.post("/api/v1/projects/%s/generate" % pid, json={"scope": "line", "target_ids": [line["id"]], "force": True})
        _wait(c, pid, 3)
        assert [s for t, s in be.calls if kira_text in t][0] == 777


# --- #2 / #3 --------------------------------------------------------------------------------------

def test_noisy_reference_warns_and_denoise_backs_up(data_dir, tmp_path):
    wav = tmp_path / "kira_noisy.wav"
    write_pcm16_mono(wav, _noisy(12.0, -22.0, -40.0), SR)   # ≈ 18 dB speech over noise, loud enough
    with TestClient(create_app(data_dir=data_dir, tts_backend=MockTTS(), settings_override={"tts_backend": "mock"})) as c:
        pid, ch = _project(c)
        r = _upload(c, pid, ch["КИРА"], wav)
        assert r.status_code == 200, r.text
        chk = r.json()["reference_check"]
        assert chk["noisy"] and not chk["quiet"] and any("noisy" in w for w in chk["warnings"])
        d = c.post("/api/v1/projects/%s/characters/%s/reference/denoise" % (pid, ch["КИРА"]))
        assert d.status_code == 200, d.text
        body = d.json()
        assert body["snr_db"] > chk["snr_db"] + 5
        vp = c.get("/api/v1/projects/%s/characters/%s" % (pid, ch["КИРА"])).json()["voice_profile"]
        orig = data_dir / "projects" / pid / vp["reference_original_path"]
        assert orig.is_file() and abs(refcheck.check_file(orig)["snr_db"] - chk["snr_db"]) < 1.0


def test_silence_hint_mentions_reference_only_when_it_failed(data_dir, tmp_path):
    good = tmp_path / "good.wav"
    write_pcm16_mono(good, _speechy(8.0, -20.0), SR)
    quiet = tmp_path / "quiet.wav"
    write_pcm16_mono(quiet, _speechy(8.0, -40.0), SR)
    be = ScriptedBackend(always_bad_texts=("Сколько?",))
    with TestClient(create_app(data_dir=data_dir, tts_backend=be, settings_override={"tts_backend": "mock", "tts_retry_attempts": 1})) as c:
        pid, ch = _project(c)
        kira = ch["КИРА"]
        c.patch("/api/v1/projects/%s/characters/%s" % (pid, kira), json={"voice_profile": {"mode": "clone"}})
        assert _upload(c, pid, kira, good).status_code == 200
        line = next(l for l in c.get("/api/v1/projects/%s/lines" % pid).json() if l["character_id"] == kira)
        c.post("/api/v1/projects/%s/generate" % pid, json={"scope": "line", "target_ids": [line["id"]]})
        _wait(c, pid, 1)
        err = c.get("/api/v1/projects/%s/lines/%s" % (pid, line["id"])).json()["params"]["tts_error"]
        assert "Check the voice reference" not in err and "new seed" in err
        assert _upload(c, pid, kira, quiet).status_code == 200
        c.post("/api/v1/projects/%s/generate" % pid, json={"scope": "line", "target_ids": [line["id"]], "force": True})
        _wait(c, pid, 2)
        err = c.get("/api/v1/projects/%s/lines/%s" % (pid, line["id"])).json()["params"]["tts_error"]
        assert err.startswith("Check the voice reference") and "quiet" in err


# --- #4 -------------------------------------------------------------------------------------------

def test_long_recording_offers_best_window_then_trims(data_dir, tmp_path):
    wav = tmp_path / "clip_31s.wav"
    samples = [0] * (SR * 8) + _speechy(14.0, -24.0) + _noisy(9.0, -40.0, -55.0)  # speech 8–22 s
    write_pcm16_mono(wav, samples, SR)
    with TestClient(create_app(data_dir=data_dir, tts_backend=MockTTS(), settings_override={"tts_backend": "mock"})) as c:
        pid, ch = _project(c)
        r = _upload(c, pid, ch["КИРА"], wav)
        assert r.status_code == 422
        det = r.json()["detail"]
        assert det["too_long"] and 30.5 < det["duration_sec"] < 31.5 and len(det["peaks"]) > 50
        a, b = det["suggested"]["start"], det["suggested"]["end"]
        assert 7.5 <= a and b <= 22.5 and 3 <= b - a <= 15
        ok = _upload(c, pid, ch["КИРА"], wav, trim_start=a, trim_end=b)
        assert ok.status_code == 200, ok.text
        vp = ok.json()["voice_profile"]
        assert abs(refcheck.check_file(data_dir / "projects" / pid / vp["reference_audio_path"])["duration_sec"] - (b - a)) < 0.1
        auto = _upload(c, pid, ch["КИРА"], wav, trim_auto=True)
        assert auto.status_code == 200, auto.text
        bad = _upload(c, pid, ch["КИРА"], wav, trim_start=0, trim_end=20, headers=RU_HEADERS)
        assert bad.status_code == 422 and "нужно от 3 до 15" in api_detail(bad)


# --- #5 -------------------------------------------------------------------------------------------

def test_tims_orig_flow(data_dir, tmp_path):
    """do_utra §1: upload A (quiet) → «Нормализовать» → upload B (the cleaned take, already loud) →
    (button offers no restore of A) → «Очистить от шума» on B → «Вернуть» gives B, never A."""
    a = tmp_path / "kira_ref_A.wav"
    write_pcm16_mono(a, _noisy(12.0, -37.0, -55.0), SR)
    b = tmp_path / "kira_ref_A_dn.wav"
    write_pcm16_mono(b, _noisy(12.0, -21.0, -43.0, seed=9), SR)
    base = "/api/v1/projects/%s/characters/%s/reference"
    with TestClient(create_app(data_dir=data_dir, tts_backend=MockTTS(), settings_override={"tts_backend": "mock"})) as c:
        pid, ch = _project(c)
        kira = ch["КИРА"]
        url = base % (pid, kira)
        assert _upload(c, pid, kira, a).status_code == 200
        assert c.post(url + "/normalize").status_code == 200
        vp = c.get("/api/v1/projects/%s/characters/%s" % (pid, kira)).json()["voice_profile"]
        orig_a = vp["reference_original_path"]
        assert abs(refcheck.check_file(data_dir / "projects" / pid / orig_a)["rms_dbfs"] + 37.0) < 1.0
        up_b = _upload(c, pid, kira, b)
        assert up_b.status_code == 200
        vp = up_b.json()["voice_profile"]
        assert "reference_original_path" not in vp                 # no stale A
        assert c.post(url + "/restore-original").status_code == 404
        sha_b = vp["reference_sha"]
        assert c.post(url + "/denoise").status_code == 200
        vp = c.get("/api/v1/projects/%s/characters/%s" % (pid, kira)).json()["voice_profile"]
        assert vp["reference_original_path"] != orig_a
        r = c.post(url + "/restore-original")
        assert r.status_code == 200
        vp = c.get("/api/v1/projects/%s/characters/%s" % (pid, kira)).json()["voice_profile"]
        assert vp["reference_sha"] == sha_b                         # B is back, not A
