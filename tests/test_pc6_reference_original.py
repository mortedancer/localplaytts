"""pc-run-fixes-6 #1: normalization keeps the ORIGINAL of the current upload.

pc_run_2711c §12.7.1: fixes-5 wrote <id>.orig.wav only if it did not exist, so after
upload A → normalize → upload B → normalize the «original» was still A. Now the backup is
<id>.orig.<sha12>.wav (sha of that upload), voice_profile.reference_original_path points at
the backup of the current reference, and .../reference/restore-original puts it back."""
from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from localplaytts.api.app import create_app
from localplaytts.audio import refcheck
from localplaytts.audio.wavutil import write_pcm16_mono
from localplaytts.tts.mock import MockTTS

from tests.test_pc5_reference_check import SR, _speechy


def _wav(path: Path, rms: float) -> Path:
    write_pcm16_mono(path, _speechy(6.0, rms), SR)
    return path


def _client(data_dir):
    return TestClient(create_app(data_dir=data_dir, tts_backend=MockTTS(),
                                 settings_override={"tts_backend": "mock"}))


def _setup(c):
    pid = c.post("/api/v1/projects", json={"name": "Реф"}).json()["id"]
    c.post("/api/v1/projects/%s/import" % pid, data={"text": "КИРА: Сколько?\nФЁДОР: Час.\n", "fmt": "txt"})
    chars = {ch["name"].upper(): ch["id"] for ch in c.get("/api/v1/projects/%s/characters" % pid).json()}
    return pid, chars["КИРА"]


def _upload(c, pid, cid, wav, normalize=False):
    with wav.open("rb") as fh:
        r = c.post("/api/v1/projects/%s/characters/%s/reference" % (pid, cid),
                   files={"file": ("ref.wav", fh, "audio/wav")},
                   data={"transcript": "Проверка.", "normalize": "true" if normalize else "false"})
    assert r.status_code == 200, r.text
    return r.json()


def _vp(c, pid, cid):
    return c.get("/api/v1/projects/%s/characters/%s" % (pid, cid)).json()["voice_profile"]


def _orig_rms(data_dir, pid, vp):
    return refcheck.check_file(data_dir / "projects" / pid / vp["reference_original_path"])["rms_dbfs"]


def test_upload_normalize_twice_keeps_each_uploads_original(data_dir, tmp_path):
    with _client(data_dir) as c:
        pid, cid = _setup(c)
        a = _upload(c, pid, cid, _wav(tmp_path / "a.wav", -36.0), normalize=True)
        assert a["reference_check"]["normalized"] and a["reference_check"]["original_file"].startswith(cid + ".orig.")
        vp_a = a["voice_profile"]
        assert abs(_orig_rms(data_dir, pid, vp_a) + 36.0) < 0.5
        b = _upload(c, pid, cid, _wav(tmp_path / "b.wav", -42.0), normalize=True)
        vp_b = b["voice_profile"]
        assert vp_b["reference_original_path"] != vp_a["reference_original_path"]
        assert abs(_orig_rms(data_dir, pid, vp_b) + 42.0) < 0.5      # B's original, not A's
        assert (data_dir / "projects" / pid / vp_a["reference_original_path"]).is_file()  # A's kept too


def test_upload_then_button_normalize_backs_up_the_new_upload(data_dir, tmp_path):
    with _client(data_dir) as c:
        pid, cid = _setup(c)
        _upload(c, pid, cid, _wav(tmp_path / "a.wav", -36.0))
        assert "reference_original_path" not in _vp(c, pid, cid)
        assert c.post("/api/v1/projects/%s/characters/%s/reference/normalize" % (pid, cid)).status_code == 200
        assert abs(_orig_rms(data_dir, pid, _vp(c, pid, cid)) + 36.0) < 0.5
        _upload(c, pid, cid, _wav(tmp_path / "b.wav", -42.0))          # B, not normalized
        assert "reference_original_path" not in _vp(c, pid, cid)       # no stale pointer to A
        r = c.post("/api/v1/projects/%s/characters/%s/reference/normalize" % (pid, cid)).json()
        vp = _vp(c, pid, cid)
        assert vp["reference_original_path"].endswith(r["original_file"])
        assert abs(_orig_rms(data_dir, pid, vp) + 42.0) < 0.5          # B's original


def test_second_normalize_keeps_pointing_at_the_real_original(data_dir, tmp_path):
    with _client(data_dir) as c:
        pid, cid = _setup(c)
        _upload(c, pid, cid, _wav(tmp_path / "a.wav", -40.0), normalize=True)
        first = _vp(c, pid, cid)["reference_original_path"]
        assert c.post("/api/v1/projects/%s/characters/%s/reference/normalize" % (pid, cid)).status_code == 200
        vp = _vp(c, pid, cid)
        assert vp["reference_original_path"] == first and abs(_orig_rms(data_dir, pid, vp) + 40.0) < 0.5


def test_restore_original(data_dir, tmp_path):
    with _client(data_dir) as c:
        pid, cid = _setup(c)
        up = _upload(c, pid, cid, _wav(tmp_path / "a.wav", -38.0), normalize=True)
        sha_norm = up["voice_profile"]["reference_sha"]
        url = "/api/v1/projects/%s/characters/%s/reference/restore-original" % (pid, cid)
        r = c.post(url)
        assert r.status_code == 200, r.text
        assert abs(r.json()["rms_dbfs"] + 38.0) < 0.5 and r.json()["quiet"]
        vp = _vp(c, pid, cid)
        assert vp["reference_sha"] != sha_norm and "reference_original_path" not in vp
        chk = c.get("/api/v1/projects/%s/characters/%s/reference/check" % (pid, cid)).json()
        assert abs(chk["rms_dbfs"] + 38.0) < 0.5
        assert c.post(url).status_code == 404


def test_normalize_file_default_backup_is_content_named(tmp_path):
    p = _wav(tmp_path / "x.wav", -37.0)
    sha = refcheck.file_digest(p)
    res = refcheck.normalize_file(p)
    assert res["original_file"] == "x.orig.%s.wav" % sha and (tmp_path / res["original_file"]).is_file()


# --- pc-run-fixes-6 #2: the reference hint comes first, the generic advice after it ----------

def test_silence_hint_is_first_line_then_general_tips(data_dir, tmp_path):
    from tests.test_pc5_reference_check import SilentCloneTTS, _errors, _kira_wav, _project, _run
    from tests.test_pc5_reference_check import _client as pc5_client, _upload as pc5_upload

    with pc5_client(data_dir, SilentCloneTTS()) as c:
        pid, chars = _project(c)
        kira = chars["КИРА"]["id"]
        pc5_upload(c, pid, kira, _kira_wav(tmp_path / "kira.wav"))
        _run(c, pid, "character", [kira])
        errs = _errors(c, pid, kira)
        assert len(errs) == 3
        for e in errs:
            first, rest = e.split("\n", 1)
            assert first.startswith("Проверьте референс голоса") and "тихий" in first
            assert rest.startswith("Общие советы:") and "Попробуйте другой seed" in rest
