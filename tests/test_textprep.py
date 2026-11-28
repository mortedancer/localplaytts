"""Pure-function tests for skip-empty (AC 7) and stress-mode stripping (AC 8)."""
from __future__ import annotations

import json
from pathlib import Path

from localplaytts.linestatus import STATUSES, next_status
from localplaytts.tts.textprep import (
    is_speakable,
    keep_stress_marks,
    prepare_tts_text,
    pronounceable_core,
    strip_stress_marks,
)

# pc-run-fixes-10 (review): the tracked copy, not a box-only absolute path (fails on Windows)
FIXTURE = Path(__file__).parent / "fixtures" / "xai_full_vishnevy_sad_fixture.json"

ACUTE = "\u0301"


def _fixture_lines() -> list[dict]:
    fx = json.loads(FIXTURE.read_text(encoding="utf-8"))
    content = json.loads(fx["response"]["choices"][0]["message"]["content"])
    return content["lines"]


def test_empty_and_punctuation_are_not_speakable():
    assert is_speakable("") is False
    assert is_speakable("   ") is False
    assert is_speakable("...") is False
    assert is_speakable("…") is False
    assert is_speakable("— ! ? «»") is False
    assert is_speakable("!!!") is False


def test_name_only_and_stage_only_are_not_speakable():
    assert is_speakable("Дуняша.", character_name="Дуняша") is False
    assert is_speakable("Дуня́ша.", character_name="Дуняша") is False
    assert is_speakable("Лопахин:", character_name="Лопахин") is False
    assert is_speakable("(Уходит.)") is False
    assert is_speakable("Дуняша. (Уходит.)", character_name="Дуняша") is False
    # Short replies must stay speakable: import stores the name separately.
    assert is_speakable("Есть.") is True
    assert is_speakable("Первая.") is True
    assert is_speakable("Одна.", character_name="Иван") is True
    assert is_speakable("[stage_direction: Дуняша входит, подаёт Лопахину квас.]") is False
    long_stage = (
        "[stage_direction: Входит Епиходов с букетом; он в пиджаке и в ярко "
        "вычищенных сапогах, которые сильно скрипят; войдя, он роняет букет.]"
    )
    assert is_speakable(long_stage) is False


def test_nonspeech_line_types_are_skipped():
    for kind in ("heading", "stage", "stage_direction", "pause", "note"):
        assert is_speakable("Длинный текст ремарки", kind) is False


def test_real_replies_are_speakable():
    assert is_speakable("Дуняша. Слушаю. (Уходит.)") is True
    assert is_speakable("Лопа́хин. [emotion: amused] А!") is True
    assert is_speakable("Епиходов (поднимает букет). Вот Садовник прислал.") is True
    assert is_speakable("Это Дуняша.") is True
    assert is_speakable("Я пойду.") is True
    assert is_speakable("Ермолай Алексеич.", character_name="Ермолай Алексеич") is False
    assert pronounceable_core("Дуняша. Слушаю. (Уходит.)") == "Слушаю."
    assert pronounceable_core("Ермолай Алексеич. Пять лет не видались.") == "Пять лет не видались."


def test_fixture_stage_lines_are_skipped_others_speakable():
    assert FIXTURE.is_file(), "live xAI fixture must be present at %s" % FIXTURE
    lines = _fixture_lines()
    assert len(lines) == 20
    skipped = []
    kept = []
    for i, ln in enumerate(lines, 1):
        if is_speakable(ln["marked_text"]):
            kept.append(i)
        else:
            skipped.append(i)
    # Lines 5 and 12 in the live run are the bare [stage_direction: …] tags
    # that produced 0.2–4.8 s of garbage audio.
    assert skipped == [5, 12], skipped
    assert 15 in kept  # «А!» is a spoken interjection
    assert 8 in kept  # «Слушаю.» plus a parenthetical exit
    assert len(kept) == 18


def test_keep_stress_marks_keyed_on_mode_and_lora():
    lora = "/models/stress-lora"
    assert keep_stress_marks("clone", lora) is True
    assert keep_stress_marks("Base clone", lora) is True
    assert keep_stress_marks("base", lora) is True
    assert keep_stress_marks("custom_voice", lora) is False
    assert keep_stress_marks("CustomVoice", lora) is False
    assert keep_stress_marks("voice_design", lora) is False
    assert keep_stress_marks("clone", "") is False
    assert keep_stress_marks("clone", None) is False
    assert keep_stress_marks("clone", "   ") is False
    assert keep_stress_marks("custom_voice", "") is False


def test_strip_and_prepare_tts_text():
    stressed = "замо" + ACUTE + "к и зам+ок, Дуня" + ACUTE + "ша"
    assert ACUTE not in strip_stress_marks(stressed)
    assert "+" not in strip_stress_marks(stressed)
    assert strip_stress_marks(stressed) == "замок и замок, Дуняша"

    kept = prepare_tts_text(stressed, mode="clone", lora_path="/lora")
    assert kept == stressed
    stripped = prepare_tts_text(stressed, mode="custom_voice", lora_path="/lora")
    assert stripped == "замок и замок, Дуняша"
    stripped_clone = prepare_tts_text(stressed, mode="clone", lora_path="")
    assert stripped_clone == "замок и замок, Дуняша"


def test_skipped_is_an_official_status():
    assert "skipped" in STATUSES
    assert next_status("queued", {"status": "skipped"}) == "skipped"
