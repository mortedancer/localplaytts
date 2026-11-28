"""Start / stop / status / logs / gpu-unload for api, web (preview) and dev."""
from __future__ import annotations

from localplaytts.i18n import t

import json
import os
import signal
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from localplaytts.ops.constants import FALLBACK_PORTS, FORBIDDEN_PORT_HINT, FORBIDDEN_PORTS, SERVICES
from localplaytts.ops.context import ManageContext
from localplaytts.ops.ports import (
    belongs_to_project,
    describe_foreign,
    port_is_free,
    port_listener_pid,
    process_cmdline,
    process_exists,
    process_tree,
    refuse_forbidden,
)

CREATE_NEW_PROCESS_GROUP = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200)


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def read_pid(path: Path) -> Optional[int]:
    if not path.is_file():
        return None
    try:
        text = path.read_text(encoding="utf-8").strip()
        return int(text.split()[0])
    except (OSError, ValueError):
        return None


def write_pid(path: Path, pid: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("%s\n" % pid, encoding="utf-8")


def read_meta(ctx: ManageContext, name: str) -> Dict[str, Any]:
    path = ctx.meta_path(name)
    if not path.is_file():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8")) or {}
    except (OSError, ValueError):
        return {}


def write_meta(ctx: ManageContext, name: str, meta: Dict[str, Any]) -> None:
    ctx.ensure_var()
    ctx.meta_path(name).write_text(
        json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


def managed_pid(ctx: ManageContext, name: str) -> Optional[int]:
    """PID from the pid file if the process is still ours; else clean up and return None."""
    pid = read_pid(ctx.pid_path(name))
    if pid is None:
        return None
    meta = read_meta(ctx, name)
    hint = str(meta.get("hint") or name)
    if process_exists(pid) and owned_tree(ctx, pid, hint):
        return pid
    # Stale pid file (dead or reused by a foreign process) — do not kill, just drop.
    _forget(ctx, name)
    return None


def owned_tree(ctx: ManageContext, pid: int, hint: str = "") -> List[int]:
    """D2: ``pid`` and its descendants if it, or a process under it, is our api / vite.

    On Windows ``npm.cmd run preview`` runs as ``cmd.exe /c npm.cmd …`` → node → vite; the wrapper's
    command line has no project path, so the wrapper alone is not proof — its node/vite child is.
    Returns [] for a foreign process tree (never killed).
    """
    if not process_exists(pid):
        return []
    tree = process_tree(pid)
    if any(belongs_to_project(p, ctx.root, expected_hint=hint) for p in tree):
        return tree
    return []


def _forget(ctx: ManageContext, name: str) -> None:
    for path in (ctx.pid_path(name), ctx.meta_path(name)):
        try:
            if path.is_file():
                path.unlink()
        except OSError:
            pass


def service_status(ctx: ManageContext, name: str, host: str, port: int) -> Dict[str, Any]:
    pid = managed_pid(ctx, name)
    listener = port_listener_pid(port, host=host)
    state = "stopped"
    health = None
    note = ""
    if pid is not None:
        state = "running"
        if name == "api":
            health = check_health(ctx.api_url(host, port))
        else:
            health = check_http("http://%s:%s/" % (host, port))
    elif listener is not None:
        if belongs_to_project(listener, ctx.root, expected_hint=name):
            state = "running"
            pid = listener
            note = t("ops.b563190b56")
        else:
            state = "foreign"
            note = t("ops.da8450e384") % describe_foreign(listener)
    return {
        "name": name,
        "host": host,
        "port": port,
        "pid": pid,
        "state": state,
        "health": health,
        "note": note,
        "log": str(ctx.log_path(name)),
    }


def format_status_line(info: Dict[str, Any]) -> str:
    state_ru = {
        "running": t("ops.db1a92afe4"),
        "stopped": t("ops.037aac4ca4"),
        "foreign": t("ops.35f08edb3b"),
    }.get(info["state"], info["state"])
    bits = [
        "%-4s" % info["name"],
        "%s:%s" % (info["host"], info["port"]),
        state_ru,
    ]
    if info.get("pid"):
        bits.append("pid=%s" % info["pid"])
    if info.get("health"):
        bits.append("health=%s" % info["health"])
    if info.get("note"):
        bits.append("(%s)" % info["note"])
    return "  ".join(bits)


def check_http(url: str, timeout: float = 2.0) -> str:
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            if 200 <= getattr(resp, "status", 200) < 500:
                return "ok"
            return "http_%s" % resp.status
    except urllib.error.HTTPError as exc:
        if exc.code < 500:
            return "ok"
        return "http_%s" % exc.code
    except Exception:
        return "down"


def check_health(api_url: str, timeout: float = 2.0) -> str:
    url = api_url.rstrip("/") + "/api/v1/health"
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            raw = resp.read()
            try:
                data = json.loads(raw.decode("utf-8"))
            except ValueError:
                return "ok" if 200 <= resp.status < 300 else "http_%s" % resp.status
            if data.get("ok") is True or data.get("status") in {"ok", "healthy"}:
                return "ok"
            return "ok" if 200 <= resp.status < 300 else "bad"
    except Exception:
        return "down"


def wait_http(url: str, timeout: float = 25.0, checker=None) -> bool:
    checker = checker or (lambda u: check_http(u) == "ok")
    deadline = time.time() + timeout
    while time.time() < deadline:
        if checker(url):
            return True
        time.sleep(0.2)
    return False


def _popen(cmd: Sequence[str], cwd: Path, log_path: Path, env: Dict[str, str]) -> int:
    log_path.parent.mkdir(parents=True, exist_ok=True)
    log_f = open(log_path, "ab")
    log_f.write(("\n--- start %s ---\n" % _now_iso()).encode("utf-8"))
    log_f.flush()
    kwargs: Dict[str, Any] = {
        "cwd": str(cwd),
        "env": env,
        "stdout": log_f,
        "stderr": subprocess.STDOUT,
        "stdin": subprocess.DEVNULL,
    }
    if os.name == "nt":
        kwargs["creationflags"] = CREATE_NEW_PROCESS_GROUP
        kwargs["close_fds"] = False
    else:
        kwargs["start_new_session"] = True
    proc = subprocess.Popen(list(cmd), **kwargs)
    return int(proc.pid)


def _base_env(ctx: ManageContext) -> Dict[str, str]:
    env = os.environ.copy()
    src = str(ctx.root / "src")
    py_path = env.get("PYTHONPATH", "")
    if src not in py_path.split(os.pathsep):
        env["PYTHONPATH"] = src + (os.pathsep + py_path if py_path else "")
    env.setdefault("PYTHONUNBUFFERED", "1")
    return env


def _api_cmd(ctx: ManageContext, host: str, port: int) -> List[str]:
    cmd = [str(ctx.python()), "-m", "localplaytts", "--host", host, "--port", str(port)]
    if ctx.data_dir:
        cmd.extend(["--data-dir", str(ctx.data_dir)])
    return cmd


def _web_cmd(ctx: ManageContext, port: int, dev: bool) -> List[str]:
    npm = "npm.cmd" if os.name == "nt" else "npm"
    script = "dev" if dev else "preview"
    return [npm, "run", script, "--", "--port", str(port), "--host", "127.0.0.1", "--strictPort"]


def maybe_build_web(ctx: ManageContext, api_url: str, lines: List[str]) -> int:
    """Build the UI if missing or if the baked API URL/commit changed."""
    dist = ctx.root / "web" / "dist" / "index.html"
    stamp_path = ctx.var_dir / "web-build-stamp.json"
    commit = _git_head(ctx)
    stamp = {"api_url": api_url, "commit": commit}
    if dist.is_file() and stamp_path.is_file():
        try:
            prev = json.loads(stamp_path.read_text(encoding="utf-8"))
            if prev == stamp:
                lines.append(t("ops.5f416998fe") % (commit[:12] if commit else "—", api_url))
                return 0
        except (OSError, ValueError):
            pass
    lines.append(t("ops.d25f99ee3b") % api_url)
    env = _base_env(ctx)
    env["VITE_API_URL"] = api_url
    npm = "npm.cmd" if os.name == "nt" else "npm"
    code = _run_locked(
        [npm, "run", "build"],
        cwd=ctx.root / "web",
        env=env,
        lines=lines,
    )
    if code == 0:
        ctx.ensure_var()
        stamp_path.write_text(json.dumps(stamp, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return code


def _git_head(ctx: ManageContext) -> str:
    try:
        return subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=str(ctx.root), text=True, stderr=subprocess.DEVNULL
        ).strip()
    except (OSError, subprocess.CalledProcessError):
        return ""


def _run_locked(cmd: Sequence[str], cwd: Path, env: Dict[str, str], lines: List[str]) -> int:
    use = list(cmd)
    lock = Path("/tmp/drama-build.lock")
    if os.name != "nt" and Path("/tmp").is_dir():
        use = ["flock", str(lock)] + use
    lines.append("$ " + " ".join(use))
    proc = subprocess.run(use, cwd=str(cwd), env=env)
    return int(proc.returncode)


def start_service(
    ctx: ManageContext,
    name: str,
    host: str,
    port: int,
    lines: Optional[List[str]] = None,
) -> int:
    out = lines if lines is not None else []
    msg = refuse_forbidden(port)
    if msg:
        out.append(msg)
        return 2

    existing = managed_pid(ctx, name)
    if existing is not None:
        meta = read_meta(ctx, name)
        running_port = int(meta.get("port") or port)
        if running_port == port:
            out.append(t("ops.36a3daac2c") % (name, existing, host, running_port))
            return 0
        out.append(
            t("ops.d89334182c")
            % (name, running_port, existing, port)
        )
        return 1

    listener = port_listener_pid(port, host=host)
    if listener is not None or not port_is_free(host, port):
        pid = listener or port_listener_pid(port, host=host)
        if pid and belongs_to_project(pid, ctx.root, expected_hint=name):
            out.append(t("ops.b936c402a6") % (name, host, port, pid))
            return 0
        who = describe_foreign(pid) if pid else t("ops.b66e64220f")
        out.append(
            (t("ops.afee47af21") + t("ops.ca4290f752") + t("ops.ed2a1ac221"))
            % (port, who, name, FORBIDDEN_PORT_HINT)
        )
        return 3

    ctx.ensure_var()
    env = _base_env(ctx)
    env["LOCALPLAYTTS_%s_PORT" % ("API" if name == "api" else "WEB" if name == "web" else "DEV")] = str(port)
    if name == "api":
        env["LOCALPLAYTTS_PORT"] = str(port)
        env["LOCALPLAYTTS_HOST"] = host
        # Weights are local only; keep huggingface_hub offline in a fresh shell too.
        env.setdefault("HF_HUB_OFFLINE", "1")
        out.append(_backend_note(ctx, env))
        cmd = _api_cmd(ctx, host, port)
        cwd = ctx.root
        hint = "localplaytts"
    else:
        api_url = ctx.api_url(host)
        env["VITE_API_URL"] = api_url
        env["LOCALPLAYTTS_API_URL"] = api_url
        # Let vite.config.ts pick up the ports too.
        env["LOCALPLAYTTS_API_PORT"] = str(ctx.resolve_port("api"))
        if name == "web":
            env["LOCALPLAYTTS_WEB_PORT"] = str(port)
            code = maybe_build_web(ctx, api_url, out)
            if code != 0:
                out.append(t("ops.ee474b74a4") % code)
                return code
            cmd = _web_cmd(ctx, port, dev=False)
        else:
            env["LOCALPLAYTTS_DEV_PORT"] = str(port)
            cmd = _web_cmd(ctx, port, dev=True)
        cwd = ctx.root / "web"
        hint = "vite"
        if not (cwd / "node_modules").is_dir():
            out.append(t("ops.dd7427db35"))
            return 1

    out.append(t("ops.e67a750472") % (name, " ".join(cmd)))
    pid = _popen(cmd, cwd=cwd, log_path=ctx.log_path(name), env=env)
    write_pid(ctx.pid_path(name), pid)
    write_meta(
        ctx,
        name,
        {
            "pid": pid,
            "port": port,
            "host": host,
            "cmd": cmd,
            "cwd": str(cwd),
            "hint": hint,
            "started_at": _now_iso(),
        },
    )
    ctx.save_port(name, port, host=host)

    if name == "api":
        url = ctx.api_url(host, port)
        ok = wait_http(url, checker=lambda u: check_health(u) == "ok")
    else:
        url = "http://%s:%s/" % (host, port)
        ok = wait_http(url)
    if not ok:
        # Process may have exited immediately.
        if not process_exists(pid):
            _forget(ctx, name)
            out.append(t("ops.ace1762b3c") % (name, pid))
            out.extend(_tail(ctx.log_path(name), 30))
            return 1
        out.append(t("ops.1856f11175") % (name, pid, ctx.log_path(name)))
        return 1
    if name != "api":
        # D2: npm (Windows: cmd.exe /c npm.cmd) is only a wrapper; store the real node/vite pid
        # that holds the port and keep the wrapper + tree in the meta, so stop can kill it all.
        listener = port_listener_pid(port, host=host)
        if listener and listener != pid and belongs_to_project(listener, ctx.root, expected_hint=hint):
            write_pid(ctx.pid_path(name), listener)
            meta = read_meta(ctx, name)
            meta.update({"pid": listener, "wrapper_pid": pid, "tree": process_tree(pid)})
            write_meta(ctx, name, meta)
            out.append(t("ops.07ed68710b") % (name, listener, pid, url))
            return 0
    out.append(t("ops.e69570035f") % (name, pid, url))
    return 0


def candidate_ports(ctx: ManageContext, name: str, port: Optional[int] = None) -> List[int]:
    """Where to look for our own process when the pid file is missing."""
    ports: List[int] = []
    meta_port = read_meta(ctx, name).get("port")
    for p in [port, ctx.resolve_port(name), meta_port, *FALLBACK_PORTS.get(name, ())]:
        if p and int(p) not in ports and int(p) not in FORBIDDEN_PORTS:
            ports.append(int(p))
    return ports


def find_own_listener(
    ctx: ManageContext, name: str, host: str = "", port: Optional[int] = None
) -> Tuple[Optional[int], Optional[int], List[str]]:
    """(pid, port, notes): our api/vite process listening on a candidate port, if any.

    Foreign listeners are reported in notes and never returned.
    """
    notes: List[str] = []
    for p in candidate_ports(ctx, name, port):
        pid = port_listener_pid(p, host=host)
        if pid is None:
            continue
        hint = "localplaytts" if name == "api" else "vite"
        if belongs_to_project(pid, ctx.root, expected_hint=hint):
            return pid, p, notes
        notes.append(t("ops.3b5df2445a") % (p, describe_foreign(pid)))
    return None, None, notes


def _backend_note(ctx: ManageContext, env: Dict[str, str]) -> str:
    """Which TTS backend the API will use and why (env > settings.json > mock)."""
    from localplaytts.config import TTS_BACKEND_ENV

    if env.get(TTS_BACKEND_ENV):
        return t("ops.cc0c0bdd33") % (
            env[TTS_BACKEND_ENV], TTS_BACKEND_ENV)
    saved = ""
    path = Path(ctx.data_dir) / "settings.json"
    try:
        saved = str((json.loads(path.read_text(encoding="utf-8")) or {}).get("tts_backend") or "")
    except (OSError, ValueError):
        saved = ""
    if saved:
        return t("ops.24cc461547") % (saved, path)
    return t("ops.f6cd90bd04")


def stop_service(
    ctx: ManageContext,
    name: str,
    lines: Optional[List[str]] = None,
    host: str = "",
    port: Optional[int] = None,
    found: Optional[Dict[str, Any]] = None,
) -> int:
    out = lines if lines is not None else []
    pid = read_pid(ctx.pid_path(name))
    stale = pid is not None and not process_exists(pid)
    if stale:
        _forget(ctx, name)
        out.append(t("ops.bd68452dc0") % (name, pid))
    if pid is None or stale:
        # pc-run-fixes #6: no pid file (started by hand / pid file lost) — find our own
        # process by its port; never touch a foreign one.
        own, own_port, notes = find_own_listener(ctx, name, host=host, port=port)
        out.extend(notes)
        if own is None:
            out.append(t("ops.1e3f7d2185")
                       % (name, ", ".join(str(p) for p in candidate_ports(ctx, name, port)) or "—"))
            return 0
        out.append(t("ops.e08093d5ca")
                   % (name, own, own_port))
        if found is not None:
            found["port"] = own_port
        return _stop_pid(ctx, name, own, out, port=own_port, host=host)
    hint = str(read_meta(ctx, name).get("hint") or name)
    if not owned_tree(ctx, pid, hint):
        out.append(
            (t("ops.afb7a16d7b") + t("ops.2c785163ce"))
            % (pid, ctx.pid_path(name), process_cmdline(pid) or "—")
        )
        # Leave the pid file; operator must inspect. Do not kill.
        return 4
    return _stop_pid(ctx, name, pid, out)


def _kill_set(ctx: ManageContext, name: str, pid: int) -> List[int]:
    """D2: what to stop — the recorded npm wrapper (if it still parents our process) and the whole tree."""
    meta = read_meta(ctx, name)
    root = pid
    wrapper = meta.get("wrapper_pid")
    if wrapper and int(wrapper) != pid and process_exists(int(wrapper)):
        wtree = process_tree(int(wrapper))
        if pid in wtree:
            root = int(wrapper)
    return process_tree(root)


def _stop_pid(ctx: ManageContext, name: str, pid: int, out: List[str],
              port: Optional[int] = None, host: str = "") -> int:
    pids = _kill_set(ctx, name, pid) or [pid]
    if os.name == "nt":
        _terminate(pids[0])  # taskkill /T on the root takes the tree
    else:
        for p in pids:
            _terminate(p)
    deadline = time.time() + 8
    while time.time() < deadline and any(process_exists(p) for p in pids):
        time.sleep(0.15)
    for p in pids:
        if process_exists(p):
            _kill_hard(p)
    if any(process_exists(p) for p in pids):
        time.sleep(0.3)
    alive = [p for p in pids if process_exists(p)]
    if alive:
        out.append(t("ops.2796376ef7") % (name, ", ".join(str(p) for p in alive)))
        return 1
    _forget(ctx, name)
    if port:
        # npm/vite may hand the socket to a child; wait until the port is really free.
        deadline = time.time() + 5
        while time.time() < deadline and port_listener_pid(port, host=host) is not None:
            time.sleep(0.15)
    extra = [p for p in pids if p != pid]
    out.append(t("ops.4dfebe118f") % (name, pid, (t("ops.8267b5b671") % ", ".join(str(p) for p in extra)) if extra else ""))
    return 0


def _terminate(pid: int) -> None:
    if os.name == "nt":
        subprocess.run(
            ["taskkill", "/PID", str(pid), "/T"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        return
    try:
        os.killpg(pid, signal.SIGTERM)
    except OSError:
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            pass


def _kill_hard(pid: int) -> None:
    if os.name == "nt":
        subprocess.run(
            ["taskkill", "/PID", str(pid), "/T", "/F"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        return
    try:
        os.killpg(pid, signal.SIGKILL)
    except OSError:
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError:
            pass


def _admin_json(api_url: str, path: str, method: str = "GET", timeout: float = 5.0) -> Tuple[int, Dict[str, Any], str]:
    url = api_url.rstrip("/") + path
    req = urllib.request.Request(url, method=method, data=b"" if method != "GET" else None)
    req.add_header("Accept", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", "replace")
            code = getattr(resp, "status", 200)
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", "replace")
        code = exc.code
    except Exception as exc:
        return 0, {}, str(exc)
    try:
        data = json.loads(raw) if raw else {}
    except ValueError:
        data = {}
    return code, data if isinstance(data, dict) else {}, raw


def drain_and_wait(api_url: str, timeout: float = 60.0, force: bool = False, lines: Optional[List[str]] = None) -> int:
    """POST /admin/drain, then wait until safe_to_restart or timeout.

    If the API is already down, returns 0. On timeout, returns 0 when ``force``
    is set (restart anyway) and 1 otherwise.
    """
    out = lines if lines is not None else []
    if check_health(api_url, timeout=2.0) == "down":
        out.append("drain: API is not running — nothing to drain")
        return 0
    code, data, raw = _admin_json(api_url, "/api/v1/admin/drain", method="POST", timeout=5.0)
    if code != 200:
        out.append("drain: POST /admin/drain failed (HTTP %s) %s" % (code, (raw or "")[:200]))
        return 0 if force else 1
    out.append("drain: started, active=%s safe=%s" % (data.get("active"), data.get("safe_to_restart")))
    deadline = time.time() + max(0.0, float(timeout))
    while True:
        code, data, raw = _admin_json(api_url, "/api/v1/admin/drain", method="GET", timeout=5.0)
        if code == 200 and data.get("safe_to_restart"):
            out.append("drain: safe to restart (active=0)")
            return 0
        if time.time() >= deadline:
            active = data.get("active") if code == 200 else "?"
            if force:
                out.append("drain: timed out with active=%s — --force, restarting anyway" % active)
                return 0
            out.append("drain: timed out with active=%s — pass --force to restart anyway" % active)
            return 1
        time.sleep(0.5)


def restart_service(
    ctx: ManageContext,
    name: str,
    host: str,
    port: int,
    lines: Optional[List[str]] = None,
    port_explicit: bool = False,
    force: bool = False,
    drain_timeout: float = 60.0,
) -> int:
    out = lines if lines is not None else []
    if name == "api":
        api_url = ctx.api_url(host, port)
        dcode = drain_and_wait(api_url, timeout=drain_timeout, force=force, lines=out)
        if dcode != 0:
            return dcode
    found: Dict[str, Any] = {}
    code = stop_service(ctx, name, lines=out, host=host, port=port, found=found)
    if code != 0:
        return code
    if found.get("port") and not port_explicit and int(found["port"]) != int(port):
        # Restart where it was running (e.g. web on 4174 while the default is 4173).
        out.append(t("ops.a4d83158f9") % (name, found["port"]))
        port = int(found["port"])
    return start_service(ctx, name, host, port, lines=out)


def tail_log(path: Path, n: int = 80) -> str:
    return "\n".join(_tail(path, n))


def _tail(path: Path, n: int) -> List[str]:
    if not path.is_file():
        return [t("ops.f584ffab7a") % path]
    try:
        data = path.read_bytes()
    except OSError as exc:
        return [t("ops.6a20ba6f2f") % (path, exc)]
    # Avoid loading huge logs fully: last ~256 KiB
    chunk = data[-256 * 1024 :]
    text = chunk.decode("utf-8", "replace")
    lines = text.splitlines()
    return lines[-n:]


def gpu_unload(api_url: str) -> Tuple[int, List[str]]:
    lines: List[str] = []
    url = api_url.rstrip("/") + "/api/v1/system/gpu/unload"
    req = urllib.request.Request(url, method="POST", data=b"")
    req.add_header("Accept", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            raw = resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", "replace")
        lines.append("HTTP %s: %s" % (exc.code, raw[:400]))
        return 1, lines
    except Exception as exc:
        lines.append(t("ops.028fdc3411") % exc)
        return 1, lines
    try:
        data = json.loads(raw)
    except ValueError:
        lines.append(raw or t("ops.fdc64e6ca7"))
        return 0, lines
    vram = data.get("vram") or {}
    before = _vram_label(data.get("before") or vram.get("before") or data.get("vram_before"))
    after = _vram_label(data.get("after") or vram.get("after") or data.get("vram_after"))
    # The endpoint may return a single snapshot after unload.
    if before == t("ops.fdc64e6ca7") and after == t("ops.fdc64e6ca7"):
        label = _vram_label(vram) if isinstance(vram, dict) else t("ops.fdc64e6ca7")
        if data.get("label"):
            label = str(data.get("label"))
        lines.append("VRAM: %s" % label)
        if data.get("ok"):
            return 0, lines
        return 0, lines
    lines.append(t("ops.19e57050c3") % before)
    lines.append(t("ops.d0f0081980") % after)
    return 0, lines


def _vram_label(value: Any) -> str:
    if value is None:
        return t("ops.fdc64e6ca7")
    if isinstance(value, str):
        return value or t("ops.fdc64e6ca7")
    if isinstance(value, dict):
        if value.get("label"):
            return str(value["label"])
        if value.get("available") is False:
            return t("ops.fdc64e6ca7")
        free = value.get("free_gb") or value.get("free")
        total = value.get("total_gb") or value.get("total")
        if free is not None or total is not None:
            return t("ops.f79e95590e") % (_fmt_num(free), _fmt_num(total))
    return t("ops.fdc64e6ca7")


def _fmt_num(v: Any) -> str:
    if v is None:
        return t("ops.fdc64e6ca7")
    try:
        return "%.2f" % float(v)
    except (TypeError, ValueError):
        return str(v)


def expand_targets(target: str) -> List[str]:
    if target in {"", "all", None}:  # type: ignore[comparison-overlap]
        return list(SERVICES)
    if target not in SERVICES:
        raise ValueError(t("ops.278fbb791a") % target)
    return [target]
