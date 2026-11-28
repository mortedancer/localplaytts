"""pc-run-fixes-7: voice-editor workflow on the mock Runpod transport — batch variant generation
with ONE confirm for the whole batch, drafts kept in the library (never auto-deleted, manual
delete only), «Сделать якорем» (seed follows the anchor), stability with pitch drift, «Назначить…»
for several characters with the old-version badge data. No live Runpod."""
from __future__ import annotations

import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from localplaytts.api.app import create_app
from localplaytts.tts.mock import MockTTS
from localplaytts.tts.runpod_fish import MockRunpodTransport

SETS = Path(__file__).parent / "fixtures" / "voice_sets"
RP = {"tts_backend": "mock", "runpod_fish_endpoint_id": "e2eEndpoint42", "runpod_fish_poll_s": 0.05,
      "runpod_fish_job_limit_usd": 5.0}
API = "/api/v1/voice-editor"
NEW = {"name": "Кира — тёплая", "gender": "female", "engine": "fish",
       "description": "молодая женщина, тёплый низкий голос, говорит неспешно", "temperature": 0.7, "top_p": 0.7}


@pytest.fixture
def env(data_dir):
    tr = MockRunpodTransport()
    c = TestClient(create_app(data_dir=data_dir, tts_backend=MockTTS(), settings_override=dict(RP), runpod_transport=tr))
    c.__enter__()
    c.put("/api/v1/settings/runpod-key", json={"key": "rp_TEST_FAKE_not_a_secret"})
    pid = c.post("/api/v1/projects", json={"name": "До утра"}).json()["id"]
    c.post("/api/v1/projects/%s/import" % pid,
           data={"text": "Сцена 1\nКира: Это румяна, Федь. Круглые.\nФёдор: Пудру.\nЛена: Я пошла.\n", "fmt": "txt"})
    ch = {x["name"]: x["id"] for x in c.get("/api/v1/projects/%s/characters" % pid).json()}
    try:
        yield c, tr, pid, ch
    finally:
        c.__exit__(None, None, None)


def _batch(c, body, confirm=True):
    est = c.post(API + "/batches/estimate", json=body)
    assert est.status_code == 200, est.text
    e = est.json()
    b = dict(body, sync=True, rng_seed=e["rng_seed"])
    if confirm and e.get("confirm_token"):
        b["confirm_token"] = e["confirm_token"]
    return e, c.post(API + "/batches", json=b)


def test_variants_batch_needs_one_confirm_and_keeps_drafts(env):
    c, tr, pid, ch = env
    body = {"voices": [{"params": NEW}], "texts": ["Добрый вечер, Федя."], "n": 4, "project_id": pid}
    # no token → 428 with the estimate; no /run (GraphQL idleTimeout for the price is free)
    r = c.post(API + "/batches", json=dict(body, sync=True))
    assert r.status_code == 428 and r.json()["detail"]["need_confirm"] is True
    assert r.json()["detail"]["estimate"]["jobs"] == 4
    assert tr.run_calls() == 0
    e, r = _batch(c, body)
    assert e["estimate"]["paid"] and e["jobs"] == 4 and e["estimate"]["usd_total"] > 0
    assert r.status_code == 202, r.text
    b = c.get(API + "/batches/" + r.json()["id"]).json()
    assert b["status"] == "done" and b["done"] == 4
    seeds = [d["seed"] for d in b["drafts"]]
    assert len(set(seeds)) == 4
    for d in b["drafts"]:
        assert d["duration_ms"] > 0 and d["engine"] == "fish" and d["params"]["description"].startswith("молодая")
        assert "pitch_hz" in d and d["batch_id"] == b["id"] and d["picked"] is None
        assert c.get(API + "/drafts/%s/audio" % d["id"]).status_code == 200
    # the token is single-use
    r2 = c.post(API + "/batches", json=dict(body, sync=True, confirm_token=e["confirm_token"], rng_seed=e["rng_seed"]))
    assert r2.status_code == 428




def test_qwen_batch_is_free_no_confirm(env):
    c, tr, pid, ch = env
    body = {"voices": [{"params": {"name": "Q", "engine": "qwen", "qwen_speaker": "Vivian"}}], "n": 2}
    e = c.post(API + "/batches/estimate", json=body).json()
    assert e["estimate"]["paid"] is False and "confirm_token" not in e
    r = c.post(API + "/batches", json=dict(body, sync=True))
    assert r.status_code == 202 and c.get(API + "/batches/" + r.json()["id"]).json()["done"] == 2


def test_pick_anchor_save_voice_stability_assign_old_version_badge(env):
    c, tr, pid, ch = env
    _, r = _batch(c, {"voices": [{"params": NEW}], "texts": ["Это румяна, Федь."], "n": 3})
    drafts = c.get(API + "/drafts", params={"batch_id": r.json()["id"]}).json()
    pick = drafts[1]
    # «Сохранить как голос» with this variant as the anchor: the voice takes the variant's seed (D5)
    v = c.post(API + "/voices", json={"params": NEW, "anchor": {"draft": pick["id"]}}).json()
    assert v["has_anchor"] and v["params"]["seed"] == pick["seed"] and v["anchor"]["seed"] == pick["seed"]
    assert v["anchor"]["text"] == "Это румяна, Федь."
    after = {d["id"]: d for d in c.get(API + "/drafts", params={"batch_id": r.json()["id"]}).json()}
    assert after[pick["id"]]["picked"]["as"] == "voice" and after[pick["id"]]["voice_id"] == v["id"]
    assert len(after) == 3  # the variants NOT picked stay
    # stability: other phrases from the anchor → pitch drift
    e, rs = _batch(c, {"kind": "stability", "voices": [{"voice_id": v["id"]}]})
    assert e["jobs"] == 3 and e["use_anchor"] is True
    sb = c.get(API + "/batches/" + rs.json()["id"]).json()
    assert sb["status"] == "done" and all("drift" in d for d in sb["drafts"])
    assert all(d["anchored"] for d in sb["drafts"]) and sb["stability"] is not None
    # make another variant the anchor on the saved voice → v2, seed follows
    other = drafts[2]
    v2 = c.put(API + "/voices/" + v["id"], json={"anchor": {"draft": other["id"]}}).json()
    assert v2["version"] == 2 and v2["params"]["seed"] == other["seed"]
    # manual delete of the unpicked drafts of the batch only
    assert c.post(API + "/drafts/delete", json={"batch_id": r.json()["id"], "unpicked": True}).json()["deleted"] == 1
    left = c.get(API + "/drafts", params={"batch_id": r.json()["id"]}).json()
    assert {d["id"] for d in left} == {pick["id"], other["id"]}
    # «Назначить…» for 2 characters; an already voiced take is kept and is from the old voice
    c.post("/api/v1/projects/%s/generate" % pid, json={"scope": "project", "target_ids": []})
    import time
    end = time.monotonic() + 20
    while time.monotonic() < end:
        lines = c.get("/api/v1/projects/%s/lines" % pid).json()
        if all(ln["status"] in ("ready", "error") for ln in lines):
            break
        time.sleep(0.05)
    kira_line = next(ln for ln in lines if ln["character_id"] == ch["Кира"])
    assert kira_line["audio_path"]
    a = c.post(API + "/voices/%s/assign" % v["id"], json={"project_id": pid, "character_ids": [ch["Кира"], ch["Фёдор"]]})
    assert a.status_code == 200, a.text
    out = a.json()
    assert out["voice_ref"] == "%s@v2" % v["id"] and out["kept_takes"][ch["Кира"]] == 1
    same = next(ln for ln in c.get("/api/v1/projects/%s/lines" % pid).json() if ln["id"] == kira_line["id"])
    assert same["audio_path"] == kira_line["audio_path"]  # takes are not touched
    for cid in (ch["Кира"], ch["Фёдор"]):
        vp = c.get("/api/v1/projects/%s/characters/%s" % (pid, cid)).json()["voice_profile"]
        assert vp["editor_voice_id"] == v["id"] and vp["voice_ref"] == out["voice_ref"]
        assert vp["backend"] == "runpod_fish" and vp["mode"] == "clone" and vp["seed"] == other["seed"]
    card = c.get(API + "/voices/" + v["id"]).json()
    assert {x["character_name"] for x in card["assigned"]} == {"Кира", "Фёдор"}


def test_one_confirm_covers_variants_and_stability_of_unsaved_anchor(env):
    c, tr, pid, ch = env
    body = {"voices": [{"params": NEW}], "texts": ["Добрый вечер."], "n": 4, "with_stability": True}
    e = c.post(API + "/batches/estimate", json=body).json()
    assert e["total_jobs"] == 7 and e["total_usd"] > e["estimate"]["usd_total"] and e["stability_token"]
    r = c.post(API + "/batches", json=dict(body, sync=True, rng_seed=e["rng_seed"], confirm_token=e["confirm_token"]))
    drafts = c.get(API + "/drafts", params={"batch_id": r.json()["id"]}).json()
    st = {"kind": "stability", "voices": [{"params": NEW, "anchor_draft": drafts[0]["id"]}], "sync": True}
    assert c.post(API + "/batches", json=st).status_code == 428  # never without a confirm
    rs = c.post(API + "/batches", json=dict(st, confirm_token=e["stability_token"]))
    assert rs.status_code == 202, rs.text
    sb = c.get(API + "/batches/" + rs.json()["id"]).json()
    assert sb["done"] == 3 and all(d["seed"] == drafts[0]["seed"] and d["anchored"] for d in sb["drafts"])


def test_saving_a_new_voice_adopts_its_session_batches(env):
    c, tr, pid, ch = env
    _, r = _batch(c, {"voices": [{"params": NEW}], "n": 2})
    bid = r.json()["id"]
    d0 = c.get(API + "/drafts", params={"batch_id": bid}).json()[0]
    v = c.post(API + "/voices", json={"params": NEW, "anchor": {"draft": d0["id"]}, "adopt_batches": [bid]}).json()
    mine = c.get(API + "/drafts", params={"voice_id": v["id"]}).json()
    assert len(mine) == 2 and all(d["voice_name"] == v["name"] for d in mine)
    assert any(b["id"] == bid for b in c.get(API + "/batches", params={"voice_id": v["id"]}).json())
