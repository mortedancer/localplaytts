from __future__ import annotations

from pathlib import Path


def test_crud_soft_and_hard_delete(client):
    created = client.post("/api/v1/projects", json={"name": "Вишнёвый сад", "settings": {"lang": "ru"}})
    assert created.status_code == 201, created.text
    project = created.json()
    assert project["name"] == "Вишнёвый сад"
    assert project["settings"]["lang"] == "ru"
    assert "xai_token_usage_total" in project
    assert "xai_cost_total" in project
    pid = project["id"]

    listed = client.get("/api/v1/projects").json()
    assert any(p["id"] == pid for p in listed)

    soft = client.delete("/api/v1/projects/%s" % pid)
    assert soft.status_code == 200
    assert soft.json()["deleted_at"]
    assert client.get("/api/v1/projects/%s" % pid).status_code == 404
    assert any(p["id"] == pid for p in client.get("/api/v1/projects?include_deleted=true").json())

    restored = client.post("/api/v1/projects/%s/restore" % pid)
    assert restored.status_code == 200
    assert client.get("/api/v1/projects/%s" % pid).status_code == 200

    # hard delete requires confirm
    bad = client.delete("/api/v1/projects/%s?hard=true" % pid)
    assert bad.status_code == 400
    ok = client.delete("/api/v1/projects/%s?hard=true&confirm=true" % pid)
    assert ok.status_code == 200
    assert client.get("/api/v1/projects/%s" % pid).status_code == 404


def test_import_and_official_line_fields(client):
    pid = client.post("/api/v1/projects", json={"name": "Пьеса"}).json()["id"]
    text = "Сцена 1\nИван: Привет коллега.\n[Мария] Пока.\n"
    res = client.post(
        "/api/v1/projects/%s/import" % pid,
        data={"text": text, "fmt": "txt"},
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert len(body["scenes"]) == 1
    assert {c["name"] for c in body["characters"]} >= {"Иван", "Мария"}
    line = body["lines"][0]
    assert set(line) >= {
        "id", "scene_id", "character_id", "original_text", "marked_text",
        "params", "audio_path", "status", "seed", "markup_source",
    }
    assert line["markup_source"] == "manual"
    scene = body["scenes"][0]
    assert "order" in scene and "title" in scene and scene["project_id"] == pid

    # manual resplit
    offset = line["original_text"].find(" ") 
    if offset < 1:
        offset = max(1, len(line["original_text"]) // 2)
    split = client.post(
        "/api/v1/projects/%s/lines/%s/split" % (pid, line["id"]),
        json={"offset": offset},
    )
    assert split.status_code == 200, split.text
    left, right = split.json()["left"], split.json()["right"]
    merged = client.post(
        "/api/v1/projects/%s/lines/merge" % pid,
        json={"line_ids": [left["id"], right["id"]]},
    )
    assert merged.status_code == 200
    assert "Привет" in merged.json()["original_text"] and "коллега" in merged.json()["original_text"]


def test_zip_export_import(client, tmp_path):
    pid = client.post("/api/v1/projects", json={"name": "Архив"}).json()["id"]
    client.post("/api/v1/projects/%s/import" % pid, data={"text": "Олег: Есть.\n", "fmt": "txt"})
    z = client.get("/api/v1/projects/%s/export" % pid)
    assert z.status_code == 200
    archive = tmp_path / "p.zip"
    archive.write_bytes(z.content)
    imported = client.post("/api/v1/projects/import", files={"file": ("p.zip", archive.read_bytes(), "application/zip")})
    assert imported.status_code == 200, imported.text
    new_id = imported.json()["id"]
    assert new_id != pid
    lines = client.get("/api/v1/projects/%s/lines" % new_id).json()
    assert any("Есть" in (ln["original_text"] or "") for ln in lines)
