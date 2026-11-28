"""CLI for scripts/manage.py — start/stop/status/logs/deploy/doctor/..."""
from __future__ import annotations

import argparse
import os
import sys
from typing import List, Optional, Sequence

from localplaytts.i18n import parse_locale, set_current_locale, t

from localplaytts.ops.autostart import autostart_install, autostart_uninstall
from localplaytts.ops.constants import SERVICES, TARGETS
from localplaytts.ops.context import ManageContext, find_root
from localplaytts.ops.deploy import deploy, rollback
from localplaytts.ops.doctor import run_doctor
from localplaytts.ops.services import (
    check_health,
    expand_targets,
    format_status_line,
    gpu_unload,
    restart_service,
    service_status,
    start_service,
    stop_service,
    tail_log,
)


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="manage",
        description="LocalPlayTTS — start, status, deploy, and diagnostics.",
    )
    p.add_argument("--locale", choices=["en", "ru"], default=None,
                   help="CLI locale (default: LOCALPLAYTTS_LOCALE or en)")
    sub = p.add_subparsers(dest="command", required=True)

    def add_target(sp: argparse.ArgumentParser, default: str = "all") -> None:
        sp.add_argument(
            "target",
            nargs="?",
            default=default,
            choices=list(TARGETS),
            help="api | web | dev | all (default %(default)s)",
        )

    def add_port_host(sp: argparse.ArgumentParser) -> None:
        sp.add_argument("--port", type=int, default=None, help="port for the chosen service (api/web/dev)")
        sp.add_argument("--host", default=None, help="listen address (default 127.0.0.1)")

    def add_backend(sp: argparse.ArgumentParser) -> None:
        sp.add_argument("--backend", choices=["mock", "qwen", "runpod_fish"], default=None,
                        help="API TTS backend; saved to settings.json (an environment variable wins)")

    start = sub.add_parser("start", help="start api, web (preview), dev, or all")
    add_target(start)
    add_port_host(start)
    add_backend(start)

    stop = sub.add_parser("stop", help="stop only this project's processes")
    add_target(stop)

    restart = sub.add_parser("restart", help="drain paid jobs, stop, then start")
    add_target(restart)
    add_port_host(restart)
    add_backend(restart)
    restart.add_argument("--force", action="store_true", help="restart even if the drain wait times out")
    restart.add_argument("--drain-timeout", type=int, default=60, help="seconds to wait after drain before restarting the API (default 60)")

    backend = sub.add_parser("backend", help="show or save the TTS backend (mock|qwen|runpod_fish)")
    backend.add_argument("value", nargs="?", choices=["mock", "qwen", "runpod_fish"], default=None)

    status = sub.add_parser("status", help="status and actual ports")
    add_target(status)
    add_port_host(status)

    logs = sub.add_parser("logs", help="tail a service log file")
    logs.add_argument("target", nargs="?", default="api", choices=list(SERVICES) + ["all"])
    logs.add_argument("-n", "--lines", type=int, default=80, help="how many lines (default 80)")

    gpu = sub.add_parser("gpu-unload", help="POST /api/v1/system/gpu/unload and print VRAM")
    gpu.add_argument("--port", type=int, default=None)
    gpu.add_argument("--host", default=None)
    gpu.add_argument("--api-url", default=None)

    dep = sub.add_parser("deploy", help="update dependencies and build the web app (never pushes)")
    dep.add_argument("--cpu", action="store_true", help="pip install -r requirements.txt (CI / no GPU)")
    dep.add_argument("--gpu", action="store_true", help="pip install -r requirements-gpu.txt (Windows only)")
    dep.add_argument("--dry-run", action="store_true", help="print the commands only")

    upd = sub.add_parser("update", help="synonym for deploy")
    upd.add_argument("--cpu", action="store_true")
    upd.add_argument("--gpu", action="store_true")
    upd.add_argument("--dry-run", action="store_true")

    rb = sub.add_parser("rollback", help="roll back to the previous recorded deploy (refuses a dirty tree)")
    rb.add_argument("--yes", action="store_true", help="apply (without the flag, print the plan only)")

    sub.add_parser("doctor", help="environment check (the xAI key is never printed)")

    auto = sub.add_parser("autostart", help="install or remove autostart (Windows: schtasks; dry-run by default)")
    auto.add_argument("action", choices=["install", "uninstall"])
    auto.add_argument("--yes", action="store_true", help="apply (without the flag, print the command only)")

    return p


def parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    return build_parser().parse_args(list(argv) if argv is not None else None)


def _print(lines: List[str]) -> None:
    for line in lines:
        print(line)


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = parse_args(argv)
    set_current_locale(parse_locale(getattr(args, "locale", None) or os.environ.get("LOCALPLAYTTS_LOCALE") or "en"))
    ctx = ManageContext(find_root())
    cmd = args.command

    if cmd in {"start", "stop", "restart", "status"}:
        try:
            names = expand_targets(getattr(args, "target", "all"))
        except ValueError as exc:
            print(str(exc), file=sys.stderr)
            return 2
        host = ctx.resolve_host(getattr(args, "host", None))
        cli_port = getattr(args, "port", None)
        if cli_port is not None and getattr(args, "target", "all") == "all":
            print(t("cli.port_needs_one_service"), file=sys.stderr)
            return 2
        codes = []
        collected: List[str] = []
        chosen = getattr(args, "backend", None)
        if chosen and "api" in names:
            from localplaytts.config import save_backend_choice

            info = save_backend_choice(ctx.data_dir, chosen)
            collected.append(t("cli.backend_saved", backend=chosen, path=ctx.data_dir / "settings.json"))
        for name in names:
            port = ctx.resolve_port(name, cli_port if len(names) == 1 else None)
            if cmd == "start":
                codes.append(start_service(ctx, name, host, port, lines=collected))
            elif cmd == "stop":
                codes.append(stop_service(ctx, name, lines=collected, host=host, port=port))
            elif cmd == "restart":
                codes.append(restart_service(ctx, name, host, port, lines=collected,
                                             port_explicit=cli_port is not None,
                                             force=bool(getattr(args, "force", False)),
                                             drain_timeout=float(getattr(args, "drain_timeout", 60))))
            else:
                info = service_status(ctx, name, host, port)
                collected.append(format_status_line(info))
        _print(collected)
        if cmd == "status":
            return 0
        # Prefer the first non-zero, else 0.
        for c in codes:
            if c:
                return c
        return 0

    if cmd == "backend":
        from localplaytts.config import Settings, TTS_BACKEND_ENV, save_backend_choice

        if args.value:
            info = save_backend_choice(ctx.data_dir, args.value)
            print(t("cli.backend_saved_restart", backend=args.value, path=ctx.data_dir / "settings.json"))
        s = Settings(ctx.data_dir)
        print(t("cli.backend_next", backend=s.get("tts_backend"), source=s.get("tts_backend_source")))
        if s.get("tts_backend_source") == "env":
            print(t("cli.backend_env_wins", env=TTS_BACKEND_ENV))
        return 0

    if cmd == "logs":
        target = args.target
        names = list(SERVICES) if target == "all" else [target]
        chunks: List[str] = []
        for name in names:
            path = ctx.log_path(name)
            chunks.append("===== %s (%s) =====" % (name, path))
            chunks.append(tail_log(path, args.lines))
        _print(chunks)
        return 0

    if cmd == "gpu-unload":
        if args.api_url:
            url = args.api_url
        else:
            host = ctx.resolve_host(args.host)
            port = ctx.resolve_port("api", args.port)
            url = ctx.api_url(host, port)
        # Sanity: if API is down, say so clearly.
        if check_health(url) == "down":
            print(t("cli.api_down", url=url))
            return 1
        code, lines = gpu_unload(url)
        _print(lines)
        return code

    if cmd in {"deploy", "update"}:
        code, lines = deploy(ctx, cpu=bool(args.cpu), gpu=bool(args.gpu), dry_run=bool(args.dry_run))
        _print(lines)
        return code

    if cmd == "rollback":
        code, lines = rollback(ctx, yes=bool(args.yes))
        _print(lines)
        return code

    if cmd == "doctor":
        host = ctx.resolve_host()
        ports = ctx.all_ports()
        code, lines = run_doctor(ctx, ports=ports, host=host)
        _print(lines)
        return code

    if cmd == "autostart":
        if args.action == "install":
            code, lines = autostart_install(ctx, yes=bool(args.yes))
        else:
            code, lines = autostart_uninstall(ctx, yes=bool(args.yes))
        _print(lines)
        return code

    print(t("cli.unknown_command"), file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
