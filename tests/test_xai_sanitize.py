"""xai_markup_scope: SFX detector, placeholder wrap/restore, sanitizer freeze, instruct, Latin acute."""
from __future__ import annotations

from localplaytts.xai.protect import (
    fold_latin_acutes, is_sfx_text, is_non_speech, placeholder_for, protect_payload_line,
    restore_non_speech_text, rewrite_latin_acutes, speech_after_instruct, strip_instruct,
)
from localplaytts.xai.sanitize import sanitize_marked_line


def test_sfx_detector():
    assert is_sfx_text("ЗВУК: плед сползает на пол.")
    assert is_sfx_text("ЗВУК : щелчок.")
    assert is_sfx_text("пауза. ЗВУК: она поднимает плед с пола — шорох — и бросает на кресло.")
    assert is_sfx_text("тишина. ЗВУК: клик.")
    assert not is_sfx_text("Не это. Опять не это.")
    assert not is_sfx_text("Кровля его дома.")
    assert is_non_speech("stage_direction", "пауза")
    assert is_non_speech("heading", "«ДО УТРА»")
    assert is_non_speech("dialogue", "ЗВУК: клик.")  # token in the text


def test_placeholder_wrap_and_restore():
    line = {"id": "e8ba918692234d3997f7dfc47a1cc7d5", "original_text": "ЗВУК: плед сползает на пол.",
            "line_type": "stage_direction"}
    wrapped = protect_payload_line(line)
    assert wrapped["original_text"] == placeholder_for(line["id"], line["original_text"], "stage_direction")
    assert "ЗВУК:" not in wrapped["original_text"]
    assert restore_non_speech_text(line["original_text"], wrapped["original_text"], None, "stage_direction") == line["original_text"]
    # typo'd stage_note must not replace the original
    typo = "ЗВУК: она выдёргивает из сумки что-то, бросает обратно. Молция — до конца, заедает, назад."
    orig = "ЗВУК: она выдёргивает из сумки что-то, бросает обратно. Молния — до конца, заедает, назад."
    assert restore_non_speech_text(orig, "", typo, "stage_direction") == orig


def test_sanitize_does_not_empty_sfx_or_remarks_or_heading():
    cases = [
        ("ЗВУК: плед сползает на пол.", "stage_direction", "ЗВУК: плед сползает на пол."),
        ("пауза. ЗВУК: шорох.", "stage_direction", "пауза. ЗВУК: шорох."),
        ("пауза", "stage_direction", "пауза"),
        ("Кровля его дома.", "stage_direction", "Кровля его дома."),
        ("«ДО УТРА»", "heading", "«ДО УТРА»"),
    ]
    for orig, kind, _ in cases:
        s = sanitize_marked_line("", original_text=orig, line_type=kind, stage_note=orig)
        assert s.marked_text == orig, (orig, s.marked_text)
        assert s.text_changed is False and s.rejected is False


def test_empty_plus_stage_note_is_restored():
    orig = "ЗВУК: щелчок круглой крышки."
    s = sanitize_marked_line("", original_text=orig, line_type="stage_direction", stage_note=orig)
    assert s.marked_text == orig and not s.rejected


def test_instruct_plus_dialogue_keeps_speech():
    orig = "instruct: «тихо и сухо, …» Ну скажи ей. Три слова. Вслух, Федя."
    assert speech_after_instruct(orig).startswith("Ну скажи ей.")
    s = sanitize_marked_line("", original_text=orig, line_type="dialogue")
    assert "Ну скажи ей" in s.marked_text
    assert "instruct" not in s.marked_text.lower()
    assert not s.rejected
    # desired path: comment dropped, speech + markup kept
    s2 = sanitize_marked_line("[тихо и сухо] Не э́то. Опя́ть не э́то.",
                              original_text="instruct: «тихо и сухо, …» Не это. Опять не это.",
                              line_type="dialogue")
    assert "Не э́то" in s2.marked_text or "Не это" in strip_instruct(s2.marked_text)
    assert not s2.rejected


def test_latin_acute_is_not_a_wording_reject():
    s = sanitize_marked_line("минимáльного", original_text="минимального")
    assert not s.rejected
    assert "á" not in s.marked_text
    assert fold_latin_acutes("минимáльного") == "минимального"
    assert "а́" in rewrite_latin_acutes("минимáльного") or "а" in s.marked_text


def test_real_lemma_change_still_rejected():
    s = sanitize_marked_line("починит", original_text="починят")
    assert s.rejected and s.text_changed
