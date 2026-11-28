"""pc-run-fixes-7 D8: POST /projects/{id}/import no longer silently wipes a voiced project.
«Добавить сцены в проект» (mode=append) adds scenes at the end or after a chosen scene, maps
speakers to existing characters (voices kept) and keeps every existing scene, line and take.
A replace over voiced takes needs confirm_replace. MOCK ONLY."""
from __future__ import annotations

import time

from fastapi.testclient import TestClient

from localplaytts.api.app import create_app
from localplaytts.tts.mock import MockTTS

S1 = "Сцена 1\nКира: Это румяна, Федь. Круглые.\nФёдор: Пудру.\n"
S2 = "Сцена 2\nКира: Ты опять не спишь?\nЛена: Я пошла.\n"
S3 = "Сцена 3\nФЁДОР: Утро.\n"


def _wait(c, pid):
    end = time.monotonic() + 30
    while time.monotonic() < end:
        jobs = c.get("/api/v1/projects/%s/jobs" % pid).json()
        if jobs and all(j["status"] in ("done", "error", "cancelled", "partial") for j in jobs):
            return jobs
        time.sleep(0.05)
    raise AssertionError("queue did not finish")


def test_append_keeps_scenes_takes_voices_and_maps_characters(data_dir):
    with TestClient(create_app(data_dir=data_dir, tts_backend=MockTTS(), settings_override={"tts_backend": "mock"})) as c:
        pid = c.post("/api/v1/projects", json={"name": "До утра"}).json()["id"]
        assert c.post("/api/v1/projects/%s/import" % pid, data={"text": S1, "fmt": "txt"}).status_code == 200
        ch = {x["name"]: x for x in c.get("/api/v1/projects/%s/characters" % pid).json()}
        c.patch("/api/v1/projects/%s/characters/%s" % (pid, ch["Кира"]["id"]),
                json={"voice_profile": {"mode": "custom_voice", "qwen_speaker": "Vivian"}})
        c.post("/api/v1/projects/%s/generate" % pid, json={"scope": "project", "target_ids": []})
        _wait(c, pid)
        before = {ln["id"]: ln for ln in c.get("/api/v1/projects/%s/lines" % pid).json()}
        voiced = {k: v["audio_path"] for k, v in before.items() if v["audio_path"]}
        assert len(voiced) == 2
        s1 = c.get("/api/v1/projects/%s/scenes" % pid).json()[0]
        clips_before = {(x["id"], x["start_time"], x["audio_path"]) for x in c.get("/api/v1/projects/%s/clips" % pid).json()}
        assert len(clips_before) == 2

        # replace over voiced takes: refused with what would be lost
        r = c.post("/api/v1/projects/%s/import" % pid, data={"text": S2, "fmt": "txt"})
        assert r.status_code == 409 and r.json()["detail"]["voiced"] == 2
        assert set(ln["id"] for ln in c.get("/api/v1/projects/%s/lines" % pid).json()) == set(before)

        # append at the end
        r = c.post("/api/v1/projects/%s/import" % pid, data={"text": S2, "fmt": "txt", "mode": "append"})
        assert r.status_code == 200, r.text
        out = r.json()["appended"]
        assert out["characters_matched"] == ["Кира"] and out["characters_added"] == ["Лена"] and out["lines_added"] == 2
        # append «after scene 1» → goes between 1 and 2; speaker case-insensitive
        r = c.post("/api/v1/projects/%s/import" % pid, data={"text": S3, "fmt": "txt", "mode": "append", "after_scene_id": s1["id"]})
        assert r.status_code == 200 and r.json()["appended"]["characters_matched"] == ["Фёдор"]
        titles = [s["title"] for s in c.get("/api/v1/projects/%s/scenes" % pid).json()]
        assert titles == ["Сцена 1", "Сцена 3", "Сцена 2"]

        after = {ln["id"]: ln for ln in c.get("/api/v1/projects/%s/lines" % pid).json()}
        for lid, old in before.items():                                    # existing lines and takes intact
            assert after[lid]["audio_path"] == old["audio_path"] and after[lid]["params"].get("takes") == old["params"].get("takes")
            assert after[lid]["scene_id"] == s1["id"]
        for path in voiced.values():
            assert (data_dir / "projects" / pid / path).is_file() or any((data_dir).rglob(path.rsplit("/", 1)[-1]))
        chars = {x["name"]: x for x in c.get("/api/v1/projects/%s/characters" % pid).json()}
        assert set(chars) == {"Кира", "Фёдор", "Лена"} and chars["Кира"]["id"] == ch["Кира"]["id"]
        assert chars["Кира"]["voice_profile"].get("qwen_speaker") == "Vivian"
        new_kira = [ln for ln in after.values() if ln["id"] not in before and ln["character_id"] == ch["Кира"]["id"]]
        assert len(new_kira) == 1
        clips_after = {(x["id"], x["start_time"], x["audio_path"]) for x in c.get("/api/v1/projects/%s/clips" % pid).json()}
        assert clips_before <= clips_after                                  # timeline clips untouched

        # unknown scene / bad mode
        assert c.post("/api/v1/projects/%s/import" % pid, data={"text": S3, "mode": "append", "after_scene_id": "nope"}).status_code == 404
        assert c.post("/api/v1/projects/%s/import" % pid, data={"text": S3, "mode": "merge"}).status_code == 422
        # explicit replace still works
        r = c.post("/api/v1/projects/%s/import" % pid, data={"text": S2, "fmt": "txt", "confirm_replace": "1"})
        assert r.status_code == 200 and [s["title"] for s in r.json()["scenes"]] == ["Сцена 2"]
