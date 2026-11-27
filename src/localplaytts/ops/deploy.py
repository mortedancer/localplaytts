"""deploy / update / rollback. Never git-push. Never wipe uncommitted work."""
from __future__ import annotations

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
        lines.append("команда завершилась с кодом %s" % proc.returncode)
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
            "Отказ: requirements-gpu.txt ставится только на Windows GPU-ПК "
            "(или укажите --dry-run / --cpu). На этой машине это предотвратит установку CUDA-колёс."
        )
        return 2, lines

    remotes = git_remotes(ctx.root)
    if remotes:
        # pull only; never push
        code = _run(["git", "pull", "--ff-only"], ctx.root, lines, dry_run)
        if code != 0:
            lines.append("git pull не удался; deploy остановлен. (push никогда не выполняется.)")
            return code, lines
        lines.append("git pull выполнен (push никогда не выполняется).")
    else:
        lines.append("удалённый git-remote не настроен — git pull пропущен (push никогда не выполняется).")

    py = ctx.python()
    if not ctx.venv_ok() and not dry_run:
        lines.append("проектный .venv не найден (%s). Создайте его до deploy." % (ctx.root / ".venv"))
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
        lines.append("каталог web/ не найден — npm пропущен.")

    # Schema migrations run when the API starts (migrate_project_db). Record a note.
    lines.append("миграции БД применяются при старте API (добавочные, без удаления колонок).")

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
        lines.append("записано в %s (commit %s, mode=%s)" % (ctx.deploy_history_path(), git_head(ctx.root)[:12], mode))
    else:
        lines.append("[dry-run] история деплоя не записана.")
    return 0, lines


def rollback(ctx: ManageContext, *, yes: bool = False) -> Tuple[int, List[str]]:
    lines: List[str] = []
    dirty = dirty_entries(ctx.root)
    if dirty:
        lines.append("Отказ: рабочее дерево грязное, откат не выполняется (никакого reset --hard).")
        lines.append("Незакоммиченные изменения:")
        lines.extend("  " + row for row in dirty[:40])
        return 2, lines

    history = [row for row in read_history(ctx) if row.get("commit")]
    if len(history) < 2:
        lines.append("Отказ: в var/deploy_history.jsonl нет предыдущего успешного деплоя.")
        return 2, lines
    current = history[-1]
    previous = history[-2]
    target = str(previous.get("commit") or "")
    if not target:
        lines.append("Отказ: в предыдущей записи нет commit.")
        return 2, lines
    here = git_head(ctx.root)
    branch = git_branch(ctx.root)
    lines.append("текущий HEAD %s (%s)" % (here, branch))
    lines.append("откат к commit %s (деплой %s)" % (target, previous.get("ts")))
    if not yes:
        lines.append("Это переведёт дерево в detached HEAD на указанный commit и пересоберёт web.")
        lines.append("Повторите с --yes для выполнения. Вернуться: git checkout %s" % (branch or "main"))
        return 0, lines

    proc = subprocess.run(["git", "checkout", "--detach", target], cwd=str(ctx.root), capture_output=True, text=True)
    if proc.returncode != 0:
        lines.append("git checkout --detach не удался:")
        lines.append((proc.stderr or proc.stdout or "").strip())
        return proc.returncode, lines
    lines.append("дерево на detached %s" % target)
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
    lines.append("откат завершён. Вернуться на ветку: git checkout %s" % (branch or "main"))
    return 0, lines
