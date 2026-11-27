"""CLI for scripts/manage.py — start/stop/status/logs/deploy/doctor/..."""
from __future__ import annotations

import argparse
import sys
from typing import List, Optional, Sequence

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
        description="ПьесаОзвучка / LocalPlayTTS — запуск, статус, деплой и диагностика.",
    )
    sub = p.add_subparsers(dest="command", required=True)

    def add_target(sp: argparse.ArgumentParser, default: str = "all") -> None:
        sp.add_argument(
            "target",
            nargs="?",
            default=default,
            choices=list(TARGETS),
            help="api | web | dev | all (по умолчанию %(default)s)",
        )

    def add_port_host(sp: argparse.ArgumentParser) -> None:
        sp.add_argument("--port", type=int, default=None, help="порт для выбранного сервиса (api/web/dev)")
        sp.add_argument("--host", default=None, help="адрес прослушивания (по умолчанию 127.0.0.1)")

    def add_backend(sp: argparse.ArgumentParser) -> None:
        sp.add_argument("--backend", choices=["mock", "qwen", "runpod_fish"], default=None,
                        help="TTS-бэкенд API; сохраняется в settings.json (переменная окружения важнее)")

    start = sub.add_parser("start", help="запустить api, web (preview), dev или все")
    add_target(start)
    add_port_host(start)
    add_backend(start)

    stop = sub.add_parser("stop", help="остановить только процессы этого проекта")
    add_target(stop)

    restart = sub.add_parser("restart", help="stop, затем start")
    add_target(restart)
    add_port_host(restart)
    add_backend(restart)

    backend = sub.add_parser("backend", help="показать или сохранить TTS-бэкенд (mock|qwen|runpod_fish)")
    backend.add_argument("value", nargs="?", choices=["mock", "qwen", "runpod_fish"], default=None)

    status = sub.add_parser("status", help="статус и фактические порты")
    add_target(status)
    add_port_host(status)

    logs = sub.add_parser("logs", help="хвост лог-файла сервиса")
    logs.add_argument("target", nargs="?", default="api", choices=list(SERVICES) + ["all"])
    logs.add_argument("-n", "--lines", type=int, default=80, help="сколько строк (по умолчанию 80)")

    gpu = sub.add_parser("gpu-unload", help="POST /api/v1/system/gpu/unload и печать VRAM")
    gpu.add_argument("--port", type=int, default=None)
    gpu.add_argument("--host", default=None)
    gpu.add_argument("--api-url", default=None)

    dep = sub.add_parser("deploy", help="обновить зависимости и собрать web (никогда не push)")
    dep.add_argument("--cpu", action="store_true", help="pip install -r requirements.txt (CI / без GPU)")
    dep.add_argument("--gpu", action="store_true", help="pip install -r requirements-gpu.txt (только Windows)")
    dep.add_argument("--dry-run", action="store_true", help="только напечатать команды")

    upd = sub.add_parser("update", help="синоним deploy")
    upd.add_argument("--cpu", action="store_true")
    upd.add_argument("--gpu", action="store_true")
    upd.add_argument("--dry-run", action="store_true")

    rb = sub.add_parser("rollback", help="откат к предыдущему записанному деплою (отказ при грязном дереве)")
    rb.add_argument("--yes", action="store_true", help="выполнить (без флага — только план)")

    sub.add_parser("doctor", help="проверка окружения (ключ xAI не печатается)")

    auto = sub.add_parser("autostart", help="установка/снятие автозапуска (Windows: schtasks, по умолчанию dry-run)")
    auto.add_argument("action", choices=["install", "uninstall"])
    auto.add_argument("--yes", action="store_true", help="выполнить (без флага — только напечатать команду)")

    return p


def parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    return build_parser().parse_args(list(argv) if argv is not None else None)


def _print(lines: List[str]) -> None:
    for line in lines:
        print(line)


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = parse_args(argv)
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
            print("--port можно задать только вместе с одним сервисом (api|web|dev).", file=sys.stderr)
            return 2
        codes = []
        collected: List[str] = []
        chosen = getattr(args, "backend", None)
        if chosen and "api" in names:
            from localplaytts.config import save_backend_choice

            info = save_backend_choice(ctx.data_dir, chosen)
            collected.append("TTS-бэкенд %s сохранён в %s" % (chosen, ctx.data_dir / "settings.json"))
        for name in names:
            port = ctx.resolve_port(name, cli_port if len(names) == 1 else None)
            if cmd == "start":
                codes.append(start_service(ctx, name, host, port, lines=collected))
            elif cmd == "stop":
                codes.append(stop_service(ctx, name, lines=collected, host=host, port=port))
            elif cmd == "restart":
                codes.append(restart_service(ctx, name, host, port, lines=collected,
                                             port_explicit=cli_port is not None))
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
            print("сохранено: %s (%s). Применится после: manage restart api" % (args.value, ctx.data_dir / "settings.json"))
        s = Settings(ctx.data_dir)
        print("TTS-бэкенд при следующем запуске: %s (источник: %s)" % (s.get("tts_backend"), s.get("tts_backend_source")))
        if s.get("tts_backend_source") == "env":
            print("Внимание: задана переменная %s — она важнее сохранённого выбора." % TTS_BACKEND_ENV)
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
            print("API не отвечает на %s/api/v1/health — сначала manage start api" % url)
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

    print("неизвестная команда", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
