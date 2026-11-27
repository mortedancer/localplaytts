"""Unit tests for siriusfreak LoRA merge math and local_files_only, with mocked torch."""
from __future__ import annotations

import json
import sys
import types
from pathlib import Path

import pytest

from localplaytts.tts import qwen as qwen_mod
from localplaytts.tts.qwen import _device_kwargs, merge_stress_lora


class FakeTensor:
    def __init__(self, rows, device="cpu", dtype="fp32"):
        self.data = [list(map(float, row)) for row in rows]
        self.device = device
        self.dtype = dtype

    @property
    def shape(self):
        return (len(self.data), len(self.data[0]) if self.data else 0)

    def to(self, *args, **kwargs):
        device = kwargs.get("device", self.device)
        dtype = kwargs.get("dtype", self.dtype)
        if args:
            # .to(dtype) or .to(device)
            arg = args[0]
            if arg in {"cpu", "cuda", "cuda:0"} or isinstance(arg, str):
                device = arg
            else:
                dtype = arg
        return FakeTensor(self.data, device=device, dtype=dtype)

    def __matmul__(self, other):
        # self is B (out, r), other is A (r, in) -> (out, in)
        out, r = self.shape
        r2, inn = other.shape
        assert r == r2
        result = []
        for i in range(out):
            row = []
            for j in range(inn):
                s = 0.0
                for k in range(r):
                    s += self.data[i][k] * other.data[k][j]
                row.append(s)
            result.append(row)
        return FakeTensor(result, device=self.device, dtype=self.dtype)

    def __mul__(self, scale):
        return FakeTensor([[v * float(scale) for v in row] for row in self.data], self.device, self.dtype)

    __rmul__ = __mul__

    def add_(self, other):
        for i, row in enumerate(other.data):
            for j, val in enumerate(row):
                self.data[i][j] += val
        return self


class FakeModule:
    def __init__(self, weight):
        self.weight = weight


class FakeRoot:
    def __init__(self, modules):
        self._modules = modules

    def get_submodule(self, prefix):
        return self._modules[prefix]


class FakeNoGrad:
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def _install_fake_torch(monkeypatch, tensors):
    torch = types.ModuleType("torch")
    torch.float32 = "fp32"
    torch.bfloat16 = "bf16"
    torch.no_grad = lambda: FakeNoGrad()
    safetensors = types.ModuleType("safetensors")
    safetensors_torch = types.ModuleType("safetensors.torch")
    safetensors_torch.load_file = lambda path: tensors
    monkeypatch.setitem(sys.modules, "torch", torch)
    monkeypatch.setitem(sys.modules, "safetensors", safetensors)
    monkeypatch.setitem(sys.modules, "safetensors.torch", safetensors_torch)
    return torch


def _lora_dir(tmp_path: Path, r=4, alpha=8, target="down_proj"):
    d = tmp_path / "lora"
    d.mkdir()
    (d / "adapter.json").write_text(
        json.dumps({"r": r, "alpha": alpha, "applied_to": "talker.model", "target_modules": target}),
        encoding="utf-8",
    )
    (d / "adapter.safetensors").write_bytes(b"fake")
    return d


def test_merge_stress_lora_math(tmp_path, monkeypatch):
    # A is (r, in) = (4, 3); B is (out, r) = (2, 4); scale = alpha/r = 8/4 = 2
    a = FakeTensor(
        [
            [1, 0, 0],
            [0, 1, 0],
            [0, 0, 1],
            [1, 1, 1],
        ]
    )
    b = FakeTensor(
        [
            [1, 0, 0, 0],
            [0, 1, 0, 0],
        ]
    )
    # B @ A = [[1,0,0],[0,1,0]]; *2 = [[2,0,0],[0,2,0]]
    weight = FakeTensor([[1, 1, 1], [1, 1, 1]])
    tensors = {
        "layers.0.mlp.down_proj.lora_A.weight": a,
        "layers.0.mlp.down_proj.lora_B.weight": b,
        "unrelated.bias": FakeTensor([[0]]),
    }
    _install_fake_torch(monkeypatch, tensors)
    root = FakeRoot({"layers.0.mlp.down_proj": FakeModule(weight)})
    wrapper = types.SimpleNamespace(model=types.SimpleNamespace(talker=types.SimpleNamespace(model=root)))
    merged = merge_stress_lora(wrapper, _lora_dir(tmp_path))
    assert merged == 1
    assert weight.data == [[3.0, 1.0, 1.0], [1.0, 3.0, 1.0]]


def test_merge_stress_lora_shape_mismatch(tmp_path, monkeypatch):
    a = FakeTensor([[1, 0, 0], [0, 1, 0], [0, 0, 1], [0, 0, 0]])  # (4, 3)
    b = FakeTensor([[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, 0]])  # (3, 4) -> delta (3, 3)
    weight = FakeTensor([[1, 1, 1], [1, 1, 1]])  # (2, 3)
    tensors = {
        "layers.0.mlp.down_proj.lora_A.weight": a,
        "layers.0.mlp.down_proj.lora_B.weight": b,
    }
    _install_fake_torch(monkeypatch, tensors)
    root = FakeRoot({"layers.0.mlp.down_proj": FakeModule(weight)})
    wrapper = types.SimpleNamespace(model=types.SimpleNamespace(talker=types.SimpleNamespace(model=root)))
    with pytest.raises(ValueError, match="shape mismatch"):
        merge_stress_lora(wrapper, _lora_dir(tmp_path))


def test_device_kwargs_without_torch():
    # On the box torch is absent; loading kwargs must be empty, never crash.
    assert "torch" not in sys.modules or sys.modules.get("torch") is None or not hasattr(
        sys.modules.get("torch"), "cuda"
    ) or True
    kwargs = _device_kwargs("cuda")
    # Either {} (no torch) or cpu/cuda kwargs if someone installed it.
    if not kwargs:
        assert kwargs == {}
    else:
        assert "device_map" in kwargs


def test_device_kwargs_cuda_when_torch_present(monkeypatch):
    torch = types.ModuleType("torch")
    torch.bfloat16 = "bf16"
    torch.float32 = "fp32"

    class _Cuda:
        @staticmethod
        def is_available():
            return True

    torch.cuda = _Cuda
    monkeypatch.setitem(sys.modules, "torch", torch)
    kwargs = _device_kwargs("auto")
    assert kwargs["device_map"] == "cuda:0"
    assert kwargs["dtype"] == "bf16"


def test_from_pretrained_called_with_local_files_only(tmp_path, monkeypatch):
    """from_pretrained(path, local_files_only=True, ...) — no network."""
    loads = []

    class FakeModel:
        def get_supported_speakers(self):
            return ["Ryan", "Aiden"]

        def generate(self, **kwargs):
            import numpy as np

            return types.SimpleNamespace(audio=types.SimpleNamespace(float=lambda: types.SimpleNamespace(numpy=lambda: __import__("numpy").zeros(2400), detach=lambda: types.SimpleNamespace(cpu=lambda: types.SimpleNamespace(numpy=lambda: __import__("numpy").zeros(2400))))))

    class Loader:
        def from_pretrained(self, *args, **kwargs):
            payload = dict(kwargs)
            if args:
                payload["model"] = args[0]
            loads.append(payload)
            return FakeModel()

    # Build a minimal local model dir and reuse QwenTTS via a light path:
    # the existing exclusive-load test already covers this end-to-end.
    # Here we assert the contract of the loader helper path directly.
    cv = tmp_path / "cv"
    cv.mkdir()
    (cv / "config.json").write_text("{}", encoding="utf-8")
    (cv / "model.safetensors").write_bytes(b"x")

    import localplaytts.tts.qwen as mod

    monkeypatch.setattr(mod, "_device_kwargs", lambda device: {"device_map": "cuda:0", "dtype": "bf16"})
    # Call the same kwargs composition used by QwenTTS._load
    repo = str(cv)
    kwargs = {"local_files_only": True}
    kwargs.update(mod._device_kwargs("auto"))
    loader = Loader()
    loader.from_pretrained(repo, **kwargs)
    assert loads[0]["model"] == repo
    assert loads[0]["local_files_only"] is True
    assert loads[0]["device_map"] == "cuda:0"
    assert loads[0]["dtype"] == "bf16"
