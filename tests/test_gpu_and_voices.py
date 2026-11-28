"""GPU unload, CUDA OOM, and exclusive voice-mode loading — all with mocked torch/qwen."""
from __future__ import annotations

import sys
import types
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from localplaytts.api.app import create_app
from localplaytts.tts.base import TTSBackend, TTSRequest, TTSResult
from localplaytts.tts.mock import MockTTS
from localplaytts.tts.qwen import (
    CUDAOOMError,
    OOM_HINT,
    QwenTTS,
    is_cuda_oom,
    normalize_voice_mode,
)
from localplaytts.xai.transport import MockTransport


class _Props:
    name = "Fake CUDA GPU"
    total_memory = 10 * 1024 * 1024 * 1024


class FakeCuda:
    def __init__(self, free_mib=3000, total_mib=10240):
        self.available = True
        self.total = total_mib * 1024 * 1024
        self.free = free_mib * 1024 * 1024
        self.emptied = 0

    def is_available(self):
        return self.available

    def empty_cache(self):
        self.emptied += 1
        # Simulate recovered VRAM after unload.
        self.free = min(self.total, self.free + 4000 * 1024 * 1024)

    def mem_get_info(self):
        return (int(self.free), int(self.total))

    def get_device_properties(self, _idx):
        return _Props()


class FakeTorch(types.ModuleType):
    def __init__(self, cuda: FakeCuda):
        super().__init__("torch")
        self.cuda = cuda


@pytest.fixture
def fake_torch(monkeypatch):
    cuda = FakeCuda(free_mib=2500, total_mib=10240)
    module = FakeTorch(cuda)
    monkeypatch.setitem(sys.modules, "torch", module)
    return cuda


def test_is_cuda_oom_detects_common_messages():
    assert is_cuda_oom(RuntimeError("CUDA out of memory. Tried to allocate 2.00 GiB"))
    assert is_cuda_oom(type("CUDAOutOfMemoryError", (RuntimeError,), {})("oom"))
    assert not is_cuda_oom(RuntimeError("model not found"))


def test_normalize_voice_mode_aliases():
    assert normalize_voice_mode("CustomVoice") == "custom_voice"
    assert normalize_voice_mode("Base clone") == "clone"
    assert normalize_voice_mode("VoiceDesign") == "voice_design"
    assert normalize_voice_mode(None) == "custom_voice"


def test_gpu_status_without_torch_is_no_data(monkeypatch):
    sys.modules.pop("torch", None)
    # Ensure import torch fails
    monkeypatch.setitem(sys.modules, "torch", None)
    from localplaytts import gpu as gpu_mod

    monkeypatch.setattr(gpu_mod, "_from_nvidia_smi", lambda: None)
    snap = gpu_mod.vram_snapshot()
    assert snap["label"] == "нет данных"
    assert snap["available"] is False


def test_unload_endpoint_returns_before_and_after(fake_torch, data_dir, xai_transport):
    class Tracking(MockTTS):
        def __init__(self):
            self.unloads = 0

        def unload(self):
            self.unloads += 1

    backend = Tracking()
    app = create_app(
        data_dir=data_dir,
        settings_override={"tts_backend": "mock"},
        xai_transport=xai_transport,
        tts_backend=backend,
    )
    with TestClient(app) as client:
        before_free = fake_torch.free
        res = client.post("/api/v1/system/gpu/unload")
        assert res.status_code == 200, res.text
        body = res.json()
        assert backend.unloads == 1
        assert fake_torch.emptied >= 1
        assert body["available"] is True
        assert "before" in body and "after" in body
        assert body["before"]["free_mib"] is not None
        assert body["after"]["free_mib"] is not None
        assert body["after"]["free_mib"] >= body["before"]["free_mib"]
        assert body["after"]["free_mib"] > before_free // (1024 * 1024) - 1
        status = client.get("/api/v1/system/gpu")
        assert status.status_code == 200
        assert status.json()["ok"] is True


def test_unload_without_cuda_returns_no_data(monkeypatch, data_dir, xai_transport):
    monkeypatch.setitem(sys.modules, "torch", None)
    from localplaytts import gpu as gpu_mod

    monkeypatch.setattr(gpu_mod, "_from_nvidia_smi", lambda: None)
    app = create_app(
        data_dir=data_dir,
        settings_override={"tts_backend": "mock"},
        xai_transport=xai_transport,
        tts_backend=MockTTS(),
    )
    with TestClient(app) as client:
        res = client.post("/api/v1/system/gpu/unload")
        assert res.status_code == 200, res.text
        body = res.json()
        assert body["label"] == "нет данных"
        assert body["available"] is False


class _FakeQwenModel:
    loads = []
    instances = []

    def __init__(self, **kwargs):
        self.kwargs = kwargs
        self.lora = None
        self.calls = []
        _FakeQwenModel.instances.append(self)

    @classmethod
    def from_pretrained(cls, pretrained_model_name_or_path=None, **kwargs):
        kwargs = dict(kwargs)
        if pretrained_model_name_or_path is not None:
            kwargs["model"] = pretrained_model_name_or_path
        _FakeQwenModel.loads.append(dict(kwargs))
        if kwargs.get("fail_oom") or kwargs.get("model") == "OOM":
            raise RuntimeError("CUDA out of memory")
        return cls(**kwargs)

    def load_lora(self, path):
        self.lora = path

    def generate_custom_voice(self, **kwargs):
        self.calls.append(("custom_voice", kwargs))
        return [[0.1] * 2400], 24000

    def generate_voice_clone(self, **kwargs):
        self.calls.append(("clone", kwargs))
        return [[0.2] * 2400], 24000

    def generate_voice_design(self, **kwargs):
        self.calls.append(("voice_design", kwargs))
        return [[0.3] * 2400], 24000


@pytest.fixture
def fake_qwen(monkeypatch):
    _FakeQwenModel.loads = []
    _FakeQwenModel.instances = []
    # Some tests swap from_pretrained for an OOM stub; restore it afterwards.
    monkeypatch.setattr(_FakeQwenModel, "from_pretrained", _FakeQwenModel.__dict__["from_pretrained"])
    mod = types.ModuleType("qwen_tts")
    mod.Qwen3TTSModel = _FakeQwenModel
    monkeypatch.setitem(sys.modules, "qwen_tts", mod)
    return _FakeQwenModel


def test_voice_modes_load_exclusively_and_lora_only_on_17b_base(fake_qwen, tmp_path):
    lora = tmp_path / "lora"
    lora.mkdir()
    (lora / "adapter.json").write_text('{"r": 16}', encoding="utf-8")
    (lora / "adapter.safetensors").write_bytes(b"fake-lora")
    dest_dir = tmp_path / "out"
    dest_dir.mkdir()
    tts = QwenTTS(model_size="1.7B", stress_lora_path=str(lora))

    tts.generate(TTSRequest(text="Привет", voice_profile={"mode": "custom_voice", "qwen_speaker": "Ryan"}), dest_dir / "a.wav")
    assert len(fake_qwen.loads) == 1
    assert "CustomVoice" in fake_qwen.loads[0]["model"]
    assert fake_qwen.loads[0]["local_files_only"] is True
    assert fake_qwen.instances[-1].lora is None  # LoRA is Base-only
    first_id = id(tts._model)

    tts.generate(
        TTSRequest(
            text="Привет",
            voice_profile={"mode": "clone", "reference_transcript": "эталон"},
            reference_transcript="эталон",
            reference_audio=dest_dir / "a.wav",
        ),
        dest_dir / "b.wav",
    )
    assert tts._loaded_key[0] == "clone"
    assert id(tts._model) != first_id  # previous model was unloaded
    assert len(fake_qwen.loads) == 2
    assert "1.7B-Base" in fake_qwen.loads[1]["model"]
    assert fake_qwen.instances[-1].lora is not None
    from pathlib import Path as _P
    staged = _P(fake_qwen.instances[-1].lora)
    assert (staged / 'adapter_config.json').is_file() or staged == lora
    assert (dest_dir / "b.wav").is_file()

    tts.generate(
        TTSRequest(text="Привет", voice_profile={"mode": "voice_design", "voice_description": "тёплый голос"}),
        dest_dir / "c.wav",
    )
    assert tts._loaded_key[0] == "voice_design"
    assert "VoiceDesign" in fake_qwen.loads[2]["model"]
    # Switching away from clone dropped the LoRA-bearing instance.
    assert tts._model.lora is None
    assert tts._model is not fake_qwen.instances[1]


def test_lora_not_applied_to_06b(fake_qwen, tmp_path):
    lora = tmp_path / "lora06"
    lora.mkdir()
    (lora / "adapter.json").write_text('{"r": 16}', encoding="utf-8")
    (lora / "adapter.safetensors").write_bytes(b"fake")
    tts = QwenTTS(model_size="0.6B", stress_lora_path=str(lora))
    # pc-run-fixes #1: a missing reference is now a readable error, so give it a real file.
    (tmp_path / "ref.wav").write_bytes(b"RIFF" + b"\0" * 40)
    tts.generate(
        TTSRequest(text="Привет", voice_profile={"mode": "clone"}, reference_audio=tmp_path / "ref.wav"),
        tmp_path / "d.wav",
    )
    assert "0.6B-Base" in fake_qwen.loads[-1]["model"]
    assert fake_qwen.instances[-1].lora is None


def test_cuda_oom_on_load_is_clear_error(fake_qwen, tmp_path, monkeypatch):
    def boom(**kwargs):
        raise RuntimeError("CUDA out of memory. Tried to allocate 4 GiB")

    fake_qwen.from_pretrained = classmethod(lambda cls, *a, **kw: boom(**kw))
    tts = QwenTTS(model_size="1.7B")
    with pytest.raises(CUDAOOMError) as exc:
        tts.generate(TTSRequest(text="Привет"), tmp_path / "oom.wav")
    assert "Освободить память GPU" in str(exc.value)
    assert tts._model is None  # unloaded after failure


def test_cuda_oom_on_generate_does_not_escape_as_crash(fake_qwen, tmp_path):
    orig = _FakeQwenModel.generate_custom_voice

    def boom(self, **kwargs):
        raise RuntimeError("CUDA out of memory")

    _FakeQwenModel.generate_custom_voice = boom
    try:
        tts = QwenTTS(model_size="1.7B")
        with pytest.raises(CUDAOOMError) as exc:
            tts.generate(TTSRequest(text="Привет"), tmp_path / "oom2.wav")
        assert "Освободить память GPU" in str(exc.value)
    finally:
        _FakeQwenModel.generate_custom_voice = orig


def test_generate_endpoint_returns_oom_and_server_stays_up(data_dir, xai_transport):
    class BoomTTS(TTSBackend):
        name = "boom"

        def generate(self, request, dest):
            raise CUDAOOMError(OOM_HINT)

    app = create_app(
        data_dir=data_dir,
        settings_override={"tts_backend": "mock"},
        xai_transport=xai_transport,
        tts_backend=BoomTTS(),
    )
    with TestClient(app) as client:
        pid = client.post("/api/v1/projects", json={"name": "OOM"}).json()["id"]
        client.post(
            "/api/v1/projects/%s/import" % pid,
            data={"text": "Олег: Есть.\n", "fmt": "txt"},
        )
        lines = client.get("/api/v1/projects/%s/lines" % pid).json()
        lid = lines[0]["id"]
        job = client.post(
            "/api/v1/projects/%s/generate" % pid,
            json={"scope": "line", "target_ids": [lid]},
        )
        assert job.status_code == 200, job.text
        import time

        body = {}
        for _ in range(80):
            body = client.get("/api/v1/jobs/%s" % job.json()["id"]).json()
            if body.get("status") in {"done", "error", "cancelled"}:
                break
            time.sleep(0.05)
        assert body.get("status") == "error"
        assert "Освободить память GPU" in (body.get("error") or "")
        # Server is still healthy.
        assert client.get("/api/v1/health").json()["ok"] is True
        assert client.get("/api/v1/projects/%s/lines/%s" % (pid, lid)).json()["status"] == "error"


def test_default_model_is_17b(data_dir, xai_transport):
    app = create_app(data_dir=data_dir, xai_transport=xai_transport, tts_backend=MockTTS())
    with TestClient(app) as client:
        settings = client.get("/api/v1/settings").json()
        assert settings["qwen_model_size"] == "1.7B"
        caps = client.get("/api/v1/tts/capabilities").json()
        assert caps["qwen_model_size"] == "1.7B"
        voices = client.get("/api/v1/tts/voices").json()
        ids = [m["id"] for m in voices["modes"]]
        assert ids == ["custom_voice", "clone", "voice_design"]


def test_missing_local_model_path_is_clear_error(tmp_path):
    from localplaytts.tts.qwen import QwenNotAvailable, QwenTTS

    tts = QwenTTS(
        model_size="1.7B",
        model_paths={"custom_voice": str(tmp_path / "no-such-model")},
    )
    with pytest.raises(QwenNotAvailable) as exc:
        tts.generate(TTSRequest(text="Привет"), tmp_path / "out.wav")
    assert "не найден" in str(exc.value).lower() or "не найден" in str(exc.value)
    assert tts._model is None


def test_adapter_json_is_accepted_as_config(tmp_path):
    from localplaytts.tts.qwen import resolve_lora_dir

    src = tmp_path / "lora"
    src.mkdir()
    (src / "adapter.json").write_text('{"r": 16, "alpha": 32}', encoding="utf-8")
    (src / "adapter.safetensors").write_bytes(b"fake-weights")
    resolved = resolve_lora_dir(src)
    assert (resolved / "adapter_config.json").is_file()
    assert (resolved / "adapter.safetensors").is_file()
    assert (resolved / "adapter_config.json").read_text(encoding="utf-8") == '{"r": 16, "alpha": 32}'


def test_queue_cache_key_uses_qwen_resolved_model_id(tmp_path):
    # generation_queue.py calls QwenTTS.resolved_model_id(mode); it must exist and differ per mode.
    tts = QwenTTS(
        model_size="1.7B",
        stress_lora_path=str(tmp_path / "lora"),
        model_paths={"custom_voice": "F:/cv", "base": "F:/base", "voice_design": "F:/vd"},
    )
    assert tts.resolved_model_id() == "F:/cv"
    assert tts.resolved_model_id("custom_voice") == "F:/cv"
    assert tts.resolved_model_id("clone").startswith("F:/base+lora:")
    assert tts.resolved_model_id("voice_design") == "F:/vd"


def test_generate_endpoint_with_qwen_backend_end_to_end(fake_qwen, data_dir, xai_transport, tmp_path):
    # Regression (PC run 27.11): the queue called QwenTTS.resolved_model_id,
    # which did not exist, so every real-GPU job failed before generation.
    cv = tmp_path / "cv"
    cv.mkdir()
    (cv / "config.json").write_text("{}", encoding="utf-8")
    tts = QwenTTS(model_size="1.7B", model_paths={"custom_voice": str(cv)})
    app = create_app(
        data_dir=data_dir,
        # The fake model returns a constant 0.1 s buffer; the result validator (#3b) would
        # rightly reject it, and this test is about resolved_model_id only.
        settings_override={"tts_backend": "mock", "tts_validate_enabled": False},
        xai_transport=xai_transport,
        tts_backend=tts,
    )
    with TestClient(app) as client:
        pid = client.post("/api/v1/projects", json={"name": "Qwen"}).json()["id"]
        client.post("/api/v1/projects/%s/import" % pid, data={"text": "Олег: Есть.\n", "fmt": "txt"})
        lid = client.get("/api/v1/projects/%s/lines" % pid).json()[0]["id"]
        job = client.post("/api/v1/projects/%s/generate" % pid, json={"scope": "line", "target_ids": [lid]})
        assert job.status_code == 200, job.text
        import time

        body = {}
        for _ in range(100):
            body = client.get("/api/v1/jobs/%s" % job.json()["id"]).json()
            if body.get("status") in {"done", "error", "cancelled"}:
                break
            time.sleep(0.05)
        assert body.get("status") == "done", body
        assert fake_qwen.loads and fake_qwen.loads[-1]["model"] == str(cv)


def test_attention_kwargs_falls_back_to_sdpa_without_flash_attn():
    from localplaytts.tts import qwen_fast

    assert qwen_fast.attention_kwargs("sdpa") == {"attn_implementation": "sdpa"}
    if not qwen_fast.flash_attn_usable():
        assert qwen_fast.attention_kwargs("auto") == {"attn_implementation": "sdpa"}
        assert qwen_fast.attention_kwargs("flash_attention_2") == {"attn_implementation": "sdpa"}


def test_fast_code_predictor_patch_is_reversible():
    from localplaytts.tts import qwen_fast

    class CP:
        def generate(self, **kw):
            return "orig"

    wrapper = types.SimpleNamespace(model=types.SimpleNamespace(talker=types.SimpleNamespace(code_predictor=CP())))
    cp = wrapper.model.talker.code_predictor
    assert qwen_fast.enable_fast_code_predictor(wrapper) is True
    assert cp._localplaytts_fast is True
    qwen_fast.disable_fast_code_predictor(wrapper)
    assert cp.generate() == "orig"


def test_queue_line_render_via_api_with_real_qwen_backend_both_voices(fake_qwen, data_dir, xai_transport, tmp_path):
    """UI path: settings tts_backend=qwen -> create_app builds the real QwenTTS
    (no injected backend) -> POST /generate scope=line -> queue -> resolved_model_id
    -> render. Covers CustomVoice and Base clone (+LoRA). Only the qwen_tts
    library is stubbed (no GPU in CI)."""
    import time
    import wave

    from localplaytts.tts.qwen import QwenTTS as RealQwenTTS

    def model_dir(name):
        d = tmp_path / name
        d.mkdir()
        (d / "config.json").write_text("{}", encoding="utf-8")
        return d

    cv, base = model_dir("cv"), model_dir("base")
    lora = tmp_path / "lora"
    lora.mkdir()
    (lora / "adapter.json").write_text('{"r": 16}', encoding="utf-8")
    (lora / "adapter.safetensors").write_bytes(b"fake-lora")
    ref = tmp_path / "ref.wav"
    with wave.open(str(ref), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(24000)
        w.writeframes(b"\x00\x00" * 2400)

    app = create_app(
        data_dir=data_dir,
        settings_override={
            "tts_backend": "qwen",
            "qwen_model_size": "1.7B",
            "qwen_customvoice_path": str(cv),
            "qwen_base_path": str(base),
            "qwen_stress_lora_path": str(lora),
            # fake model returns a constant 0.1 s buffer (validator #3b would reject it)
            "tts_validate_enabled": False,
        },
        xai_transport=xai_transport,
    )
    with TestClient(app) as client:
        assert client.get("/api/v1/system/status").json()["backend"] == "qwen"
        pid = client.post("/api/v1/projects", json={"name": "PC smoke"}).json()["id"]
        client.post("/api/v1/projects/%s/import" % pid, data={"text": "Олег: Есть.\nМаша: Иду.\n", "fmt": "txt"})
        chars = {c["name"]: c for c in client.get("/api/v1/projects/%s/characters" % pid).json()}
        r = client.patch(
            "/api/v1/projects/%s/characters/%s" % (pid, chars["Олег"]["id"]),
            json={"voice_profile": {"mode": "custom_voice", "qwen_speaker": "Ryan"}},
        )
        assert r.status_code == 200, r.text
        r = client.patch(
            "/api/v1/projects/%s/characters/%s" % (pid, chars["Маша"]["id"]),
            json={"voice_profile": {"mode": "Base clone", "reference_audio_path": str(ref), "reference_transcript": "эталон"}},
        )
        assert r.status_code == 200, r.text
        lines = client.get("/api/v1/projects/%s/lines" % pid).json()
        by_char = {l["character_id"]: l for l in lines if l.get("character_id")}
        for name, mode in (("Олег", "custom_voice"), ("Маша", "clone")):
            lid = by_char[chars[name]["id"]]["id"]
            job = client.post("/api/v1/projects/%s/generate" % pid, json={"scope": "line", "target_ids": [lid]})
            assert job.status_code == 200, job.text
            body = {}
            for _ in range(200):
                body = client.get("/api/v1/jobs/%s" % job.json()["id"]).json()
                if body.get("status") in {"done", "error", "cancelled"}:
                    break
                time.sleep(0.05)
            assert body.get("status") == "done", body
            assert body.get("error") is None
            assert fake_qwen.instances[-1].calls[-1][0] == mode
            audio = client.get("/api/v1/projects/%s/lines/%s/audio" % (pid, lid))
            assert audio.status_code == 200 and audio.content[:4] == b"RIFF"
        assert fake_qwen.loads[0]["model"] == str(cv)
        assert fake_qwen.loads[-1]["model"] == str(base)


def test_queue_does_not_crash_when_backend_lacks_resolved_model_id(fake_qwen, data_dir, xai_transport, tmp_path):
    import time

    cv = tmp_path / "cv"
    cv.mkdir()
    (cv / "config.json").write_text("{}", encoding="utf-8")

    class OldQwen(QwenTTS):
        resolved_model_id = None  # simulates an older build without the method

    app = create_app(data_dir=data_dir, xai_transport=xai_transport,
                     settings_override={"tts_validate_enabled": False},  # fake 0.1 s buffer
                     tts_backend=OldQwen(model_size="1.7B", model_paths={"custom_voice": str(cv)}))
    with TestClient(app) as client:
        pid = client.post("/api/v1/projects", json={"name": "Q"}).json()["id"]
        client.post("/api/v1/projects/%s/import" % pid, data={"text": "Олег: Есть.\n", "fmt": "txt"})
        lid = client.get("/api/v1/projects/%s/lines" % pid).json()[0]["id"]
        jid = client.post("/api/v1/projects/%s/generate" % pid, json={"scope": "line", "target_ids": [lid]}).json()["id"]
        body = {}
        for _ in range(200):
            body = client.get("/api/v1/jobs/%s" % jid).json()
            if body.get("status") in {"done", "error", "cancelled"}:
                break
            time.sleep(0.05)
        assert body.get("status") == "done", body
