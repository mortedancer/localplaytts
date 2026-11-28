"""Voice and role avatars: upload, replace, delete, type/size/corrupt validation.

No network. Images are generated in-process with Pillow.
"""
from __future__ import annotations

import io
import json
import sqlite3
from pathlib import Path

from PIL import Image

from localplaytts.db import migrate_project_db
from localplaytts.voices.avatar import MAX_BYTES, prepare_avatar, sniff_image
from tests.conftest import RU_HEADERS, api_detail

API = "/api/v1/voice-editor"


def _img(w=80, h=40, color=(200, 30, 30), fmt="PNG") -> bytes:
    im = Image.new("RGB", (w, h), color)
    buf = io.BytesIO()
    im.save(buf, format=fmt, quality=90)
    return buf.getvalue()


def _png(*a, **k) -> bytes:
    return _img(*a, fmt="PNG", **k)


def _jpeg(*a, **k) -> bytes:
    return _img(*a, fmt="JPEG", **k)


def _webp(*a, **k) -> bytes:
    return _img(*a, fmt="WEBP", **k)


def _make_voice(client, name="Кира"):
    return client.post(API + "/voices", json={
        "params": {"name": name, "gender": "female", "engine": "fish",
                   "description": "молодая женщина, тёплый голос"},
    }).json()


def test_prepare_center_crops_and_sniffs():
    raw = _png(80, 40, color=(10, 200, 10))
    assert sniff_image(raw) == "png"
    out = prepare_avatar(raw)
    assert sniff_image(out) == "webp"
    im = Image.open(io.BytesIO(out))
    im.load()
    assert im.size[0] == im.size[1] == 40  # center crop of 80x40


def test_upload_replace_delete_voice_avatar(client):
    v = _make_voice(client)
    vid = v["id"]
    assert v.get("has_avatar") is False
    r = client.post(API + "/voices/%s/avatar" % vid, files={"file": ("a.png", _png(60, 40, (220, 20, 20)), "image/png")})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["has_avatar"] is True and body["avatar_url"]
    got = client.get(API + "/voices/%s/avatar" % vid)
    assert got.status_code == 200 and got.headers["content-type"].startswith("image/")
    first = got.content
    im = Image.open(io.BytesIO(first))
    assert im.size[0] == im.size[1]
    # replace
    r2 = client.post(API + "/voices/%s/avatar" % vid, files={"file": ("b.jpg", _jpeg(50, 80, (20, 20, 220)), "image/jpeg")})
    assert r2.status_code == 200 and r2.json()["has_avatar"] is True
    second = client.get(API + "/voices/%s/avatar" % vid).content
    assert second != first
    # delete
    d = client.delete(API + "/voices/%s/avatar" % vid)
    assert d.status_code == 200 and d.json()["has_avatar"] is False
    assert client.get(API + "/voices/%s/avatar" % vid).status_code == 404


def test_rejects_type_size_and_corrupt(client):
    v = _make_voice(client, "Валидация")
    vid = v["id"]
    # wrong type
    bad = client.post(API + "/voices/%s/avatar" % vid, files={"file": ("x.txt", b"hello world", "text/plain")}, headers=RU_HEADERS)
    assert bad.status_code == 422 and "PNG" in api_detail(bad)
    # size
    huge = b"\xff\xd8\xff" + b"\x00" * (MAX_BYTES)
    big = client.post(API + "/voices/%s/avatar" % vid, files={"file": ("big.jpg", huge, "image/jpeg")}, headers=RU_HEADERS)
    assert big.status_code == 422 and "5 МБ" in api_detail(big)
    # corrupt (header ok, body not)
    corrupt = b"\x89PNG\r\n\x1a\n" + b"\x00" * 40
    cor = client.post(API + "/voices/%s/avatar" % vid, files={"file": ("c.png", corrupt, "image/png")}, headers=RU_HEADERS)
    assert cor.status_code == 422 and "повреждён" in api_detail(cor)
    # still no avatar stored
    assert client.get(API + "/voices/%s" % vid).json()["has_avatar"] is False


def test_webp_upload_and_export_import(client):
    v = _make_voice(client, "Экспорт")
    vid = v["id"]
    up = client.post(API + "/voices/%s/avatar" % vid, files={"file": ("a.webp", _webp(64, 32, (9, 9, 200)), "image/webp")})
    assert up.status_code == 200, up.text
    payload = client.get(API + "/voices/%s/export" % vid).json()
    assert payload["format"] == "localplaytts.voice/1"
    assert payload.get("avatar", {}).get("image_base64")
    imp = client.post(API + "/import", files={"file": ("v.voice.json", io.BytesIO(json.dumps(payload).encode()), "application/json")})
    assert imp.status_code == 201, imp.text
    new = imp.json()
    assert new["id"] != vid and new["has_avatar"] is True
    assert client.get(API + "/voices/%s/avatar" % new["id"]).status_code == 200


def test_role_inherits_voice_avatar_until_own_override(client):
    pid = client.post("/api/v1/projects", json={"name": "Аватары"}).json()["id"]
    client.post("/api/v1/projects/%s/import" % pid, data={"text": "Сцена 1\nАННА: Привет.\n", "fmt": "txt"})
    ch = client.get("/api/v1/projects/%s/characters" % pid).json()[0]
    assert ch.get("has_avatar") is False
    v = _make_voice(client, "Голос Анны")
    vid = v["id"]
    assert client.post(API + "/voices/%s/avatar" % vid, files={"file": ("a.png", _png(48, 48, (180, 40, 40)), "image/png")}).status_code == 200
    assigned = client.post(API + "/voices/%s/assign" % vid, json={"project_id": pid, "character_ids": [ch["id"]]})
    assert assigned.status_code == 200, assigned.text
    ch2 = client.get("/api/v1/projects/%s/characters/%s" % (pid, ch["id"])).json()
    assert ch2["has_avatar"] is True and ch2["avatar_source"] == "voice"
    voice_bytes = client.get(API + "/voices/%s/avatar" % vid).content
    role_bytes = client.get("/api/v1/projects/%s/characters/%s/avatar" % (pid, ch["id"])).content
    assert role_bytes == voice_bytes
    # own override
    ov = client.post("/api/v1/projects/%s/characters/%s/avatar" % (pid, ch["id"]),
                     files={"file": ("me.jpg", _jpeg(70, 50, (20, 180, 20)), "image/jpeg")})
    assert ov.status_code == 200, ov.text
    ch3 = ov.json()
    assert ch3["avatar_source"] == "character" and ch3["has_avatar"] is True and ch3.get("avatar_path")
    own = client.get("/api/v1/projects/%s/characters/%s/avatar" % (pid, ch["id"])).content
    assert own != voice_bytes
    # delete override → voice again
    deleted = client.delete("/api/v1/projects/%s/characters/%s/avatar" % (pid, ch["id"]))
    assert deleted.status_code == 200
    ch4 = deleted.json()
    assert ch4["avatar_source"] == "voice" and ch4["has_avatar"] is True
    assert client.get("/api/v1/projects/%s/characters/%s/avatar" % (pid, ch["id"])).content == voice_bytes


def test_character_avatar_column_is_additive(tmp_path):
    """An existing project DB without avatar_path keeps its rows after migrate."""
    db = tmp_path / "project.sqlite"
    conn = sqlite3.connect(str(db))
    conn.execute(
        """CREATE TABLE characters (
          id TEXT PRIMARY KEY, project_id TEXT NOT NULL, name TEXT NOT NULL,
          voice_profile TEXT NOT NULL DEFAULT '{}', default_instruct TEXT,
          aliases TEXT NOT NULL DEFAULT '[]', color TEXT, "order" INTEGER NOT NULL DEFAULT 0
        )"""
    )
    conn.execute(
        "INSERT INTO characters(id, project_id, name, voice_profile) VALUES (?,?,?,?)",
        ("c1", "p1", "Анна", "{}"),
    )
    conn.commit()
    cols_before = {r[1] for r in conn.execute("PRAGMA table_info(characters)")}
    assert "avatar_path" not in cols_before
    migrate_project_db(conn)
    cols = {r[1] for r in conn.execute("PRAGMA table_info(characters)")}
    assert "avatar_path" in cols
    row = conn.execute("SELECT id, name, avatar_path FROM characters WHERE id='c1'").fetchone()
    assert row[0] == "c1" and row[1] == "Анна" and row[2] is None
    conn.close()
