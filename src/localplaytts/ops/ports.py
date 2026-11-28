"""Port availability, occupancy, and PID lookup (Windows + Linux)."""
from __future__ import annotations

import os
import re
import socket
import subprocess
import sys
from pathlib import Path
from typing import List, Optional, Tuple

from localplaytts.ops.constants import FORBIDDEN_PORTS, FORBIDDEN_PORT_HINT


def is_forbidden_port(port: int) -> bool:
    return int(port) in FORBIDDEN_PORTS


def refuse_forbidden(port: int) -> Optional[str]:
    if is_forbidden_port(port):
        return "порт %s зарезервирован и не используется (%s). Укажите свободный 41xx." % (
            port,
            FORBIDDEN_PORT_HINT,
        )
    return None


def port_is_free(host: str, port: int) -> bool:
    """True if nothing is LISTENing on TCP host:port.

    TIME_WAIT leftovers from a just-stopped server are treated as free: we do
    not report them as a foreign process, and uvicorn can bind with SO_REUSEADDR.
    """
    if port_listener_pid(port, host=host) is not None:
        return False
    for family, addr in _bind_targets(host, port):
        sock = socket.socket(family, socket.SOCK_STREAM)
        try:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                sock.bind(addr)
            except OSError:
                # No listener PID, but the address still cannot be bound.
                return False
        finally:
            sock.close()
    return True


def _bind_targets(host: str, port: int):
    host = host or "127.0.0.1"
    if host in {"0.0.0.0", ""}:
        return [(socket.AF_INET, ("127.0.0.1", port))]
    return [(socket.AF_INET, (host, port))]


def port_listener_pid(port: int, host: str = "") -> Optional[int]:
    """PID listening on TCP port, or None if the port looks free."""
    port = int(port)
    if os.name == "nt":
        return _pid_windows(port)
    pid = _pid_proc_net(port, host=host)
    if pid is not None:
        return pid
    pid = _pid_ss_or_lsof(port)
    if pid is not None:
        return pid
    return None


def _pid_windows(port: int) -> Optional[int]:
    try:
        out = subprocess.check_output(
            ["netstat", "-ano", "-p", "TCP"],
            stderr=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
    except (OSError, subprocess.CalledProcessError):
        return None
    # Typical: TCP    127.0.0.1:4173    0.0.0.0:0    LISTENING    1234
    rx = re.compile(r":%s\s+\S+\s+LISTENING\s+(\d+)\s*$" % port, re.I)
    for line in out.splitlines():
        m = rx.search(line)
        if m:
            return int(m.group(1))
    return None


def _hex_port(port: int) -> str:
    return "%04X" % port


def _pid_proc_net(port: int, host: str = "") -> Optional[int]:
    hex_port = _hex_port(port)
    inodes = set()
    for table in (Path("/proc/net/tcp"), Path("/proc/net/tcp6")):
        if not table.is_file():
            continue
        try:
            lines = table.read_text(encoding="utf-8", errors="replace").splitlines()[1:]
        except OSError:
            continue
        for line in lines:
            parts = line.split()
            if len(parts) < 10:
                continue
            local = parts[1]
            state = parts[3]
            inode = parts[9]
            # 0A = LISTEN
            if state != "0A":
                continue
            if local.rsplit(":", 1)[-1].upper() != hex_port:
                continue
            inodes.add(inode)
    if not inodes:
        return None
    proc = Path("/proc")
    try:
        pids = [p for p in proc.iterdir() if p.name.isdigit()]
    except OSError:
        return None
    for pdir in pids:
        fd_dir = pdir / "fd"
        try:
            for fd in fd_dir.iterdir():
                try:
                    target = os.readlink(str(fd))
                except OSError:
                    continue
                for inode in inodes:
                    if target == "socket:[%s]" % inode:
                        return int(pdir.name)
        except OSError:
            continue
    return None


def _pid_ss_or_lsof(port: int) -> Optional[int]:
    commands = [
        ["ss", "-ltnp", "sport = :%s" % port],
        ["lsof", "-nP", "-iTCP:%s" % port, "-sTCP:LISTEN"],
    ]
    for cmd in commands:
        try:
            out = subprocess.check_output(
                cmd, stderr=subprocess.DEVNULL, text=True, encoding="utf-8", errors="replace"
            )
        except (OSError, subprocess.CalledProcessError):
            continue
        m = re.search(r"pid=(\d+)", out)
        if m:
            return int(m.group(1))
        m = re.search(r"\bLISTEN\s+(\d+)\b", out)
        if m:
            return int(m.group(1))
        # lsof: COMMAND PID USER ...
        for line in out.splitlines()[1:]:
            parts = line.split()
            if len(parts) >= 2 and parts[1].isdigit():
                return int(parts[1])
    return None


def process_cmdline(pid: int) -> str:
    if os.name == "nt":
        return _cmdline_windows(pid)
    path = Path("/proc/%s/cmdline" % pid)
    try:
        data = path.read_bytes().replace(b"\x00", b" ")
        return data.decode("utf-8", "replace").strip()
    except OSError:
        return ""


def process_children(pid: int) -> List[int]:
    """Direct children of ``pid`` (POSIX: /proc; Windows: CIM via PowerShell)."""
    if pid <= 0:
        return []
    if os.name == "nt":
        try:
            out = subprocess.check_output(
                ["powershell", "-NoProfile", "-Command",
                 "Get-CimInstance Win32_Process -Filter 'ParentProcessId=%d' | ForEach-Object { $_.ProcessId }" % pid],
                stderr=subprocess.DEVNULL, text=True, timeout=10,
            )
        except (OSError, subprocess.SubprocessError):
            return []
        return [int(x) for x in out.split() if x.strip().isdigit()]
    kids: List[int] = []
    try:
        entries = os.listdir("/proc")
    except OSError:
        return []
    for name in entries:
        if not name.isdigit():
            continue
        try:
            stat = Path("/proc/%s/stat" % name).read_text()
            ppid = int(stat.rsplit(")", 1)[1].split()[1])
        except (OSError, IndexError, ValueError):
            continue
        if ppid == pid:
            kids.append(int(name))
    return kids


def process_tree(pid: int, limit: int = 64) -> List[int]:
    """``pid`` and all its descendants, parents first (the wrapper → npm → node/vite chain)."""
    out: List[int] = []
    todo = [pid]
    while todo and len(out) < limit:
        cur = todo.pop(0)
        if cur in out:
            continue
        out.append(cur)
        todo.extend(process_children(cur))
    return out


def process_cwd(pid: int) -> str:
    if os.name == "nt":
        return ""
    try:
        return os.readlink("/proc/%s/cwd" % pid)
    except OSError:
        return ""


def process_exists(pid: int) -> bool:
    if pid <= 0:
        return False
    if os.name == "nt":
        try:
            out = subprocess.check_output(
                ["tasklist", "/FI", "PID eq %s" % pid],
                stderr=subprocess.DEVNULL,
                text=True,
                encoding="utf-8",
                errors="replace",
            )
        except (OSError, subprocess.CalledProcessError):
            return False
        return str(pid) in out and "No tasks" not in out and "Нет задач" not in out
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    # A zombie (exited, not yet reaped by its parent) is not running.
    try:
        stat = Path("/proc/%d/stat" % pid).read_text()
        if stat.rsplit(")", 1)[1].split()[0] == "Z":
            return False
    except (OSError, IndexError):
        pass
    return True


def _cmdline_windows(pid: int) -> str:
    ps = (
        "Get-CimInstance Win32_Process -Filter \"ProcessId=%s\" "
        "| Select-Object -ExpandProperty CommandLine"
    ) % pid
    try:
        out = subprocess.check_output(
            ["powershell", "-NoProfile", "-Command", ps],
            stderr=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        return out.strip()
    except (OSError, subprocess.CalledProcessError):
        pass
    try:
        out = subprocess.check_output(
            ["wmic", "process", "where", "ProcessId=%s" % pid, "get", "CommandLine", "/value"],
            stderr=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
    except (OSError, subprocess.CalledProcessError):
        return ""
    for line in out.splitlines():
        if line.lower().startswith("commandline="):
            return line.split("=", 1)[1].strip()
    return ""


def describe_foreign(pid: int) -> str:
    cmd = process_cmdline(pid) or "(командная строка недоступна)"
    if len(cmd) > 180:
        cmd = cmd[:177] + "..."
    return "pid=%s (%s)" % (pid, cmd)


def belongs_to_project(pid: int, root: Path, expected_hint: str = "") -> bool:
    """True if the live process is the API or Vite we started for this repo.

    A mere mention of the repo path in the command line is not enough: pytest,
    editors and foreign node processes often run *from* this directory.
    """
    if not process_exists(pid):
        return False
    root_r = root.resolve()
    cmd = process_cmdline(pid)
    cwd = process_cwd(pid)
    cmd_n = cmd.lower().replace("\\", "/")

    def under_root(path: str) -> bool:
        if not path:
            return False
        try:
            resolved = Path(path).resolve()
        except (OSError, ValueError):
            return False
        return resolved == root_r or root_r in resolved.parents

    is_api = (
        "-m localplaytts" in cmd_n
        or "localplaytts.__main__" in cmd_n
        or "localplaytts/__main__" in cmd_n
    )
    web = root_r / "web"
    web_n = str(web).lower().replace("\\", "/")
    is_vite = "vite" in cmd_n and (under_root(cwd) or web_n in cmd_n)
    if not (is_api or is_vite):
        return False
    if under_root(cwd):
        return True
    if str(root_r).lower().replace("\\", "/") in cmd_n:
        return True
    return False
