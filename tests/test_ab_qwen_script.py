"""pc-run-fixes #3c: scripts/ab_qwen.py dry run (mock backend, no GPU, no ASR download)."""
from __future__ import annotations

import csv
import importlib.util
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("ab_qwen", ROOT / "scripts" / "ab_qwen.py")
ab = importlib.util.module_from_spec(spec)
sys.modules["ab_qwen"] = ab
spec.loader.exec_module(ab)




def test_similarity_ignores_markup_case_yo_and_stress():
    assert ab.similarity("[сухо] Тебе́ кака́я разница. <break:300ms> Ты спишь.", "тебе какая разница ты спишь") == 1.0
    assert ab.similarity("Ещё", "еще") == 1.0
    assert ab.similarity("Вот садовник прислал", "Вм. В. В.") < 0.6




def test_clone_matrix_includes_lora_axis(tmp_path):
    args = ab.parse_args(["--backend", "mock", "--mode", "clone"])
    tags = [c["tag"] for c in ab.combos(args)]
    assert tags == ["fcp0_tg0_lora0", "fcp0_tg0_lora1", "fcp1_tg0_lora0", "fcp1_tg0_lora1",
                    "fcp1_tg1_lora0", "fcp1_tg1_lora1"]


def test_asr_never_downloads_without_flag(monkeypatch, capsys):
    calls = {}

    class WM:
        def __init__(self, name, **kw):
            calls.update(kw)
            raise RuntimeError("not cached")

    mod = type(sys)("faster_whisper")
    mod.WhisperModel = WM
    monkeypatch.setitem(sys.modules, "faster_whisper", mod)
    args = ab.parse_args(["--backend", "mock"])
    assert ab.load_asr(args) is None
    assert calls["local_files_only"] is True
    out = capsys.readouterr().out
    assert "484" in out and "--allow-asr-download" in out
