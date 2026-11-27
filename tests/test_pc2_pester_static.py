"""pc-run-fixes-2 #4: the Pester file must run on Pester 3.4 (Windows built-in) and 5.

No pwsh on the box, so this is a static guard: no `Should` (3.x and 5.x syntaxes are
mutually incompatible), no BeforeAll/top-level helpers (unseen at run time in Pester 5),
no Cyrillic in -match patterns (console code page), UTF-8 BOM for PowerShell 5.1.
"""
from __future__ import annotations

import re
from pathlib import Path

PESTER = Path(__file__).parent / "pester" / "manage.Tests.ps1"


def test_pester_file_is_version_neutral():
    raw = PESTER.read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf")
    code = "\n".join(l for l in raw.decode("utf-8-sig").splitlines() if not l.lstrip().startswith("#"))
    assert not re.search(r"\bShould\b", code)
    assert "BeforeAll" not in code and "BeforeEach" not in code
    assert not re.search(r"^\s*function\b", code, re.M)
    for pattern in re.findall(r'-match\s+"([^"]*)"', code):
        assert not re.search(r"[А-Яа-яЁё]", pattern), pattern
    assert code.count("It \"") == 3
