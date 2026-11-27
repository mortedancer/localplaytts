from __future__ import annotations

import io

from localplaytts.parse.script import parse_bytes, parse_text


SAMPLE = """АКТ I. Усадьба
Сцена 1. Гостиная
Иван: Привет, Мария.
[Мария] Здравствуй.
(Уходит.)
"""


def test_colon_and_bracket_and_headings():
    script = parse_text(SAMPLE, "txt")
    assert len(script.acts) == 1
    assert "Акт I" in script.acts[0].title or "Акт" in script.acts[0].title
    assert len(script.scenes) == 1
    assert "Сцена 1" in script.scenes[0].title
    lines = script.scenes[0].lines
    assert lines[0].character == "Иван"
    assert lines[0].original_text.startswith("Привет")
    assert lines[1].character == "Мария"
    assert lines[1].original_text.startswith("Здравствуй")
    assert lines[2].line_type == "stage_direction"
    assert "Уходит" in lines[2].original_text
    assert "Иван" in script.characters and "Мария" in script.characters


def test_entities_use_official_field_names():
    script = parse_text(SAMPLE, "txt")
    ents = script.to_entities("proj1")
    line = ents["lines"][0]
    assert "original_text" in line
    assert "marked_text" in line
    assert "markup_source" in line
    assert line["markup_source"] == "manual"
    assert "params" in line
    assert line["status"] == "draft"
    scene = ents["scenes"][0]
    assert scene["project_id"] == "proj1"
    assert "order" in scene
    ch = ents["characters"][0]
    assert "voice_profile" in ch
    assert "default_instruct" in ch


def test_markdown_heading_as_scene():
    script = parse_text("# Лес\nИван: Тише.\n", "md")
    assert script.scenes[0].title == "Лес"
    assert script.scenes[0].lines[0].character == "Иван"


def test_json_script():
    raw = '{"scenes":[{"title":"Сад","lines":[{"character":"Пётр","text":"Где все?"}]}]}'
    script = parse_text(raw, "json")
    assert script.scenes[0].title == "Сад"
    assert script.scenes[0].lines[0].character == "Пётр"
    assert script.scenes[0].lines[0].original_text == "Где все?"


def test_srt():
    raw = """1
00:00:01,000 --> 00:00:02,000
Иван: Раз

2
00:00:03,000 --> 00:00:04,000
[Мария] Два
"""
    script = parse_text(raw, "srt")
    assert script.scenes[0].lines[0].character == "Иван"
    assert script.scenes[0].lines[0].original_text == "Раз"
    assert script.scenes[0].lines[1].character == "Мария"


def test_docx_roundtrip():
    from docx import Document

    buf = io.BytesIO()
    doc = Document()
    doc.add_paragraph("Сцена 1")
    doc.add_paragraph("Анна: Док-текст.")
    doc.save(buf)
    script = parse_bytes(buf.getvalue(), filename="play.docx")
    assert any(ln.character == "Анна" for sc in script.scenes for ln in sc.lines)
