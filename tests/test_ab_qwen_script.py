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


def test_default_text_is_scene_1_of_the_classic_example_without_markup():
    lines = ab.load_lines(ab.DEFAULT_SCRIPT, 1, 18)
    assert ab.DEFAULT_SCRIPT.name == "chekhov_medved.txt"
    assert len(lines) == 15
    assert lines[0]["character"] == "ЛУКА" and lines[0]["plain"].startswith("нехорошо барыня")
    for ln in lines:
        assert ln["character"] in {"ЛУКА", "ПОПОВА"}
        for bad in ("[", "]", "<", ">", "\u0301", "решительно", "вздрагивает", "со вздохом"):
            assert bad not in ln["plain"], ln


def test_similarity_ignores_markup_case_yo_and_stress():
    assert ab.similarity("[сухо] Тебе́ кака́я разница. <break:300ms> Ты устал.", "тебе какая разница ты устал") == 1.0
    assert ab.similarity("Ещё", "еще") == 1.0
    assert ab.similarity("Вот садовник прислал", "Вм. В. В.") < 0.6


def test_dry_run_matrix_determinism_and_reports(tmp_path, monkeypatch):
    class FakeAsr:
        name = "fake"

        def transcribe(self, wav):
            return FIRST if "_l01_" in Path(wav).name else "что-то не то"

    FIRST = ab.load_lines(ab.DEFAULT_SCRIPT, 1, 1)[0]["plain"]
    monkeypatch.setattr(ab, "load_asr", lambda args: FakeAsr())
    out = tmp_path / "ab"
    rc = ab.main(["--backend", "mock", "--max-lines", "3", "--seeds", "1,2", "--repeat", "2", "--out", str(out)])
    assert rc == 0
    summary = json.loads((out / "summary.json").read_text(encoding="utf-8"))
    # custom_voice: talker graph needs fcp, LoRA only for clone -> 3 combinations.
    assert [s["combo"] for s in summary] == ["fcp0_tg0_lora0", "fcp1_tg0_lora0", "fcp1_tg1_lora0"]
    for s in summary:
        assert s["takes"] == 3 * 2 * 2
        assert s["determinism_hash_pct"] == 100.0
        assert s["intelligible_per_seed"] == "1:1/3 2:1/3"
    rows = list(csv.DictReader((out / "takes.csv").open(encoding="utf-8-sig")))
    assert len(rows) == 36 and rows[0]["plain"] == FIRST
    report = (out / "report.md").read_text(encoding="utf-8")
    assert "≥16/18" in report and "chekhov_medved.txt" in report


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
