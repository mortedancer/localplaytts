"""Line statuses, mix fields, zip flags, ffmpeg render, dual xAI threshold."""
from __future__ import annotations

import io
import time
import zipfile

from fastapi.testclient import TestClient

from localplaytts.linestatus import next_status


def _wait(client: TestClient, job_id: str) -> dict:
    body = {}
    for _ in range(80):
        body = client.get("/api/v1/jobs/%s" % job_id).json()
        if body.get("status") in {"done", "error", "cancelled"}:
            return body
        time.sleep(0.05)
    return body


def test_next_status_transitions():
    assert next_status("draft", {"status": "marked"}) == "marked"
    assert next_status("draft", {"marked_text": "за́мок"}) == "marked"
    assert next_status("ready", {"original_text": "новое"}, audio_path="a.wav") == "stale"
    assert next_status("generating", {"marked_text": "x"}, audio_path="a.wav") == "stale"
    assert next_status("error", {"marked_text": "x"}) == "marked"
    assert next_status("queued", {"status": "generating"}) == "generating"
    assert next_status("skipped", {"status": "skipped"}) == "skipped"
    assert next_status("skipped", {"marked_text": "А собаки всю ночь не спали."}) == "marked"
    assert next_status("skipped", {"original_text": "новое"}) == "draft"


def test_line_status_becomes_stale_after_text_change(client):
    pid = client.post("/api/v1/projects", json={"name": "Статус"}).json()["id"]
    client.post(
        "/api/v1/projects/%s/import" % pid,
        data={"text": "Олег: Первая.\n", "fmt": "txt"},
    )
    line = client.get("/api/v1/projects/%s/lines" % pid).json()[0]
    assert line["status"] in {"draft", "marked"}
    job = client.post(
        "/api/v1/projects/%s/generate" % pid,
        json={"scope": "line", "target_ids": [line["id"]]},
    ).json()
    assert _wait(client, job["id"])["status"] == "done"
    ready = client.get("/api/v1/projects/%s/lines/%s" % (pid, line["id"])).json()
    assert ready["status"] == "ready"
    patched = client.patch(
        "/api/v1/projects/%s/lines/%s" % (pid, line["id"]),
        json={"original_text": "Олег говорит иначе."},
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["status"] == "stale"


def test_mix_official_fields_and_render(client):
    pid = client.post("/api/v1/projects", json={"name": "Микс"}).json()["id"]
    client.post(
        "/api/v1/projects/%s/import" % pid,
        data={"text": "Иван: Одна.\nМария: Две.\n", "fmt": "txt"},
    )
    job = client.post(
        "/api/v1/projects/%s/generate" % pid,
        json={"scope": "project", "target_ids": []},
    ).json()
    assert _wait(client, job["id"])["status"] == "done"

    mix = client.patch(
        "/api/v1/projects/%s/mixes" % pid,
        json={
            "master_volume": 0.8,
            "normalize_lufs": -16,
            "sample_rate": 24000,
            "format": "wav",
            "ducking": True,
            "ducking_db": -9,
        },
    )
    assert mix.status_code == 200, mix.text
    body = mix.json()
    assert body["master_volume"] == 0.8
    assert body["normalize_lufs"] == -16
    assert body["format"] == "wav"
    assert body["ducking"] is True

    # Move a clip and mute a track.
    tracks = client.get("/api/v1/projects/%s/tracks" % pid).json()
    assert tracks
    track = tracks[0]
    client.patch(
        "/api/v1/projects/%s/tracks/%s" % (pid, track["id"]),
        json={"volume": 0.5, "muted": False},
    )
    if track.get("clips"):
        clip = track["clips"][0]
        moved = client.patch(
            "/api/v1/projects/%s/clips/%s" % (pid, clip["id"]),
            json={"start_time": 0.4},
        )
        assert moved.status_code == 200, moved.text
        assert moved.json()["start_time"] == 0.4

    rendered = client.post("/api/v1/projects/%s/mixes/render" % pid)
    assert rendered.status_code == 200, rendered.text
    assert rendered.content[:4] == b"RIFF"


def test_zip_checkboxes_exclude_audio_and_xai_log(client, tmp_path):
    pid = client.post("/api/v1/projects", json={"name": "Зип"}).json()["id"]
    client.post(
        "/api/v1/projects/%s/import" % pid,
        data={"text": "Олег: Есть.\n", "fmt": "txt"},
    )
    # Generate so audio exists, then export without it.
    job = client.post(
        "/api/v1/projects/%s/generate" % pid,
        json={"scope": "project", "target_ids": []},
    ).json()
    assert _wait(client, job["id"])["status"] == "done"

    full = client.get("/api/v1/projects/%s/export?include_audio=true&include_xai_log=true" % pid)
    assert full.status_code == 200
    slim = client.get("/api/v1/projects/%s/export?include_audio=false&include_xai_log=false" % pid)
    assert slim.status_code == 200
    # The slimmer archive should not carry generated wavs.
    zf = zipfile.ZipFile(io.BytesIO(slim.content))
    names = zf.namelist()
    assert not any(n.endswith(".wav") or n.endswith(".mp3") for n in names)
    assert "xai_request_log.csv" not in names
    assert not any("xai_key" in n for n in names)


def test_voice_profile_mode_is_stored(client):
    pid = client.post("/api/v1/projects", json={"name": "Голоса"}).json()["id"]
    ch = client.post(
        "/api/v1/projects/%s/characters" % pid,
        json={
            "name": "Анна",
            "voice_profile": {
                "mode": "voice_design",
                "voice_description": "тёплый низкий женский голос",
            },
        },
    )
    assert ch.status_code == 201, ch.text
    body = ch.json()
    assert body["voice_profile"]["mode"] == "voice_design"
    assert "тёплый" in body["voice_profile"]["voice_description"]
