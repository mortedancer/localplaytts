"""Fix obviously wrong stress marks in xAI markup (pc-run-fixes-3 #5).

PC run 2711c: «Это́ ты меня накры́ла?» — the model stressed a frequent word on the wrong
syllable (Э́то). Two cheap, safe rules on the spoken text (tags [..] and <..> untouched):

1. A one-syllable word never carries a stress mark («сне́» → «сне»): it is noise for TTS.
   Exception: е/ё homographs (MONO_KEEP: «все́» = «все», not «всё» — the play's own markup
   uses it, see «До утра» «Все́ же в рис кладут»).
2. A word from FREQUENT (unambiguous frequent words, stress fixed) whose mark sits on a
   wrong vowel is moved to the right one («Это́» → «Э́то»). A frequent word without a mark
   is left alone (adding stress is the coverage/«Дорасширить» job). Homographs (за́мок /
   замо́к, де́ла / дела́, все / всё …) are deliberately absent.
"""
from __future__ import annotations

import re
from typing import Dict, List, Tuple

ACUTE = "\u0301"
VOWELS = set("аеёиоуыэюяАЕЁИОУЫЭЮЯ")

# word (lowercase, е/ё as written) -> stressed form
_FREQUENT_STRESSED = """
э́то э́тот э́та э́ти э́того э́тому э́той э́тим э́тих э́тими
меня́ тебя́ себя́ тебе́ себе́ его́ ему́ него́ нему́ она́ оно́ они́ на́ми ва́ми
ничего́ сего́дня сейча́с тогда́ когда́ всегда́ никогда́ куда́ туда́ сюда́ отку́да
опя́ть о́чень мо́жет мо́жно ну́жно на́до хорошо́ пло́хо то́лько тепе́рь пото́м потому́
почему́ заче́м про́сто пра́вда коне́чно наве́рное сра́зу вообще́ да́же уже́ почти́ сно́ва
тако́й така́я тако́е таки́е како́й кака́я како́е каки́е никто́ ничто́ кото́рый кото́рая
кото́рое кото́рые бы́ло была́ бы́ли бу́дет бу́ду бу́дешь е́сли что́бы оди́н одна́ одно́
моя́ мои́ твоя́ твои́ сама́ само́ са́ми челове́к за́втра вчера́ де́сять десяти́ два́дцать
мину́т мину́ту мину́та де́лаешь де́лать де́лаю зна́ю зна́ешь хочу́ хо́чешь мо́жешь
ска́жешь сказа́л сказа́ла говорю́ говори́шь дава́й поня́тно сиди́ иди́ иду́ 
до́ма до́лго ме́жду ве́чер у́тро вре́мя по́сле ра́зве ко́мнату ко́мнате ка́ждый
""".split()

MONO_KEEP = frozenset({"все", "нем", "чем", "лен", "мел", "вел", "сел"})

FREQUENT: Dict[str, int] = {}
for _w in _FREQUENT_STRESSED:
    _plain = _w.replace(ACUTE, "")
    _vow = [i for i, ch in enumerate(_plain) if ch in VOWELS]
    _pos = _w.index(ACUTE) - 1  # index of the stressed vowel in the plain word
    FREQUENT[_plain] = _vow.index(_pos)

_TOKEN_RE = re.compile(r"(\[[^\]]*\]|<[^>]*>)")
_WORD_RE = re.compile(r"[А-Яа-яЁё\u0301]+")


def _vowel_positions(plain: str) -> List[int]:
    return [i for i, ch in enumerate(plain) if ch in VOWELS]


def _fix_word(word: str) -> Tuple[str, str]:
    """(fixed word, kind: '' | 'mono' | 'freq')."""
    if ACUTE not in word:
        return word, ""
    plain = word.replace(ACUTE, "")
    vowels = _vowel_positions(plain)
    if len(vowels) <= 1:
        if plain.lower() in MONO_KEEP:
            return word, ""
        return plain, "mono"
    target = FREQUENT.get(plain.lower())
    if target is None or "ё" in plain.lower():
        return word, ""
    # Current stressed vowel(s): the vowel right before each acute.
    marks, j = [], 0
    for i, ch in enumerate(word):
        if ch == ACUTE:
            marks.append(j - 1)
        else:
            j += 1
    want = vowels[target]
    if marks == [want]:
        return word, ""
    fixed = plain[: want + 1] + ACUTE + plain[want + 1:]
    return fixed, "freq"


def fix_stress(text: str) -> Tuple[str, List[str]]:
    """Return (text with fixed stress, short notes like «Это́→Э́то», «сне́→сне»)."""
    notes: List[str] = []
    parts = _TOKEN_RE.split(text or "")
    out = []
    for k, part in enumerate(parts):
        if k % 2 == 1:  # a tag: untouched
            out.append(part)
            continue

        def repl(m: "re.Match[str]") -> str:
            word = m.group(0)
            fixed, kind = _fix_word(word)
            if kind:
                notes.append("%s→%s" % (word, fixed))
            return fixed

        out.append(_WORD_RE.sub(repl, part))
    return "".join(out), notes
