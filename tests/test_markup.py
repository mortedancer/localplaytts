from __future__ import annotations

from localplaytts.markup.ruaccent_adapter import RuAccentAdapter
from localplaytts.markup.syntax import acute_to_plus, parse_markup, plan_tts, plus_to_acute, spoken_text


def test_plus_and_acute_roundtrip():
    plus = "зам+ок сто+ит"
    acute = plus_to_acute(plus)
    assert "\u0301" in acute
    assert "+" not in acute
    assert acute_to_plus(acute) == plus


def test_stress_in_plan_uses_lora_acute():
    plan = plan_tts("Это зам+ок на горе.")
    assert "о\u0301" in plan["text"] or "замо́к" in plan["text"] or "\u0301" in plan["text"]
    assert "зам+ок" in plan["text_plus"]
    assert "+" not in plan["text"]


def test_emotion_instruct_break_rate_whisper_note():
    text = (
        '[устало, сквозь слёзы] instruct: "говори тихо" '
        "Начало... <break:800ms> <rate:0.85> дальше "
        "<emphasis>важно</emphasis> [шёпотом] секрет. // note: не читать вслух"
    )
    doc = parse_markup(text)
    assert "устало, сквозь слёзы" in doc.emotions
    assert doc.instruct == "говори тихо"
    assert doc.rate == 0.85
    assert doc.whisper is True
    assert doc.emphasis is True
    assert doc.notes and "не читать вслух" in doc.notes[0]
    spoken = spoken_text(doc)
    assert "не читать" not in spoken
    assert "note" not in spoken.lower()
    plan = plan_tts(text)
    pauses = [p["ms"] for p in plan["pauses"]]
    assert 400 in pauses  # ellipsis
    assert 800 in pauses
    assert plan["rate"] == 0.85
    assert "шёпотом" in (plan["instruct"] or "")
    assert "говори тихо" in (plan["instruct"] or "")


def test_ruaccent_adapter_fallback_does_not_download():
    adapter = RuAccentAdapter(enabled=True, allow_download=False)
    result = adapter.process("на двери висит замок")
    assert result["ok"] is False
    assert result["marked_text"] == "на двери висит замок"
    assert result["source"] == "local"
    info = adapter.info()
    assert info["sizes"]["turbo3.1"]["onnx_bytes"] == 359306923
