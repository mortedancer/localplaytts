"""pc-run-fixes #3: deterministic seeding, Qwen knobs and the synthesis result validator.

All audio here is synthetic (no model, no GPU).  The validator must reject what the
PC run produced for short lines (0.16–1.4 s of near-silence marked ``ready``) and
accept speech-like audio of a plausible length.
"""
from __future__ import annotations

import hashlib
import math
import random
import sys
import time
import types
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from localplaytts.api.app import create_app
from localplaytts.audio.wavutil import write_pcm16_mono
from localplaytts.tts.base import TTSBackend, TTSRequest, TTSResult
from localplaytts.tts.qwen import QwenTTS, _seed_everything
from localplaytts.tts.generation_queue import build_backend
from localplaytts.tts.validate import count_syllables, retry_seed, validate_utterance
from localplaytts.xai.transport import MockTransport

SR = 24000


def speech(seconds: float, amp: float = 0.3, seed: int = 1):
    """Speech-shaped int16 samples: 4 Hz syllable envelope over a voiced tone."""
    rnd = random.Random(seed)
    out = []
    for i in range(int(seconds * SR)):
        t = i / SR
        env = 0.5 + 0.5 * math.sin(2 * math.pi * 4.0 * t)
        v = amp * (env * math.sin(2 * math.pi * 160 * t) + 0.07 * (rnd.random() - 0.5))
        out.append(int(v * 32767))
    return out


def silence(seconds: float, noise: float = 0.0005):
    rnd = random.Random(7)
    return [int((rnd.random() - 0.5) * noise * 32767) for _ in range(int(seconds * SR))]


# ----------------------------------------------------------------- validator table

@pytest.mark.parametrize(
    "text, samples, ok, needle",
    [
        ("Слушаю.", speech(0.8), True, ""),
        ("И квасу мне принесешь.", speech(1.6), True, ""),
        ("А!", speech(0.35), True, ""),
        ("Вот садовник прислал, говорит, в столовой поставить.", speech(3.2), True, ""),
        # PC run: short lines came back as 0.16 s ...
        ("И квасу мне принесешь.", speech(0.16), False, "too short"),
        # ... or 1.4 s of near-silence.
        ("Слушаю.", silence(1.4), False, "almost silence"),
        ("Надоел.", speech(0.15) + silence(1.25), False, "almost silence"),
        ("Отстань. Надоел.", speech(1.2, amp=0.0008), False, "too quiet"),
        ("А!", speech(9.0), False, "too long"),
    ],
)
def test_validator_table(text, samples, ok, needle):
    v = validate_utterance(text, samples, SR)
    assert v.ok is ok, v.as_dict()
    if not ok:
        assert needle in v.reason
        assert v.reason.startswith("The synthesis does not match line")


def test_syllables_ignore_markup_and_stress():
    assert count_syllables("[встревоженно] Ки\u0301ра. <break:300ms> Ты в поря\u0301дке?") == 6
    assert count_syllables("Ёлка") == 2


def test_validator_thresholds_are_configurable():
    s = speech(0.5)
    assert validate_utterance("Вот садовник прислал", s, SR).ok is False
    assert validate_utterance("Вот садовник прислал", s, SR, {"tts_min_ms_per_syllable": 50}).ok is True


def test_rate_scales_expected_duration():
    s = speech(0.7)
    text = "Вот садовник прислал"  # 7 syllables -> min 0.63 s at rate 1
    assert validate_utterance(text, s, SR).ok
    assert not validate_utterance(text, s, SR, rate=0.5).ok  # slow speech must be longer


def test_retry_seeds_are_reproducible_and_distinct():
    seeds = [retry_seed(12345, a) for a in range(3)]
    assert seeds[0] == 12345 and len(set(seeds)) == 3
    assert seeds == [retry_seed(12345, a) for a in range(3)]


# ----------------------------------------------------------------- queue integration

class ScriptedBackend(TTSBackend):
    """Returns silence for the first ``bad`` calls of each text, then speech."""

    name = "scripted"

    def __init__(self, bad=0, always_bad_texts=()):
        self.bad = bad
        self.always_bad = set(always_bad_texts)
        self.calls = []

    def generate(self, request: TTSRequest, dest: Path) -> TTSResult:
        n = sum(1 for t, _ in self.calls if t == request.text)
        self.calls.append((request.text, request.seed))
        if request.text in self.always_bad or n < self.bad:
            samples = silence(1.4)
        else:
            samples = speech(max(0.5, len(request.text) * 0.07), seed=request.seed or 0)
        write_pcm16_mono(dest, samples, SR)
        return TTSResult(path=Path(dest), duration_ms=len(samples) * 1000 // SR, sample_rate=SR, backend=self.name)


def _xai(*_a, **_k):
    return {"choices": [{"message": {"content": "{}"}}], "usage": {}}


def _run(tmp_path, backend, text, overrides=None):
    app = create_app(
        data_dir=tmp_path / "data",
        settings_override=dict({"tts_backend": "mock"}, **(overrides or {})),
        xai_transport=MockTransport(_xai),
        tts_backend=backend,
    )
    with TestClient(app) as client:
        pid = client.post("/api/v1/projects", json={"name": "V"}).json()["id"]
        client.post("/api/v1/projects/%s/import" % pid, data={"text": text, "fmt": "txt"})
        lines = client.get("/api/v1/projects/%s/lines" % pid).json()
        ids = [l["id"] for l in lines if l.get("line_type") == "dialogue"]
        job = client.post("/api/v1/projects/%s/generate" % pid, json={"scope": "line", "target_ids": ids}).json()
        body = {}
        for _ in range(300):
            body = client.get("/api/v1/jobs/%s" % job["id"]).json()
            if body.get("status") in {"done", "error", "cancelled"}:
                break
            time.sleep(0.05)
        out = [client.get("/api/v1/projects/%s/lines/%s" % (pid, i)).json() for i in ids]
    return body, out


def test_bad_take_is_retried_with_another_seed(tmp_path):
    backend = ScriptedBackend(bad=1)
    job, lines = _run(tmp_path, backend, "Лопахин: Слушаю.\n")
    assert job["status"] == "done", job
    assert lines[0]["status"] == "ready"
    seeds = [s for t, s in backend.calls]
    assert len(seeds) == 2 and seeds[0] != seeds[1]
    assert lines[0]["params"]["gen_seed"] == seeds[1]


def test_persistent_silence_is_an_error_never_ready(tmp_path):
    backend = ScriptedBackend(always_bad_texts={"Слушаю."})
    job, lines = _run(
        tmp_path, backend, "Лопахин: Слушаю.\nЛопахин: Вот садовник прислал, говорит, в столовой поставить.\n",
        {"tts_retry_attempts": 3},
    )
    assert job["status"] == "partial"  # pc-run-fixes-6: the second line is fine
    assert "Synthesis rejected" in job["error"] and "almost silence" in job["error"]
    bad, good = lines
    assert job["failed_lines"] == [dict(job["failed_lines"][0], line_id=bad["id"], kind="quality")]
    assert bad["status"] == "error"
    assert not bad.get("audio_path")
    assert "Attempts: 4" in bad["params"]["tts_error"]
    assert len(bad["params"]["tts_check"]) == 4
    # The job continued: the other line was synthesized.
    assert good["status"] == "ready"
    assert sum(1 for t, _ in backend.calls if t == "Слушаю.") == 4


def test_validator_can_be_switched_off(tmp_path):
    backend = ScriptedBackend(always_bad_texts={"Слушаю."})
    job, lines = _run(tmp_path, backend, "Лопахин: Слушаю.\n", {"tts_validate_enabled": False})
    assert job["status"] == "done" and lines[0]["status"] == "ready"


def test_seed_is_derived_when_line_has_none_and_is_stable(tmp_path):
    b1, b2 = ScriptedBackend(), ScriptedBackend()
    _run(tmp_path / "a", b1, "Лопахин: Вот садовник прислал.\n")
    _run(tmp_path / "b", b2, "Лопахин: Вот садовник прислал.\n")
    assert b1.calls[0][1] is not None
    assert b1.calls == b2.calls


# ----------------------------------------------------------------- seeding

def test_seed_everything_seeds_random_numpy_torch_cuda(monkeypatch):
    calls = {}
    np_mod = types.ModuleType("numpy")
    np_mod.random = types.SimpleNamespace(seed=lambda s: calls.setdefault("numpy", s))
    cudnn = types.SimpleNamespace(deterministic=False, benchmark=True)
    torch_mod = types.ModuleType("torch")
    torch_mod.manual_seed = lambda s: calls.setdefault("torch", s)
    torch_mod.cuda = types.SimpleNamespace(is_available=lambda: True, manual_seed_all=lambda s: calls.setdefault("cuda", s))
    torch_mod.backends = types.SimpleNamespace(cudnn=cudnn)
    monkeypatch.setitem(sys.modules, "numpy", np_mod)
    monkeypatch.setitem(sys.modules, "torch", torch_mod)
    done = _seed_everything(4242)
    assert done == {"random": True, "numpy": True, "torch": True, "cuda": True}
    assert calls == {"numpy": 4242, "torch": 4242, "cuda": 4242}
    assert cudnn.deterministic is True and cudnn.benchmark is False
    a = random.random()
    _seed_everything(4242)
    assert random.random() == a


class RngModel:
    """Model stub whose output depends only on the global RNG (like sampling does)."""

    def generate_custom_voice(self, text, language=None, **kw):
        rnd = random.random  # global RNG, reseeded by the adapter
        wav = [0.3 * math.sin(2 * math.pi * (150 + 50 * rnd()) * i / SR) for i in range(int(SR * 0.8))]
        return [wav], SR


def _qwen(monkeypatch, tmp_path):
    def fake_load(self, mode, size_key, repo):
        self._model = RngModel()

    monkeypatch.setattr(QwenTTS, "_load", fake_load)
    return QwenTTS(model_size="1.7B", model_paths={"custom_voice": str(tmp_path)})


def _hash(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def test_same_seed_same_audio_through_the_adapter(monkeypatch, tmp_path):
    tts = _qwen(monkeypatch, tmp_path)
    req = lambda seed: TTSRequest(text="Слушаю.", seed=seed, voice_profile={"mode": "custom_voice", "qwen_speaker": "Ryan"})
    tts.generate(req(1), tmp_path / "a.wav")
    random.random()  # disturb the RNG between calls
    tts.generate(req(1), tmp_path / "b.wav")
    tts.generate(req(2), tmp_path / "c.wav")
    assert _hash(tmp_path / "a.wav") == _hash(tmp_path / "b.wav")
    assert _hash(tmp_path / "a.wav") != _hash(tmp_path / "c.wav")


# ----------------------------------------------------------------- knobs

def test_safe_defaults_and_lora_switch(tmp_path, monkeypatch):
    for k in ("LOCALPLAYTTS_QWEN_FAST_CP", "LOCALPLAYTTS_QWEN_TALKER_GRAPH", "LOCALPLAYTTS_STRESS_LORA_ENABLED"):
        monkeypatch.delenv(k, raising=False)
    from localplaytts.config import _default_settings

    d = _default_settings()
    assert d["qwen_fast_code_predictor"] is False
    assert d["qwen_talker_graph"] is False
    assert d["qwen_stress_lora_enabled"] is True
    assert d["qwen_deterministic"] is False  # pc-run-fixes-2 #1
    lora = tmp_path / "lora"
    lora.mkdir()
    on = build_backend({"tts_backend": "qwen", "qwen_stress_lora_path": str(lora), "qwen_base_path": "F:/base"})
    off = build_backend({"tts_backend": "qwen", "qwen_stress_lora_path": str(lora), "qwen_base_path": "F:/base",
                         "qwen_stress_lora_enabled": False})
    assert on.fast_code_predictor is False and on.talker_graph is False
    assert "+lora:" in on.resolved_model_id("clone")
    assert "+lora:" not in off.resolved_model_id("clone")
    # Toggling in settings at runtime drops the loaded model so the change applies.
    on._model = object()
    on.apply_settings({"qwen_stress_lora_path": str(lora), "qwen_stress_lora_enabled": False})
    assert on._model is None and on.stress_lora_path == ""
    on._model = object()
    on.apply_settings({"qwen_stress_lora_path": "", "qwen_stress_lora_enabled": False, "qwen_fast_code_predictor": True})
    assert on._model is None and on.fast_code_predictor is True


def test_env_turns_accelerations_on(monkeypatch):
    monkeypatch.setenv("LOCALPLAYTTS_QWEN_FAST_CP", "1")
    monkeypatch.setenv("LOCALPLAYTTS_QWEN_TALKER_GRAPH", "1")
    from localplaytts.config import _default_settings

    d = _default_settings()
    assert d["qwen_fast_code_predictor"] is True and d["qwen_talker_graph"] is True
