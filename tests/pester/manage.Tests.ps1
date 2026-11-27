# Pester tests for scripts/manage.ps1 (pc-run-fixes #6, pc-run-fixes-2 #4).
# Run on the Windows PC:
#   Invoke-Pester .\tests\pester\manage.Tests.ps1
# Works with Pester 3.4 (built into Windows) AND Pester 4/5: no `Should` operator and no
# BeforeAll — Pester 3 needs `Should Be`, Pester 5 rejects it and needs `Should -Be`, so the
# checks are plain `if (...) { throw }` and every It resolves its own paths (Pester 5 does
# not see helper functions or variables defined outside BeforeAll at run time).
# Patterns avoid Cyrillic: python's piped output may come back in cp1251/cp866, which
# PowerShell 5.1 would not match against a UTF-8 literal. Saved as UTF-8 with BOM anyway.
# Read-only: they only print the backend/status, never start or stop anything.

Describe "manage.ps1" {
    It "shows the TTS backend and where it comes from" {
        $Manage = Join-Path $PSScriptRoot "..\..\scripts\manage.ps1"
        $out = & $Manage backend 2>&1 | Out-String
        if (-not ($LASTEXITCODE -eq 0)) { throw "manage backend: код выхода $LASTEXITCODE`n$out" }
        if (-not ($out -match "TTS-\S+ .*(mock|qwen) \(\S+: (env|settings|default)\)")) { throw "нет строки про бэкенд:`n$out" }
    }
    It "knows the restart/backend options" {
        $Manage = Join-Path $PSScriptRoot "..\..\scripts\manage.ps1"
        $out = & $Manage restart --help 2>&1 | Out-String
        if (-not ($out -match "--backend")) { throw "restart --help без --backend:`n$out" }
    }
    It "status web prints a line for web" {
        $Manage = Join-Path $PSScriptRoot "..\..\scripts\manage.ps1"
        $out = & $Manage status web 2>&1 | Out-String
        if (-not ($LASTEXITCODE -eq 0)) { throw "manage status web: код выхода $LASTEXITCODE`n$out" }
        if (-not ($out -match "(?m)^web")) { throw "нет строки web:`n$out" }
    }
}
