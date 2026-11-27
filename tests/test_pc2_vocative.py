"""pc-run-fixes-2 #2: a leading vocative naming ANOTHER character is spoken text.

PC report: sanitize_marked_line('Соня. Ты в порядке?', original 'Соня. Ты в порядке?',
character='Астров', known_names=['Соня','Астров']) returned 'Ты в порядке?' silently.
(АСТРОВ addressing Соня).  The speaker's own name and an
original stage direction are still cues; another name the model PREPENDED (not in the
original) is still dropped.
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from localplaytts.api.app import create_app
from localplaytts.tts.mock import MockTTS
from localplaytts.xai.sanitize import _split_cue, sanitize_marked_line
from localplaytts.xai.transport import MockTransport

FIXTURE = Path(__file__).resolve().parents[1] / "examples" / "chekhov_medved.txt"
LINES = FIXTURE.read_text(encoding="utf-8").split("\n")
OUT = re.compile(r"^(ЛУКА|ПОПОВА|СМИРНОВ)(?: \(([^()]*)\))?\. (.*)$")
NAMES = ["Соня", "Астров"]


@pytest.mark.parametrize("original", ["Соня. Ты в порядке?", "[тихо] Соня. Подержи меня.", "Соня. Ну что ты молчишь?"])
def test_vocative_lines_survive(original):
    assert re.search(r"(^|\] )Соня\.", original)
    stressed = original.replace("Соня", "Со\u0301ня")
    for marked in (original, stressed, "[мягко] " + original if not original.startswith("[") else original):
        r = sanitize_marked_line(marked, original_text=original, character="Астров", known_names=NAMES)
        assert "Со" in r.marked_text and r.marked_text.replace("\u0301", "").count("Соня") == original.count("Соня"), r
        assert r.text_changed is False and r.rejected is False


TABLE = [
    # (marked, original, character, aliases, expected spoken)
    # PC repro, plain / stressed / with a pause.
    ("Соня. Ты в порядке?", "Соня. Ты в порядке?", "Астров", None, "Соня. Ты в порядке?"),
    ("Со́ня. Ты в поря́дке? <break:300ms>", "Соня. Ты в порядке?", "Астров", None, "Со́ня. Ты в поря́дке? <break:300ms>"),
    # Only the vocative.
    ("Соня.", "Соня.", "Астров", None, "Соня."),
    # The speaker's own name is still a cue (model prepended it).
    ("Астров. Ты в порядке?", "Ты в порядке?", "Астров", None, "Ты в порядке?"),
    ("АСТРОВ. Ты в порядке?", "Ты в порядке?", "Астров", None, "Ты в порядке?"),
    # Own alias.
    ("Миша. Ты в порядке?", "Ты в порядке?", "Астров", ["Миша"], "Ты в порядке?"),
    # Another character's name the model prepended (not in the original): dropped.
    ("Соня. Ты в порядке?", "Ты в порядке?", "Астров", None, "Ты в порядке?"),
    # Stage direction from the original, unwrapped by the model: a remark, not speech.
    ("Вздыхает. Соня, иди сюда.", "(Вздыхает.) Соня, иди сюда.", "Астров", None, "Соня, иди сюда."),
    # Legacy original with the speaker's cue kept, vocative after it.
    ("Соня. Ты в порядке?", "Астров. Соня. Ты в порядке?", "Астров", None, "Соня. Ты в порядке?"),
]


@pytest.mark.parametrize("marked,original,character,aliases,spoken", TABLE)
def test_vocative_vs_cue_table(marked, original, character, aliases, spoken):
    r = sanitize_marked_line(marked, original_text=original, character=character,
                             known_names=NAMES + list(aliases or []), speaker_aliases=aliases)
    assert r.marked_text == spoken
    assert r.text_changed is False


def test_split_cue_vocative_is_not_a_cue():
    assert _split_cue("Соня. Ты в порядке?", character="Астров", original_text="Соня. Ты в порядке?",
                      known_names=NAMES) == (None, None, "Соня. Ты в порядке?")


def test_whole_play_roundtrip_changes_nothing():
    """Every dialogue line of the classic example, returned unchanged by the model, stays unchanged."""
    bad = []
    for raw in LINES:
        m = OUT.match(raw)
        if not m:
            continue
        speaker = m.group(1).capitalize()
        text = m.group(3)
        if "(" in text:  # inline stage remarks are not spoken; the sanitizer strips them on purpose
            continue
        r = sanitize_marked_line(text, original_text=text, character=speaker, known_names=["Лука", "Попова", "Смирнов"])
        if r.text_changed or r.rejected or r.marked_text.split() != text.split():
            bad.append((raw, r.marked_text))
    assert bad == []


def test_diff_keeps_vocative_end_to_end(data_dir):
    def handler(url, headers, body):
        payload = json.loads(body["messages"][1]["content"])
        lines = [{"id": ln["id"], "character": ln["character"], "line_type": "dialogue",
                  "marked_text": ln["original_text"].replace("Соня", "Со\u0301ня"), "stage_note": ""}
                 for ln in payload["lines"]]
        return {"choices": [{"message": {"content": json.dumps({"lines": lines}, ensure_ascii=False)}}],
                "usage": {"prompt_tokens": 100, "completion_tokens": 100, "total_tokens": 200}}

    app = create_app(
        data_dir=data_dir,
        settings_override={"tts_backend": "mock", "xai_confirm_threshold_usd": 10, "xai_confirm_threshold_tokens": 10**8},
        xai_transport=MockTransport(handler), tts_backend=MockTTS(),
    )
    text = "Соня: Сколько времени?\nАстров: Соня. Ты в порядке?\nАстров: [тихо] Соня. Подержи меня.\n"
    with TestClient(app) as client:
        pid = client.post("/api/v1/projects", json={"name": "Обращение"}).json()["id"]
        client.post("/api/v1/projects/%s/import" % pid, data={"text": text, "fmt": "txt"})
        log = client.post("/api/v1/projects/%s/xai/requests" % pid, json={"mode": "full", "confirm": True}).json()
        diff = log["result"]["diff"]
        proposed = sorted(d["proposed"] for d in diff)
        assert "Со\u0301ня. Ты в порядке?" in proposed, diff
        assert "[тихо] Со\u0301ня. Подержи меня." in proposed, diff
        assert not any(d["rejected"] for d in diff)
