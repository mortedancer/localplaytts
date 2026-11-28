"""pc-run-fixes-3 #5: wrong stress on frequent words is corrected, one-syllable words lose
their stress mark (PC run 2711c: «Это́ ты меня накры́ла?»)."""
from __future__ import annotations

import pytest

from localplaytts.xai.coverage import line_features
from localplaytts.xai.sanitize import sanitize_marked_line
from localplaytts.xai.stress_fix import ACUTE, FREQUENT, MONO_KEEP, VOWELS, _FREQUENT_STRESSED, fix_stress

NAMES = ["Кира", "Фёдор"]


@pytest.mark.parametrize("src,expected", [
    ("Это́ ты меня накры́ла?", "Э́то ты меня накры́ла?"),
    ("[осторожно] <break:700ms> Это́ ты меня́ накры́ла?", "[осторожно] <break:700ms> Э́то ты меня́ накры́ла?"),
    ("Ты сам. Во сне́.", "Ты сам. Во сне."),
    ("То́т са́м ко́т.", "Тот сам кот."),
    ("Хо́рошо́, тебя́.", "Хорошо́, тебя́."),          # two marks on a frequent word -> the right one
    ("ЭТО́ ты.", "Э́ТО ты."),                         # case kept
    ("Э́то хорошо́, ме́ня.", "Э́то хорошо́, меня́."),
    ("Все́ же в рис кладут.", "Все́ же в рис кладут."),  # е/ё homograph mark kept
    ("Это ты.", "Это ты."),                           # no mark: nothing added
    ("За́мок и замо́к.", "За́мок и замо́к."),          # homographs untouched
    ("[сне́] <break:300ms> Ки́ра.", "[сне́] <break:300ms> Ки́ра."),  # tags untouched
])
def test_fix_stress_table(src, expected):
    assert fix_stress(src)[0] == expected


def test_dictionary_is_well_formed():
    for w in _FREQUENT_STRESSED:
        assert w.count(ACUTE) == 1, w
        plain = w.replace(ACUTE, "")
        assert sum(ch in VOWELS for ch in plain) >= 2, w
        assert plain[w.index(ACUTE) - 1] in VOWELS, w
    assert FREQUENT["это"] == 0 and FREQUENT["хорошо"] == 2 and FREQUENT["меня"] == 1
    assert "все" in MONO_KEEP


def test_sanitize_fixes_stress_without_rejecting():
    r = sanitize_marked_line("[осторожно] <break:700ms> Это́ ты меня́ накры́ла? Во сне́.",
                             original_text="Это ты меня накрыла? Во сне.", character="Фёдор", known_names=NAMES)
    assert r.marked_text == "[осторожно] <break:700ms> Э́то ты меня́ накры́ла? Во сне."
    assert r.text_changed is False and r.rejected is False
    assert any("исправлены ударения: Это́→Э́то" in w for w in r.warnings)
    assert not any("сне" in w for w in r.warnings)  # one-syllable cleanup is silent


def test_vocative_and_coverage_unaffected():
    r = sanitize_marked_line("Ки́ра. Ты в поря́дке? <break:300ms>", original_text="Кира. Ты в порядке?",
                             character="Фёдор", known_names=NAMES)
    assert r.marked_text == "Ки́ра. Ты в поря́дке? <break:300ms>" and not r.text_changed
    fixed = fix_stress("[тихо] Без десяти́ ча́с.")[0]
    assert fixed == "[тихо] Без десяти́ час." and line_features(fixed)["stress"] is True
