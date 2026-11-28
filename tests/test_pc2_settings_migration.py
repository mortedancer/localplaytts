"""pc-run-fixes-2 #7: settings.json schema version + migration.

v1 files (c049d55 and earlier) are full dumps of every value, so new defaults never
reached an existing install. The migration keeps deliberate values (fcp/tg/LoRA = on —
the best A/B combination on the PC), drops values equal to today's default, resets the
known-harmful dumped default qwen_deterministic=true, and from then on persists only keys
the user set.
"""
from __future__ import annotations

import json

from fastapi.testclient import TestClient

from localplaytts import config as cfg
from localplaytts.api.app import create_app
from localplaytts.config import SCHEMA_KEY, SETTINGS_SCHEMA_VERSION, Settings, _default_settings
from localplaytts.tts.mock import MockTTS


def _v1_dump(**over):
    """What c049d55 wrote on the PC: every value, defaults included, no version."""
    data = _default_settings()
    data.pop("xai_full_min_pause_pct")  # keys that did not exist yet
    data.pop("xai_full_min_yo_pct")
    data.update({
        "qwen_deterministic": True,       # c049d55 default (dumped)
        "qwen_fast_code_predictor": True,  # the maintainer's A/B winner — keep
        "qwen_talker_graph": True,
        "qwen_stress_lora_enabled": True,
        "tts_backend": "qwen",
        "xai_confirm_threshold_usd": 0.2,  # deliberately changed in the UI
    })
    data.update(over)
    return data


def _write(tmp_path, data):
    (tmp_path / "settings.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def _file(tmp_path):
    return json.loads((tmp_path / "settings.json").read_text(encoding="utf-8"))


def test_v1_dump_migrates_keeping_deliberate_values(tmp_path, monkeypatch):
    monkeypatch.delenv("LOCALPLAYTTS_TTS_BACKEND", raising=False)
    _write(tmp_path, _v1_dump())
    s = Settings(tmp_path)
    # Harmful dumped default reset; deliberate values kept; new keys get defaults.
    assert s.get("qwen_deterministic") is False
    assert s.get("qwen_fast_code_predictor") is True and s.get("qwen_talker_graph") is True
    assert s.get("qwen_stress_lora_enabled") is True
    assert s.get("xai_confirm_threshold_usd") == 0.2
    assert s.get("xai_full_min_pause_pct") == 0.6 and s.get("xai_full_min_yo_pct") == 0.9
    assert s.get("tts_backend") == "qwen" and s.get("tts_backend_source") == "settings"
    # Persisted as v2: only the kept keys, the backend and the version; v1 copy kept.
    data = _file(tmp_path)
    assert data[SCHEMA_KEY] == SETTINGS_SCHEMA_VERSION
    assert set(data) == {SCHEMA_KEY, "tts_backend", "qwen_fast_code_predictor", "qwen_talker_graph",
                         "xai_confirm_threshold_usd"}
    assert json.loads((tmp_path / "settings.v1.json").read_text(encoding="utf-8"))["qwen_deterministic"] is True
    pub = s.public_dict()
    assert pub["settings_migrated_from"] == 1 and "qwen_fast_code_predictor" in pub["settings_user_keys"]
    # Second start: nothing changes, no second migration.
    s2 = Settings(tmp_path)
    assert s2.get("qwen_fast_code_predictor") is True and s2.get("qwen_deterministic") is False
    assert "settings_migrated_from" not in s2.public_dict()


def test_v1_with_deterministic_off_stays_off_and_v2_user_choice_is_respected(tmp_path):
    _write(tmp_path, _v1_dump(qwen_deterministic=False))
    assert Settings(tmp_path).get("qwen_deterministic") is False
    # A deliberate ON after migration (v2) is never reset.
    s = Settings(tmp_path)
    s.update({"qwen_deterministic": True})
    assert _file(tmp_path)["qwen_deterministic"] is True
    assert Settings(tmp_path).get("qwen_deterministic") is True


def test_new_defaults_reach_v2_files(tmp_path, monkeypatch):
    s = Settings(tmp_path)
    s.update({"xai_confirm_threshold_usd": 0.3})
    assert set(_file(tmp_path)) == {SCHEMA_KEY, "xai_confirm_threshold_usd"}
    orig = cfg._default_settings

    def newer():
        d = orig()
        d["tts_retry_attempts"] = 5          # a changed default
        d["brand_new_key"] = "x"             # a new key
        d["xai_confirm_threshold_usd"] = 1.0  # changed default of a user-set key
        return d

    monkeypatch.setattr(cfg, "_default_settings", newer)
    s2 = Settings(tmp_path)
    assert s2.get("tts_retry_attempts") == 5 and s2.get("brand_new_key") == "x"
    assert s2.get("xai_confirm_threshold_usd") == 0.3  # the user's value wins


def test_runtime_keys_and_overrides_never_persist(tmp_path):
    s = Settings(tmp_path, initial={"tts_backend": "mock", "tts_retry_attempts": 9})
    s.update({"tts_min_duration_ms": 300, "tts_backend_source": "env", SCHEMA_KEY: 99,
              "settings_user_keys": ["x"]})
    data = _file(tmp_path)
    assert data == {SCHEMA_KEY: SETTINGS_SCHEMA_VERSION, "tts_min_duration_ms": 300}


def test_doctor_style_read_does_not_rewrite_v1(tmp_path):
    _write(tmp_path, _v1_dump())
    s = Settings(tmp_path, migrate_on_disk=False)
    assert s.get("qwen_deterministic") is False
    assert SCHEMA_KEY not in _file(tmp_path)
    assert not (tmp_path / "settings.v1.json").exists()


def test_patch_api_persists_only_patched_keys(data_dir):
    app = create_app(data_dir=data_dir, settings_override={"tts_backend": "mock"}, tts_backend=MockTTS())
    with TestClient(app) as c:
        r = c.patch("/api/v1/settings", json={"qwen_talker_graph": True})
        assert r.status_code == 200
        assert r.json()[SCHEMA_KEY] == SETTINGS_SCHEMA_VERSION
    data = json.loads((data_dir / "settings.json").read_text(encoding="utf-8"))
    assert data == {SCHEMA_KEY: SETTINGS_SCHEMA_VERSION, "qwen_talker_graph": True}
