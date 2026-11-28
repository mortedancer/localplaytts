"""pc-run-fixes-6: repeated project ZIP export through the API does not grow (exports/ and the ZIP itself
are never packed) — the HTTP path maintainer hit on the PC (13 GB archive)."""
from __future__ import annotations

import io
import time
import zipfile


def _wait(client, job_id):
    body = {}
    for _ in range(100):
        body = client.get("/api/v1/jobs/%s" % job_id).json()
        if body.get("status") in {"done", "error", "cancelled"}:
            return body
        time.sleep(0.05)
    return body


def test_repeated_api_export_is_stable(client):
    pid = client.post("/api/v1/projects", json={"name": "ZIP"}).json()["id"]
    client.post(
        "/api/v1/projects/%s/import" % pid,
        data={"text": "Сцена 1\nИван: Первая фраза.\nМария: Вторая фраза.\n", "fmt": "txt"},
    )
    job = client.post("/api/v1/projects/%s/generate" % pid, json={"scope": "project", "target_ids": []}).json()
    assert _wait(client, job["id"])["status"] == "done"
    # a rendered mix lands in exports/ too — must not be packed either
    assert client.post("/api/v1/projects/%s/export/audio?mode=mix" % pid).status_code == 200

    sizes = []
    for _ in range(3):
        resp = client.get("/api/v1/projects/%s/export" % pid)
        assert resp.status_code == 200
        names = zipfile.ZipFile(io.BytesIO(resp.content)).namelist()
        assert not any(n.startswith("exports/") or n.endswith(".zip") for n in names), names
        assert any(n.endswith(".wav") for n in names)  # line audio is still packed
        sizes.append(len(resp.content))
    assert max(sizes) - min(sizes) < 512, sizes
