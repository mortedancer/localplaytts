"""pc-run-fixes-7 D7: Qwen warm-up at start is opt-in (setting, default off) and doctor shows the
Runpod state (key presence, masked endpoint, offline / mock mode) without touching the network.
Fake key only (``rp_TEST_FAKE_not_a_secret``), test data dir. MOCK ONLY."""
from __future__ import annotations

import json
import threading

import pytest

from localplaytts.config import _default_settings
from localplaytts.ops.context import ManageContext
from localplaytts.ops.doctor import mask_id, run_doctor, runpod_lines
from localplaytts.paths import DataLayout
from localplaytts.secret_store import SecretStore
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FAKE = "rp_TEST_FAKE_not_a_secret"


@pytest.fixture
def ctx(tmp_path, monkeypatch) -> ManageContext:
    var, data = tmp_path / "var", tmp_path / "data"
    var.mkdir()
    data.mkdir()
    monkeypatch.setenv("LOCALPLAYTTS_VAR_DIR", str(var))
    monkeypatch.setenv("LOCALPLAYTTS_DATA_DIR", str(data))
    monkeypatch.delenv("RUNPOD_API_KEY", raising=False)
    monkeypatch.delenv("LOCALPLAYTTS_RUNPOD_ENDPOINT_ID", raising=False)
    c = ManageContext(ROOT, var_dir=var)
    c.data_dir = data
    return c


def test_warmup_default_is_off():
    assert _default_settings()["qwen_warmup_on_start"] is False


def test_api_start_does_not_warm_qwen_unless_enabled(monkeypatch, tmp_path):
    from fastapi.testclient import TestClient
    from localplaytts.api import app as app_mod

    started = []

    class FakeQwen:
        name = "qwen"

        def warmup(self, mode):
            started.append(mode)
            return {"state": "loading"}

        def __getattr__(self, item):  # anything else the app may touch at start
            raise AttributeError(item)

    def build(enabled: bool, d: Path):
        d.mkdir()
        (d / "settings.json").write_text(json.dumps({"qwen_warmup_on_start": enabled}), encoding="utf-8")
        try:
            app = app_mod.create_app(data_dir=d, tts_backend=FakeQwen())
        except TypeError:
            pytest.skip("create_app has no tts_backend override")
        with TestClient(app):
            pass
        for t in threading.enumerate():
            if t.name == "tts-warmup":
                t.join(timeout=5)

    build(False, tmp_path / "off")
    assert started == []
    build(True, tmp_path / "on")
    assert started == ["custom_voice"]


def test_doctor_runpod_unset(ctx):
    rows = {title: (st, detail) for st, title, detail in runpod_lines(ctx)}
    assert rows["ключ Runpod"][0] == "warn" and "has_key=no" in rows["ключ Runpod"][1]
    assert rows["Runpod endpoint"][0] == "warn" and "не задан" in rows["Runpod endpoint"][1]
    assert "offline" in rows["Runpod режим"][1] and "не настроен" in rows["Runpod режим"][1]
    assert "выкл." in rows["прогрев Qwen при старте"][1]


def test_doctor_runpod_configured_never_prints_the_key_or_full_endpoint(ctx, monkeypatch):
    SecretStore(DataLayout(ctx.data_dir)).set_runpod_key(FAKE)
    (ctx.data_dir / "settings.json").write_text(json.dumps({"runpod_fish_endpoint_id": "e2eEndpoint42", "qwen_warmup_on_start": True}), encoding="utf-8")
    called = []
    import urllib.request
    monkeypatch.setattr(urllib.request, "urlopen", lambda *a, **k: called.append(a) or (_ for _ in ()).throw(AssertionError("network")))
    code, lines = run_doctor(ctx, ports={"api": 1, "web": 2, "dev": 3})
    text = "\n".join(lines)
    assert FAKE not in text and "FAKE_not" not in text
    assert "e2eEndpoint42" not in text and mask_id("e2eEndpoint42") in text
    assert "has_key=yes" in text and "готов к работе" in text and "offline" in text
    assert "вкл. — API сразу займёт видеопамять" in text
    assert not [c for c in called if "runpod" in str(c).lower()]


def test_mask_id():
    assert mask_id("e2eEndpoint42") == "e2e…42" and mask_id("abc") == "***" and mask_id("") == ""
