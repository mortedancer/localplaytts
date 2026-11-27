"""Windows Task Scheduler autostart (dry-run by default). Linux: print a unit example only."""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from typing import List, Tuple

from localplaytts.ops.context import ManageContext

TASK_NAME = "LocalPlayTTS"


def windows_start_command(ctx: ManageContext) -> str:
    ps1 = ctx.root / "scripts" / "manage.ps1"
    # PowerShell 5.1: run the wrapper, start all.
    return (
        'powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%s" start all'
        % ps1
    )


def schtasks_create(ctx: ManageContext) -> List[str]:
    # ONLOGON, limited rights, current user. /F to overwrite.
    return [
        "schtasks",
        "/Create",
        "/TN",
        TASK_NAME,
        "/TR",
        windows_start_command(ctx),
        "/SC",
        "ONLOGON",
        "/RL",
        "LIMITED",
        "/F",
    ]


def schtasks_delete() -> List[str]:
    return ["schtasks", "/Delete", "/TN", TASK_NAME, "/F"]


def systemd_user_example(ctx: ManageContext) -> str:
    sh = ctx.root / "scripts" / "manage.sh"
    workdir = ctx.root
    return """# Linux: автозапуск через schtasks не поддерживается.
# Пример unit-файла systemd --user (НЕ устанавливается этим скриптом):
#
# ~/.config/systemd/user/localplaytts.service
[Unit]
Description=LocalPlayTTS (ПьесаОзвучка)
After=default.target

[Service]
Type=oneshot
RemainAfterExit=yes
WorkingDirectory={workdir}
ExecStart={sh} start all
ExecStop={sh} stop all

[Install]
WantedBy=default.target

# Затем (сами, это не выполняется автоматически):
#   systemctl --user daemon-reload
#   systemctl --user enable --now localplaytts.service
""".format(workdir=workdir, sh=sh)


def autostart_install(ctx: ManageContext, *, yes: bool = False) -> Tuple[int, List[str]]:
    lines: List[str] = []
    if not sys.platform.startswith("win"):
        lines.append("Автозапуск через Планировщик заданий Windows на этой ОС недоступен.")
        lines.append(systemd_user_example(ctx))
        return 0, lines
    cmd = schtasks_create(ctx)
    shown = " ".join(_quote(c) for c in cmd)
    if not yes:
        lines.append("[dry-run] команда не выполняется (передайте --yes для установки):")
        lines.append("  " + shown)
        return 0, lines
    lines.append("$ " + shown)
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.stdout:
        lines.append(proc.stdout.strip())
    if proc.returncode != 0:
        if proc.stderr:
            lines.append(proc.stderr.strip())
        return proc.returncode, lines
    lines.append("задача %s создана." % TASK_NAME)
    return 0, lines


def autostart_uninstall(ctx: ManageContext, *, yes: bool = False) -> Tuple[int, List[str]]:
    lines: List[str] = []
    if not sys.platform.startswith("win"):
        lines.append("Автозапуск Windows на этой ОС не установлен. Пример снятия systemd --user:")
        lines.append("  systemctl --user disable --now localplaytts.service")
        return 0, lines
    cmd = schtasks_delete()
    shown = " ".join(_quote(c) for c in cmd)
    if not yes:
        lines.append("[dry-run] команда не выполняется (передайте --yes для удаления):")
        lines.append("  " + shown)
        return 0, lines
    lines.append("$ " + shown)
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.stdout:
        lines.append(proc.stdout.strip())
    if proc.returncode != 0:
        if proc.stderr:
            lines.append(proc.stderr.strip())
        return proc.returncode, lines
    lines.append("задача %s удалена." % TASK_NAME)
    return 0, lines


def _quote(value: str) -> str:
    if not value or any(ch.isspace() for ch in value) or any(ch in value for ch in "&|<>"):
        return '"%s"' % value.replace('"', '\\"')
    return value
