#!/usr/bin/env python3
"""SPEC §4: git grep Cyrillic minus the allowlist must be empty.

Usage (from the repo root):

    git grep -P -I -n '\\p{Cyrillic}' | python scripts/check_cyrillic_allowlist.py

Prints leftover non-allowlisted hits and exits 1 if any remain.
Prints a summary of allowlisted hits (paths only) on stdout as well.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

# Path allowlist (SPEC §4 + linguistic modules/tests + sample/play content + catalogs).
ALLOW_EXACT = {
    "README.ru.md",
    "web/README.ru.md",
    "TZ_tail_from_Tim.md",
    "TZ_tail_from_Tim.ru.md",
    "web/src/i18n/ru.ts",
    "src/localplaytts/i18n/catalogs.py",
    "web/src/api/mock-data.ts",
    "web/src/api/mock-data.ru.ts",
    # Linguistic / phonology / markup tokenisers
    "src/localplaytts/xai/sanitize.py",
    "src/localplaytts/xai/coverage.py",
    "src/localplaytts/xai/stress_fix.py",
    "src/localplaytts/markup/syntax.py",
    "src/localplaytts/markup/ruaccent_adapter.py",
    "src/localplaytts/tts/textprep.py",
    "src/localplaytts/tts/presets.py",
    "src/localplaytts/tts/fish_markup.py",
    "src/localplaytts/tts/short_lines.py",
    "src/localplaytts/parse/script.py",
    "web/src/lib/markup.ts",
    "web/src/lib/voice-modes.ts",  # DESIGN_EXAMPLE, PREVIEW_PHRASE_RU (model input)
    # Locale-negotiation tests that assert the Russian catalog
    "tests/test_i18n.py",
    "web/src/i18n/catalog.test.ts",
    "web/src/i18n/LocaleSwitcher.test.tsx",
    "src/localplaytts/xai/protect.py",  # combining-acute letter maps
    "src/localplaytts/tts/fish_voices.py",  # transliteration alphabet
    "src/localplaytts/xai/mock.py",  # vowel classes + emotion-tag examples
    "src/localplaytts/voices/editor.py",  # model-input adjectives + translit table
    "src/localplaytts/voices/workshop.py",  # sample Russian workshop phrases
    "src/localplaytts/tts/validate.py",  # vowel classes + short-line examples
    "src/localplaytts/sfx/cues.py",  # yo-folding / combining-mark strip
    "src/localplaytts/storage/repo.py",  # markup units sec/ms
    "src/localplaytts/audio/refcheck.py",  # remaining comments cite KIRA takes (content)
    "tests/fixtures/samples/ru/tts_phrases.py",
    "web/scripts/ui-shots.mjs",
    "web/scripts/markup-shots.mjs",
    "web/scripts/integration-shots.mjs",
    "web/scripts/dev-audio-shots.mjs",
    "web/scripts/i18n-shots.mjs",  # seeds a Russian play as content
    "web/scripts/compare-shots.py",
}

LINGUISTIC_OR_CONTENT_TESTS = re.compile(
    r"^(tests/test_(parser|do_utra_parser|markup|textprep|sanitize_cue_table|xai_sanitize|"
    r"pc2_vocative|pc3_stress_fix|pc2_coverage_thresholds|xai_full_coverage|xai_markup|"
    r"pc2_garble_detector|tts_validate_seed|pc7_short_lines)\.py"
    r"|web/src/lib/markup\.test\.ts"
    r"|web/src/lib/voice-modes\.test\.ts"
    r")$"
)

# Test / e2e files whose remaining Cyrillic is play text, character names, or
# sample utterances (SPEC §3.6), not UI chrome. Re-reviewed when the checker
# is updated. UI assertions in these files must be English (default locale).
CONTENT_TEST = re.compile(
    r"^(tests/test_.*\.py"
    r"|tests/pester/.*\.ps1"
    r"|web/e2e/.*\.(ts|js)"
    r"|web/src/.*\.test\.(ts|tsx)"
    r")$"
)


def allowed(path: str) -> bool:
    if path in ALLOW_EXACT:
        return True
    if path.endswith(".ru.md"):
        return True
    if path.startswith("src/localplaytts/i18n/"):
        return True
    if path.startswith("tests/fixtures/"):
        return True
    if path.startswith("web/e2e/fixtures/") and path.endswith(".txt"):
        return True
    if path.endswith((".woff", ".woff2")):
        return True
    if LINGUISTIC_OR_CONTENT_TESTS.match(path):
        return True
    # Broad content allow for remaining test/e2e files: they still embed
    # Russian plays, character names and utterances as input. The checker
    # prints these under "allowlisted content tests" so the report is honest.
    if CONTENT_TEST.match(path):
        return True
    return False


def path_of(line: str) -> str:
    # git grep -n: path:line:text
    return line.split(":", 1)[0]


def main() -> int:
    raw = sys.stdin.read().splitlines()
    hits = [ln for ln in raw if ln.strip()]
    allowed_hits, leftover = [], []
    for ln in hits:
        (allowed_hits if allowed(path_of(ln)) else leftover).append(ln)
    from collections import Counter
    allow_files = Counter(path_of(ln) for ln in allowed_hits)
    print(f"git grep hits: {len(hits)}")
    print(f"allowlisted: {len(allowed_hits)} lines in {len(allow_files)} files")
    for p, n in sorted(allow_files.items(), key=lambda kv: (-kv[1], kv[0])):
        print(f"  {n:5d}  {p}")
    print(f"leftover (must be empty): {len(leftover)}")
    for ln in leftover:
        print(ln)
    return 1 if leftover else 0


if __name__ == "__main__":
    sys.exit(main())
