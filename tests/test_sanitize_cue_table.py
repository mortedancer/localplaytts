"""pc-run-fixes #2: the xAI sanitizer must not eat the first spoken word.

Live PC run: «Отстань. Надоел.» (Лопахин) came back intact from xAI but
``_split_cue`` turned it into ('Отстань', None, 'Надоел.').
"""
from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from localplaytts.api.app import create_app
from localplaytts.tts.mock import MockTTS
from localplaytts.xai.sanitize import _split_cue, sanitize_marked_line
from localplaytts.xai.transport import MockTransport

NAMES = ["Дуняша", "Лопахин", "Епиходов"]

# (marked_text, character, original_text, known_names, expected (name, remark, rest))
SPLIT_CASES = [
    # The PC repro, with and without known names, and with a legacy cue in original_text.
    ("Отстань. Надоел.", "Лопахин", "Отстань. Надоел.", None, (None, None, "Отстань. Надоел.")),
    ("Отстань. Надоел.", "Лопахин", "Отстань. Надоел.", ["Лопахин"], (None, None, "Отстань. Надоел.")),
    ("Отстань. Надоел.", "Лопахин", "Лопахин. Отстань. Надоел.", ["Лопахин"], (None, None, "Отстань. Надоел.")),
    ("Отстань. Надоел.", None, "Отстань. Надоел.", None, (None, None, "Отстань. Надоел.")),
    # Short first phrases of the fixture.
    ("Слушаю. Иду.", "Дуняша", "Слушаю. Иду.", NAMES, (None, None, "Слушаю. Иду.")),
    ("Ну. Я пойду.", "Епиходов", "Ну. Я пойду.", NAMES, (None, None, "Ну. Я пойду.")),
    ("Едут! Что ж это со мной...", "Дуняша", "Едут! Что ж это со мной...", NAMES, (None, None, "Едут! Что ж это со мной...")),
    ("Вот Садовник прислал. Говорит.", "Епиходов", "Вот Садовник прислал. Говорит.", NAMES, (None, None, "Вот Садовник прислал. Говорит.")),
    # Real cues: the line's character, with stress, another known name, an alias.
    ("Лопахин. Отстань. Надоел.", "Лопахин", "Отстань. Надоел.", None, ("Лопахин", None, "Отстань. Надоел.")),
    ("Лопа́хин. Отстань. Надоел.", "Лопахин", "Отстань. Надоел.", None, ("Лопахин", None, "Отстань. Надоел.")),
    ("Дуняша. Слушаю.", None, "Слушаю.", NAMES, ("Дуняша", None, "Слушаю.")),
    ("Ермолай. Отстань.", "Лопахин", "Отстань.", ["Лопахин", "Ермолай"], ("Ермолай", None, "Отстань.")),
    ("Лопахин (прислушивается). Вот, кажется, едут...", "Лопахин", "Вот, кажется, едут...", None,
     ("Лопахин", "прислушивается", "Вот, кажется, едут...")),
    # Prepended unknown proper name; remainder equals the original.
    ("Епиходов. Каждый день случается.", None, "Каждый день случается.", None, ("Епиходов", None, "Каждый день случается.")),
    # Stage direction from the original, unwrapped by the model.
    ("Вздыхает. Не могу.", "Епиходов", "(Вздыхает.) Не могу.", NAMES, (None, "Вздыхает", "Не могу.")),
]


@pytest.mark.parametrize("marked,character,original,known,expected", SPLIT_CASES)
def test_split_cue_table(marked, character, original, known, expected):
    assert _split_cue(marked, character=character, original_text=original, known_names=known) == expected


# (marked_text, character, original_text, expected spoken text, expected stage note part, text_changed)
SANITIZE_CASES = [
    ("Отстань. Надоел.", "Лопахин", "Отстань. Надоел.", "Отстань. Надоел.", "", False),
    ("Отстань. Надоел.", "Лопахин", "Лопахин. Отстань. Надоел.", "Отстань. Надоел.", "", False),
    ("Лопахин. Отста́нь. Надое́л.", "Лопахин", "Отстань. Надоел.", "Отста́нь. Надое́л.", "", False),
    ("[раздражённо] Отстань. Надоел.", "Лопахин", "Отстань. Надоел.", "[раздражённо] Отстань. Надоел.", "", False),
    ("(Вздыхает.) Не могу.", "Епиходов", "(Вздыхает.) Не могу.", "Не могу.", "Вздыхает.", False),
    ("Вздыхает. Не могу.", "Епиходов", "(Вздыхает.) Не могу.", "Не могу.", "Вздыхает", False),
    ("Дуняша. Слушаю. (Уходит.)", "Дуняша", "Слушаю. (Уходит.)", "Слушаю.", "Уходит.", False),
    ("И квасу мне принесёшь.", "Лопахин", "И квасу мне принесешь.", "И квасу мне принесёшь.", "", False),
    # Real word change is still rejected, the first word is not silently dropped.
    ("Надоел.", "Лопахин", "Отстань. Надоел.", "Надоел.", "", True),
]


@pytest.mark.parametrize("marked,character,original,spoken,note,changed", SANITIZE_CASES)
def test_sanitize_table(marked, character, original, spoken, note, changed):
    res = sanitize_marked_line(marked, original_text=original, character=character, known_names=NAMES)
    assert res.marked_text == spoken
    if note:
        assert note in res.stage_note
    assert res.text_changed is changed
    assert res.rejected is changed


def test_diff_keeps_first_word_end_to_end(data_dir):
    """Through the real diff path: model returns the PC text intact -> no change, no rejection."""

    def handler(url, headers, body):
        payload = json.loads(body["messages"][1]["content"])
        lines = []
        for ln in payload["lines"]:
            lines.append({
                "id": ln["id"],
                "character": ln["character"],
                "line_type": "dialogue",
                "marked_text": ln["original_text"],
                "stage_note": "",
            })
        return {
            "choices": [{"message": {"content": json.dumps({"lines": lines}, ensure_ascii=False)}}],
            "usage": {"prompt_tokens": 100, "completion_tokens": 100, "total_tokens": 200},
        }

    app = create_app(
        data_dir=data_dir,
        settings_override={"tts_backend": "mock", "xai_confirm_threshold_usd": 10, "xai_confirm_threshold_tokens": 10**8},
        xai_transport=MockTransport(handler),
        tts_backend=MockTTS(),
    )
    with TestClient(app) as client:
        pid = client.post("/api/v1/projects", json={"name": "Отстань"}).json()["id"]
        client.post("/api/v1/projects/%s/import" % pid, data={"text": "Лопахин: Отстань. Надоел.\nДуняша: Слушаю. Иду.\n", "fmt": "txt"})
        log = client.post("/api/v1/projects/%s/xai/requests" % pid, json={"scope": "project", "mode": "full", "confirm": True}).json()
        diff = log["result"]["diff"]
    by_text = {d["proposed"]: d for d in diff}
    assert "Отстань. Надоел." in by_text, diff
    item = by_text["Отстань. Надоел."]
    assert item["text_changed"] is False and item["rejected"] is False
    assert "Слушаю. Иду." in by_text
