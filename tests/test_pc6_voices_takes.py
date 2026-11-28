"""pc-run-fixes-6: voice preview in all three modes (blocker 1), «no voice» check and the
generate gate (no silent fallback to the first speaker), takes history + picking a previous
take, the uploaded reference's own file name."""
from __future__ import annotations

import time
from pathlib import Path

from fastapi.testclient import TestClient

from localplaytts.api.app import PREVIEW_PHRASE, create_app
from localplaytts.audio.wavutil import write_pcm16_mono
from localplaytts.tts.mock import MockTTS

from tests.test_pc5_reference_check import SR, _speechy
from tests.conftest import RU_HEADERS, api_detail

TEXT = "Сцена 1\nАнна: Доброе утро.\nБорис: Вскипел.\nВера: А мне никто не налил.\n"


RecordingTTS = MockTTS  # MockTTS keeps .requests


def _setup(data_dir, backend=None):
    c = TestClient(create_app(data_dir=data_dir, tts_backend=backend or MockTTS(),
                              settings_override={"tts_backend": "mock"}))
    c.__enter__()
    pid = c.post("/api/v1/projects", json={"name": "Кухня"}).json()["id"]
    c.post("/api/v1/projects/%s/import" % pid, data={"text": TEXT, "fmt": "txt"})
    chars = {ch["name"]: ch["id"] for ch in c.get("/api/v1/projects/%s/characters" % pid).json()}
    return c, pid, chars


def _voice(c, pid, cid, **vp):
    r = c.patch("/api/v1/projects/%s/characters/%s" % (pid, cid), json={"voice_profile": vp})
    assert r.status_code == 200, r.text


def _upload(c, pid, cid, tmp_path, name="Борис_утро.wav"):
    wav = tmp_path / "ref.wav"
    write_pcm16_mono(wav, _speechy(6.0, -20.0), SR)
    with wav.open("rb") as fh:
        r = c.post("/api/v1/projects/%s/characters/%s/reference" % (pid, cid),
                   files={"file": (name, fh, "audio/wav")}, data={"transcript": "Проверка."})
    assert r.status_code == 200, r.text
    return r.json()


def _wait_jobs(c, pid):
    end = time.monotonic() + 20
    while time.monotonic() < end:
        jobs = c.get("/api/v1/projects/%s/jobs" % pid).json()
        if jobs and all(j["status"] in ("done", "error", "cancelled") for j in jobs):
            return
        time.sleep(0.05)
    raise AssertionError("queue did not finish")


# --- preview, all three modes ----------------------------------------------------------------

def test_preview_three_modes_same_phrase(data_dir, tmp_path):
    tts = RecordingTTS()
    c, pid, ch = _setup(data_dir, tts)
    try:
        urls = []
        r = c.post("/api/v1/tts/preview", json={"mode": "custom_voice", "speaker": "Vivian",
                                                 "project_id": pid, "character_id": ch["Анна"]})
        assert r.status_code == 200, r.text
        urls.append(r.json()["url"])
        r = c.post("/api/v1/tts/preview", json={"mode": "voice_design", "voice_description": "тёплый женский голос",
                                                 "project_id": pid, "character_id": ch["Вера"]})
        assert r.status_code == 200, r.text
        urls.append(r.json()["url"])
        _upload(c, pid, ch["Борис"], tmp_path)
        r = c.post("/api/v1/tts/preview", json={"mode": "clone", "project_id": pid, "character_id": ch["Борис"]}, headers=RU_HEADERS)
        assert r.status_code == 200, r.text
        urls.append(r.json()["url"])
        assert len(set(urls)) == 3
        for u in urls:
            a = c.get(u)
            assert a.status_code == 200 and a.content[:4] == b"RIFF"
        reqs = tts.requests[-3:]
        assert {r.text for r in reqs} == {PREVIEW_PHRASE}
        assert reqs[0].voice_profile["qwen_speaker"] == "Vivian" and reqs[0].speaker == "Vivian"
        assert reqs[1].voice_description == "тёплый женский голос" and reqs[1].speaker is None
        assert reqs[2].reference_audio is not None and Path(reqs[2].reference_audio).is_file()
        assert len({r.seed for r in reqs}) == 1          # same seed: a fair comparison
    finally:
        c.__exit__(None, None, None)


def test_preview_refuses_without_what_the_mode_needs(data_dir):
    c, pid, ch = _setup(data_dir)
    try:
        r = c.post("/api/v1/tts/preview", json={"mode": "clone", "project_id": pid, "character_id": ch["Борис"]}, headers=RU_HEADERS)
        assert r.status_code == 422 and "образец" in api_detail(r)
        r = c.post("/api/v1/tts/preview", json={"mode": "voice_design", "voice_description": "  "}, headers=RU_HEADERS)
        assert r.status_code == 422 and "опишите" in api_detail(r)
        # the voices library call stays as it was: a speaker, file named by speaker
        r = c.post("/api/v1/tts/preview", json={"speaker": "Ryan"})
        assert r.status_code == 200 and r.json()["url"] == "/api/v1/tts/preview/Ryan"
    finally:
        c.__exit__(None, None, None)


def test_preview_uses_unsaved_overrides_over_saved_profile(data_dir):
    tts = RecordingTTS()
    c, pid, ch = _setup(data_dir, tts)
    try:
        _voice(c, pid, ch["Анна"], mode="custom_voice", qwen_speaker="Ryan")
        c.post("/api/v1/tts/preview", json={"project_id": pid, "character_id": ch["Анна"], "speaker": "Serena"})
        assert tts.requests[-1].speaker == "Serena"
    finally:
        c.__exit__(None, None, None)


# --- «no voice» -------------------------------------------------------------------------------

def test_voice_check_and_generate_gate(data_dir, tmp_path):
    c, pid, ch = _setup(data_dir)
    try:
        rows = {r["name"]: r for r in c.get("/api/v1/projects/%s/voice-check" % pid, headers=RU_HEADERS).json()}
        assert not rows["Анна"]["ok"] and rows["Анна"]["problem"] == "не выбран готовый голос"
        _voice(c, pid, ch["Анна"], mode="custom_voice", qwen_speaker="Vivian")
        _voice(c, pid, ch["Борис"], mode="clone")
        _voice(c, pid, ch["Вера"], mode="voice_design")
        rows = {r["name"]: r for r in c.get("/api/v1/projects/%s/voice-check" % pid, headers=RU_HEADERS).json()}
        assert rows["Анна"]["ok"] and rows["Анна"]["lines"] == 1
        assert rows["Борис"]["problem"] == "нет образца для клона"
        assert rows["Вера"]["problem"] == "нет описания голоса"

        scene = c.get("/api/v1/projects/%s/scenes" % pid).json()[0]["id"]
        r = c.post("/api/v1/projects/%s/generate" % pid,
                   json={"scope": "scene", "target_ids": [scene], "require_voice": True},
                   headers=RU_HEADERS)
        assert r.status_code == 409
        d = r.json()["detail"]
        assert {m["name"] for m in d["characters"]} == {"Борис", "Вера"} and "2 персонажей" in d["message"]
        assert c.get("/api/v1/projects/%s/jobs" % pid).json() == []      # nothing was queued
        # Анна alone is fine
        r = c.post("/api/v1/projects/%s/generate" % pid,
                   json={"scope": "character", "target_ids": [ch["Анна"]], "require_voice": True})
        assert r.status_code == 200, r.text
        _upload(c, pid, ch["Борис"], tmp_path)
        _voice(c, pid, ch["Вера"], mode="voice_design", voice_description="низкий голос")
        r = c.post("/api/v1/projects/%s/generate" % pid,
                   json={"scope": "scene", "target_ids": [scene], "require_voice": True})
        assert r.status_code == 200, r.text
        # without the flag (API/old clients) nothing changes
        r = c.post("/api/v1/projects/%s/generate" % pid, json={"scope": "project", "target_ids": []})
        assert r.status_code == 200
    finally:
        c.__exit__(None, None, None)


def test_reference_keeps_user_file_name(data_dir, tmp_path):
    c, pid, ch = _setup(data_dir)
    try:
        vp = _upload(c, pid, ch["Борис"], tmp_path, name="Борис_утро.wav")["voice_profile"]
        assert vp["reference_filename"] == "Борис_утро.wav"
        assert vp["reference_audio_path"].endswith("%s.wav" % ch["Борис"])
    finally:
        c.__exit__(None, None, None)


# --- takes ------------------------------------------------------------------------------------

def test_takes_are_kept_and_can_be_picked(data_dir):
    c, pid, ch = _setup(data_dir)
    try:
        lid = c.get("/api/v1/projects/%s/lines" % pid).json()[0]["id"]
        paths = []
        for i in range(7):
            c.post("/api/v1/projects/%s/generate" % pid,
                   json={"scope": "line", "target_ids": [lid], "force": True})
            _wait_jobs(c, pid)
            paths.append(c.get("/api/v1/projects/%s/lines/%s" % (pid, lid)).json()["audio_path"])
        line = c.get("/api/v1/projects/%s/lines/%s" % (pid, lid)).json()
        takes = line["params"]["takes"]
        assert [t["audio_path"] for t in takes] == list(reversed(paths))[:5]
        proj = data_dir / "projects" / pid
        assert all((proj / t["audio_path"]).is_file() for t in takes)
        assert not (proj / paths[0]).exists() and not (proj / paths[1]).exists()   # beyond 5: removed
        assert all(t.get("created_at") and t.get("duration_sec") for t in takes)
        older = takes[3]["audio_path"]
        a = c.get("/api/v1/projects/%s/lines/%s/takes/audio" % (pid, lid), params={"path": older})
        assert a.status_code == 200 and a.content[:4] == b"RIFF"
        assert c.get("/api/v1/projects/%s/lines/%s/takes/audio" % (pid, lid),
                     params={"path": "../../secrets/x"}).status_code == 404
        r = c.post("/api/v1/projects/%s/lines/%s/takes/select" % (pid, lid), json={"audio_path": older})
        assert r.status_code == 200, r.text
        assert r.json()["audio_path"] == older and r.json()["status"] == "ready"
        tracks = c.get("/api/v1/projects/%s/tracks" % pid).json()
        assert [cl["audio_path"] for t in tracks for cl in t.get("clips") or [] if cl["line_id"] == lid] == [older]
        assert c.post("/api/v1/projects/%s/lines/%s/takes/select" % (pid, lid),
                      json={"audio_path": "audio/clips/nope.wav"}).status_code == 404
        # a new take after picking: the picked one is not duplicated
        c.post("/api/v1/projects/%s/generate" % pid, json={"scope": "line", "target_ids": [lid], "force": True})
        _wait_jobs(c, pid)
        takes = c.get("/api/v1/projects/%s/lines/%s" % (pid, lid)).json()["params"]["takes"]
        ap = [t["audio_path"] for t in takes]
        assert len(ap) == len(set(ap)) == 5 and older in ap
    finally:
        c.__exit__(None, None, None)


def test_delete_character_only_without_lines(data_dir):
    c, pid, ch = _setup(data_dir)
    try:
        extra = c.post("/api/v1/projects/%s/characters" % pid, json={"name": "Рассказчик"}).json()["id"]
        assert c.delete("/api/v1/projects/%s/characters/%s" % (pid, ch["Анна"])).status_code == 409
        assert c.delete("/api/v1/projects/%s/characters/%s" % (pid, extra)).status_code == 204
        names = [x["name"] for x in c.get("/api/v1/projects/%s/characters" % pid).json()]
        assert "Рассказчик" not in names and "Анна" in names
        assert c.delete("/api/v1/projects/%s/characters/%s" % (pid, extra)).status_code == 404
    finally:
        c.__exit__(None, None, None)


def test_demo_characters_have_voices_and_pass_the_gate(data_dir):
    c = TestClient(create_app(data_dir=data_dir, tts_backend=MockTTS(),
                              settings_override={"tts_backend": "mock"}))
    with c:
        pid = c.post("/api/v1/demo/cherry-orchard").json()["id"]
        rows = c.get("/api/v1/projects/%s/voice-check" % pid).json()
        rows = rows.get("characters", rows) if isinstance(rows, dict) else rows
        assert rows and all(r["ok"] for r in rows), rows
        speakers = {ch["voice_profile"].get("qwen_speaker") for ch in c.get("/api/v1/projects/%s/characters" % pid).json()}
        assert None not in speakers and len(speakers) > 1


def test_assign_clone_copies_reference_and_transcript(data_dir, tmp_path):
    c, pid, chars = _setup(data_dir)
    try:
        _upload(c, pid, chars["Борис"], tmp_path)
        c.patch("/api/v1/projects/%s/characters/%s" % (pid, chars["Борис"]),
                json={"voice_profile": {**c.get("/api/v1/projects/%s/characters/%s" % (pid, chars["Борис"])).json()["voice_profile"],
                                        "reference_transcript": "Вскипел, садись."}})
        other = c.post("/api/v1/projects", json={"name": "Другая"}).json()["id"]
        c.post("/api/v1/projects/%s/import" % other, data={"text": "Сцена 1\nДед: Ну.\n", "fmt": "txt"})
        ded = c.get("/api/v1/projects/%s/characters" % other).json()[0]
        r = c.post("/api/v1/projects/%s/characters/%s/reference/copy-from" % (other, ded["id"]),
                   json={"project_id": pid, "character_id": chars["Борис"]})
        assert r.status_code == 200, r.text
        vp = r.json()["voice_profile"]
        assert vp["mode"] == "clone" and vp["reference_transcript"] == "Вскипел, садись."
        assert vp["reference_filename"] == "Борис_утро.wav"
        assert c.get("/api/v1/projects/%s/characters/%s/reference" % (other, ded["id"])).status_code == 200
        check = c.get("/api/v1/projects/%s/voice-check" % other).json()
        rows = check.get("characters", check) if isinstance(check, dict) else check
        assert all(row["ok"] for row in rows)
        # a source without a reference is refused
        r = c.post("/api/v1/projects/%s/characters/%s/reference/copy-from" % (other, ded["id"]),
                   json={"project_id": pid, "character_id": chars["Анна"]})
        assert r.status_code == 404
    finally:
        c.__exit__(None, None, None)
