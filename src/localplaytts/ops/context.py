"""Project root, var/ layout, and port/host resolution."""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Dict, Optional

from localplaytts.ops.constants import (
    DEFAULT_HOST,
    DEFAULT_PORTS,
    FORBIDDEN_PORTS,
    HOST_ENV,
    PORT_ENV,
    SERVICES,
    VAR_DIR_ENV,
)


def find_root(start: Optional[Path] = None) -> Path:
    """Walk up until src/localplaytts and pyproject or README are visible."""
    here = Path(start or Path(__file__).resolve()).resolve()
    if here.is_file():
        here = here.parent
    for candidate in (here, *here.parents):
        if (candidate / "src" / "localplaytts").is_dir() and (
            (candidate / "pyproject.toml").is_file() or (candidate / "README.md").is_file()
        ):
            return candidate
    # scripts/manage.py lives one level below the repo root.
    for candidate in (here, *here.parents):
        if (candidate / "scripts").is_dir() and (candidate / "src" / "localplaytts").is_dir():
            return candidate
    return here


class ManageContext:
    def __init__(self, root: Optional[Path] = None, var_dir: Optional[Path] = None):
        self.root = Path(root or find_root()).resolve()
        if var_dir is not None:
            self.var_dir = Path(var_dir)
        elif os.environ.get(VAR_DIR_ENV):
            self.var_dir = Path(os.environ[VAR_DIR_ENV]).expanduser()
        else:
            self.var_dir = self.root / "var"
        self.data_dir = Path(os.environ.get("LOCALPLAYTTS_DATA_DIR") or (self.root / "data"))

    def ensure_var(self) -> Path:
        self.var_dir.mkdir(parents=True, exist_ok=True)
        return self.var_dir

    def pid_path(self, name: str) -> Path:
        return self.var_dir / ("%s.pid" % name)

    def log_path(self, name: str) -> Path:
        return self.var_dir / ("%s.log" % name)

    def meta_path(self, name: str) -> Path:
        return self.var_dir / ("%s.meta.json" % name)

    def ports_path(self) -> Path:
        return self.var_dir / "ports.json"

    def config_ports_path(self) -> Path:
        return self.root / "config" / "ports.json"

    def deploy_history_path(self) -> Path:
        return self.var_dir / "deploy_history.jsonl"

    def python(self) -> Path:
        win = self.root / ".venv" / "Scripts" / "python.exe"
        nix = self.root / ".venv" / "bin" / "python"
        if win.is_file():
            return win
        if nix.is_file():
            return nix
        return Path(os.environ.get("PYTHON", "") or __import__("sys").executable)

    def venv_ok(self) -> bool:
        exe = self.python()
        return ".venv" in str(exe).replace("\\", "/") and exe.is_file()

    def load_saved_ports(self) -> Dict[str, Any]:
        data: Dict[str, Any] = {}
        cfg = self.config_ports_path()
        if cfg.is_file():
            try:
                data.update(json.loads(cfg.read_text(encoding="utf-8")) or {})
            except (OSError, ValueError):
                pass
        saved = self.ports_path()
        if saved.is_file():
            try:
                data.update(json.loads(saved.read_text(encoding="utf-8")) or {})
            except (OSError, ValueError):
                pass
        return data

    def save_port(self, name: str, port: int, host: Optional[str] = None) -> None:
        self.ensure_var()
        data = {}
        path = self.ports_path()
        if path.is_file():
            try:
                data = json.loads(path.read_text(encoding="utf-8")) or {}
            except (OSError, ValueError):
                data = {}
        data[name] = int(port)
        if host:
            data["host"] = host
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    def resolve_host(self, cli_host: Optional[str] = None) -> str:
        if cli_host:
            return cli_host
        saved = self.load_saved_ports()
        env = os.environ.get(HOST_ENV)
        if env:
            return env
        if saved.get("host"):
            return str(saved["host"])
        return DEFAULT_HOST

    def resolve_port(self, name: str, cli_port: Optional[int] = None) -> int:
        if cli_port is not None:
            return int(cli_port)
        for env_name in PORT_ENV.get(name, ()):
            raw = os.environ.get(env_name)
            if raw:
                return int(raw)
        saved = self.load_saved_ports()
        if name in saved and saved[name]:
            # pc-run-fixes-2 #3: an old saved port that is now forbidden (web=4173)
            # is ignored instead of making every start/restart refuse.
            if int(saved[name]) not in FORBIDDEN_PORTS:
                return int(saved[name])
        return int(DEFAULT_PORTS[name])

    def all_ports(self, cli_port: Optional[int] = None, only: Optional[str] = None) -> Dict[str, int]:
        ports = {name: self.resolve_port(name) for name in SERVICES}
        if only and only in ports and cli_port is not None:
            ports[only] = int(cli_port)
        return ports

    def api_url(self, host: Optional[str] = None, port: Optional[int] = None) -> str:
        env = os.environ.get("LOCALPLAYTTS_API_URL") or os.environ.get("VITE_API_URL")
        if env and port is None:
            return env.rstrip("/")
        h = host or self.resolve_host()
        p = self.resolve_port("api") if port is None else int(port)
        return "http://%s:%s" % (h, p)
