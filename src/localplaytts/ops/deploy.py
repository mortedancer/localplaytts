"""deploy / update / rollback. Never git-push. Never wipe uncommitted work."""
from __future__ import annotations

from localplaytts.i18n import t

import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from localplaytts.ops.context import ManageContext

# Untracked artefacts that are not part of this repo and must not block rollback.
IGNORED_DIRTY = (
    "screenmok/",
    "screenmok.zip",
    "screenmok",
)


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def git_remotes(root: Path) -> List[str]:
    try:
        out = subprocess.check_output(
            ["git", "remote"], cwd=str(root), text=True, stderr=subprocess.DEVNULL
        )
    except (OSError, subprocess.CalledProcessError):
        return []
    return [line.strip() for line in out.splitlines() if line.strip()]


def git_head(root: Path) -> str:
    try:
        return subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=str(root), text=True, stderr=subprocess.DEVNULL
        ).strip()
    except (OSError, subprocess.CalledProcessError):
        return ""


def git_branch(root: Path) -> str:
    try:
        return subprocess.check_output(
            ["git", "rev-parse", "--abbrev-ref", "HEAD"],
            cwd=str(root),
            text=True,
            stderr=subprocess.DEVNULL,
        ).strip()
    except (OSError, subprocess.CalledProcessError):
        return ""


def dirty_entries(root: Path) -> List[str]:
    try:
        out = subprocess.check_output(
            ["git", "status", "--porcelain"], cwd=str(root), text=True, stderr=subprocess.PIPE
        )
    except (OSError, subprocess.CalledProcessError):
        return ["<git status failed>"]
    entries = []
    for line in out.splitlines():
        path = line[3:].strip() if len(line) > 3 else line.strip()
        if not path:
            continue
        if path in IGNORED_DIRTY or path.startswith("screenmok/"):
            continue
        entries.append(line)
    return entries


def read_history(ctx: ManageContext) -> List[Dict[str, Any]]:
    path = ctx.deploy_history_path()
    if not path.is_file():
        return []
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            rows.append(json.loads(line))
        except ValueError:
            continue
    return rows


def append_history(ctx: ManageContext, row: Dict[str, Any]) -> None:
    ctx.ensure_var()
    path = ctx.deploy_history_path()
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(row, ensure_ascii=False) + "\n")


def _run(cmd: Sequence[str], cwd: Path, lines: List[str], dry_run: bool, env: Optional[Dict[str, str]] = None) -> int:
    shown = "$ " + " ".join(str(c) for c in cmd)
    if dry_run:
        lines.append("[dry-run] " + shown)
        return 0
    lines.append(shown)
    proc = subprocess.run(list(cmd), cwd=str(cwd), env=env or os.environ.copy())
    if proc.returncode != 0:
        lines.append(t("ops.9a3f6bf8a2") % proc.returncode)
    return int(proc.returncode)


def resolve_requirements(ctx: ManageContext, cpu: bool, gpu: bool) -> Tuple[Path, str]:
    if cpu and not gpu:
        return ctx.root / "requirements.txt", "cpu"
    if gpu:
        return ctx.root / "requirements-gpu.txt", "gpu"
    # Default: GPU wheels only on Windows; Linux/box uses the CPU file.
    if sys.platform.startswith("win"):
        return ctx.root / "requirements-gpu.txt", "gpu"
    return ctx.root / "requirements.txt", "cpu"


def deploy(
    ctx: ManageContext,
    *,
    cpu: bool = False,
    gpu: bool = False,
    dry_run: bool = False,
) -> Tuple[int, List[str]]:
    lines: List[str] = []
    req_path, mode = resolve_requirements(ctx, cpu=cpu, gpu=gpu)
    if mode == "gpu" and not sys.platform.startswith("win") and not dry_run:
        lines.append(
            t("ops.578751c6e0") +
            t("ops.5dc285f035")
        )
        return 2, lines

    remotes = git_remotes(ctx.root)
    if remotes:
        # pull only; never push
        code = _run(["git", "pull", "--ff-only"], ctx.root, lines, dry_run)
        if code != 0:
            lines.append(t("ops.2a821fbb42"))
            return code, lines
        lines.append(t("ops.7354d00208"))
    else:
        lines.append(t("ops.1d627ca5a2"))

    py = ctx.python()
    if not ctx.venv_ok() and not dry_run:
        lines.append(t("ops.f55f70b302") % (ctx.root / ".venv"))
        return 1, lines
    pip_cmd = [str(py), "-m", "pip", "install", "-r", str(req_path)]
    code = _run(pip_cmd, ctx.root, lines, dry_run)
    if code != 0:
        return code, lines

    npm = "npm.cmd" if os.name == "nt" else "npm"
    web = ctx.root / "web"
    if web.is_dir():
        lock = Path("/tmp/drama-build.lock")
        ci = [npm, "ci"] if (web / "package-lock.json").is_file() else [npm, "install"]
        build = [npm, "run", "build"]
        if os.name != "nt" and Path("/tmp").is_dir() and not dry_run:
            ci = ["flock", str(lock)] + ci
            build = ["flock", str(lock)] + build
        env = os.environ.copy()
        env["VITE_API_URL"] = ctx.api_url()
        code = _run(ci, web, lines, dry_run, env=env)
        if code != 0:
            return code, lines
        code = _run(build, web, lines, dry_run, env=env)
        if code != 0:
            return code, lines
    else:
        lines.append(t("ops.cced56b39b"))

    # Schema migrations run when the API starts (migrate_project_db). Record a note.
    lines.append(t("ops.ac60de1e05"))

    if not dry_run:
        append_history(
            ctx,
            {
                "ts": _now_iso(),
                "action": "deploy",
                "commit": git_head(ctx.root),
                "branch": git_branch(ctx.root),
                "mode": mode,
                "requirements": str(req_path.name),
                "python": str(py),
            },
        )
        lines.append(t("ops.ba3afd67b9") % (ctx.deploy_history_path(), git_head(ctx.root)[:12], mode))
    else:
        lines.append(t("ops.ccad1d774e"))
    return 0, lines


def rollback(ctx: ManageContext, *, yes: bool = False) -> Tuple[int, List[str]]:
    lines: List[str] = []
    dirty = dirty_entries(ctx.root)
    if dirty:
        lines.append(t("ops.86039d36e5"))
        lines.append(t("ops.978836deb7"))
        lines.extend("  " + row for row in dirty[:40])
        return 2, lines

    history = [row for row in read_history(ctx) if row.get("commit")]
    if len(history) < 2:
        lines.append(t("ops.3077098aad"))
        return 2, lines
    current = history[-1]
    previous = history[-2]
    target = str(previous.get("commit") or "")
    if not target:
        lines.append(t("ops.2d71f61493"))
        return 2, lines
    here = git_head(ctx.root)
    branch = git_branch(ctx.root)
    lines.append(t("ops.cc000ab051") % (here, branch))
    lines.append(t("ops.e4b32c1ae5") % (target, previous.get("ts")))
    if not yes:
        lines.append(t("ops.8b0f802cbd"))
        lines.append(t("ops.4b1282d0ec") % (branch or "main"))
        return 0, lines

    proc = subprocess.run(["git", "checkout", "--detach", target], cwd=str(ctx.root), capture_output=True, text=True)
    if proc.returncode != 0:
        lines.append(t("ops.cabb92e312"))
        lines.append((proc.stderr or proc.stdout or "").strip())
        return proc.returncode, lines
    lines.append(t("ops.b00f1d1cd5") % target)
    code, more = deploy(ctx, cpu=True, gpu=False, dry_run=False)
    lines.extend(more)
    if code != 0:
        return code, lines
    # annotate last history row
    # deploy() already appended; add a rollback marker
    append_history(
        ctx,
        {
            "ts": _now_iso(),
            "action": "rollback",
            "commit": git_head(ctx.root),
            "from": here,
            "previous_branch": branch,
            "mode": "cpu",
        },
    )
    lines.append(t("ops.c1f4bb5552") % (branch or "main"))
    return 0, lines
