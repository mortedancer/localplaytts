"""Environment checks. Never prints secret values. Never mutates git config."""
from __future__ import annotations

from localplaytts.i18n import t

import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from localplaytts.ops.constants import (
    DEFAULT_PORTS,
    PATHS_FILE_ENV,
    WINDOWS_PATHS_FILE,
)
from localplaytts.ops.context import ManageContext
from localplaytts.ops.pathsfile import (
    is_secret_key,
    iter_known_model_keys,
    parse_paths_file,
)
from localplaytts.ops.ports import port_is_free, port_listener_pid
from localplaytts.ops.services import belongs_to_project, describe_foreign, managed_pid

OK = "ok"
WARN = "warn"
FAIL = "fail"
SKIP = "skip"


def _line(status: str, title: str, detail: str) -> str:
    mark = {"ok": "OK", "warn": "WARN", "fail": "FAIL", "skip": "—"}.get(status, status)
    return "[%s]  %s — %s" % (mark, title, detail)


def _python_status(version_info=None) -> Tuple[str, str]:
    info = version_info or sys.version_info
    if isinstance(info, tuple):
        major, minor = int(info[0]), int(info[1])
        micro = int(info[2]) if len(info) > 2 else 0
    else:
        major, minor, micro = info.major, info.minor, info.micro
    ver = "%s.%s.%s" % (major, minor, micro)
    if (major, minor) < (3, 10):
        return FAIL, t("ops.c56771efa1") % ver
    if (major, minor) == (3, 10):
        return OK, t("ops.30acf4f7bd") % ver
    return OK, t("ops.5de81dc3db") % ver


def _torch_line() -> Tuple[str, str]:
    try:
        import torch  # type: ignore
    except Exception:
        return SKIP, t("ops.9cdad84073")
    try:
        ver = getattr(torch, "__version__", "?")
        cuda_built = getattr(getattr(torch, "version", None), "cuda", None)
        available = bool(torch.cuda.is_available())
        if available:
            try:
                name = torch.cuda.get_device_name(0)
            except Exception:
                name = "CUDA"
            return OK, t("ops.912533609e") % (ver, cuda_built or t("ops.d4f57dba81"), name)
        if cuda_built:
            return WARN, t("ops.5a6d6e9713") % (
                ver,
                cuda_built,
            )
        return SKIP, t("ops.99b204cd1a") % ver
    except Exception:
        return SKIP, t("ops.38de862eb3")


def _ffmpeg_line() -> Tuple[str, str]:
    path = shutil.which("ffmpeg")
    if not path:
        return WARN, t("ops.2428c37800")
    try:
        out = subprocess.check_output(
            [path, "-version"], stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace"
        )
        first = out.splitlines()[0] if out else path
        return OK, first.strip()
    except (OSError, subprocess.CalledProcessError):
        return WARN, t("ops.189c50717c") % path


def _node_line() -> Tuple[str, str]:
    node = shutil.which("node")
    npm = shutil.which("npm") or shutil.which("npm.cmd")
    if not node and not npm:
        return FAIL, t("ops.8c93960095")
    bits = []
    for label, exe in (("node", node), ("npm", npm)):
        if not exe:
            bits.append(t("ops.d36df763d3") % label)
            continue
        try:
            ver = subprocess.check_output(
                [exe, "-v"], stderr=subprocess.DEVNULL, text=True, encoding="utf-8", errors="replace"
            ).strip()
            bits.append("%s %s" % (label, ver))
        except (OSError, subprocess.CalledProcessError):
            bits.append(t("ops.c069346cb3") % label)
    status = OK if node and npm else WARN
    return status, ", ".join(bits)


def _hf_offline_line() -> Tuple[str, str]:
    raw = os.environ.get("HF_HUB_OFFLINE")
    if raw in {"1", "true", "TRUE", "yes", "YES"}:
        return OK, t("ops.3daf25c2e7") % raw
    shown = raw if raw is not None else t("ops.5e21bac4d5")
    return WARN, (
        t("ops.bb1c8430cb") +
        t("ops.c173a058bb")
    ) % shown


def detect_dubious_ownership(root: Path) -> Tuple[bool, str]:
    """Detect git 'dubious ownership' / missing safe.directory. Does not fix it."""
    try:
        proc = subprocess.run(
            ["git", "status", "--porcelain"],
            cwd=str(root),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
    except FileNotFoundError:
        return False, t("ops.04c3094396")
    text = (proc.stderr or "") + "\n" + (proc.stdout or "")
    low = text.lower()
    if "dubious ownership" in low or "safe.directory" in low:
        return True, text.strip()
    return False, ""


def safe_directory_fix(root: Path) -> str:
    return 'git config --global --add safe.directory "%s"' % root


def resolve_paths_file(ctx: ManageContext) -> Optional[Path]:
    env = os.environ.get(PATHS_FILE_ENV)
    candidates = []
    if env:
        candidates.append(Path(env))
    candidates.append(Path(WINDOWS_PATHS_FILE))
    candidates.append(ctx.root / "LOCALPLAYTTS_PATHS.txt")
    candidates.append(Path.home() / "models" / "LOCALPLAYTTS_PATHS.txt")
    for path in candidates:
        try:
            if path.is_file():
                return path
        except OSError:
            continue
    return None


def _redact(text: str, secrets: List[str]) -> str:
    out = text
    for secret in secrets:
        if secret and secret in out:
            out = out.replace(secret, t("ops.d4e17c90b8"))
    return out


def collect_known_secrets(ctx: ManageContext) -> List[str]:
    found: List[str] = []
    try:
        from localplaytts.paths import DataLayout
        from localplaytts.secret_store import SecretStore

        store = SecretStore(DataLayout(ctx.data_dir))
        key = store.get_xai_key()
        if key:
            found.append(key)
            found.append(key.strip())
    except Exception:
        pass
    return [s for s in found if s]


def xai_has_key(ctx: ManageContext) -> Tuple[bool, str]:
    try:
        from localplaytts.paths import DataLayout
        from localplaytts.secret_store import xai_key_status_payload, SecretStore

        payload = xai_key_status_payload(SecretStore(DataLayout(ctx.data_dir)))
        has = bool(payload.get("has_key"))
        label = str(payload.get("label") or (t("ops.b3757d025e") if has else t("ops.36d4843f55")))
        return has, label
    except Exception as exc:
        return False, t("ops.4c584ce91c") % exc


def _doctor_settings(ctx: ManageContext) -> Dict[str, Any]:
    try:
        from localplaytts.config import Settings, _default_settings
        if (ctx.data_dir / "settings.json").is_file():
            return Settings(ctx.data_dir, migrate_on_disk=False).as_dict()  # read-only
        return _default_settings()
    except Exception:
        return {}


def mask_id(value: str) -> str:
    v = (value or "").strip()
    if len(v) <= 6:
        return "*" * len(v)
    return "%s…%s" % (v[:3], v[-2:])


def runpod_lines(ctx: ManageContext) -> List[Tuple[str, str, str]]:
    """pc7 D7: Runpod status for doctor — key presence, endpoint (masked), mode. Never calls Runpod."""
    out: List[Tuple[str, str, str]] = []
    data = _doctor_settings(ctx)
    try:
        from localplaytts.paths import DataLayout
        from localplaytts.secret_store import SecretStore, runpod_key_status_payload
        payload = runpod_key_status_payload(SecretStore(DataLayout(ctx.data_dir)))
        has = bool(payload.get("has_key"))
        out.append((OK if has else WARN, t("ops.ab3cb6da9d"),
                    t("ops.3243a2ceaa") % ("yes" if has else "no", payload.get("label") or "")))
    except Exception as exc:
        has = False
        out.append((WARN, t("ops.ab3cb6da9d"), t("ops.eff9e0ec53") % exc))
    ep = str(data.get("runpod_fish_endpoint_id") or "").strip()
    if not ep:
        out.append((WARN, "Runpod endpoint", t("ops.1dfa2dbce4")))
    else:
        from localplaytts.tts.runpod_fish import ENDPOINT_ID_RE
        ok = bool(ENDPOINT_ID_RE.match(ep))
        out.append((OK if ok else WARN, "Runpod endpoint", "%s%s" % (mask_id(ep), "" if ok else t("ops.6a2da72dd5"))))
    from localplaytts.tts import runpod_guard
    transport = (os.environ.get("LOCALPLAYTTS_RUNPOD_TRANSPORT") or "").strip().lower()
    if runpod_guard.offline():
        mode = t("ops.6c890b1845")
    elif transport == "mock":
        mode = t("ops.811cfbf3fe")
    else:
        mode = t("ops.4b260beb9f")
    ready = has and bool(ep)
    out.append((OK, t("ops.f002457add"), "%s; %s" % (mode, t("ops.8cd71cd0db") if ready else t("ops.22a8a6f3dc"))))
    warm = bool(data.get("qwen_warmup_on_start", False))
    out.append((OK, t("ops.c200a40b02"),
                t("ops.18bfcba2f1") if warm else t("ops.ade53c0a4e")))
    return out


def model_path_sources(ctx: ManageContext) -> Tuple[str, Dict[str, str], List[str]]:
    """Return (source_label, mapping, warnings). Values may come from PATHS.txt, else env/settings."""
    warnings: List[str] = []
    path_file = resolve_paths_file(ctx)
    mapping: Dict[str, str] = {}
    source = "env/settings"
    if path_file is not None:
        mapping, warnings = parse_paths_file(path_file)
        # Drop secret keys from the mapping so they cannot leak later.
        for key in list(mapping):
            if is_secret_key(key):
                warnings.append(t("ops.33f9be2071") % key)
                mapping.pop(key, None)
        source = "PATHS.txt (%s)" % path_file
        return source, mapping, warnings

    # Fallback: env then settings.json defaults / current settings.
    env_keys = list(iter_known_model_keys())
    for key in env_keys:
        if os.environ.get(key):
            mapping[key] = os.environ[key]
    try:
        from localplaytts.config import Settings, _default_settings

        settings_path = ctx.data_dir / "settings.json"
        if settings_path.is_file():
            settings = Settings(ctx.data_dir, migrate_on_disk=False)  # doctor is read-only
            data = settings.as_dict()
        else:
            data = _default_settings()
        aliases = {
            "qwen_customvoice_path": "LOCALPLAYTTS_QWEN_CUSTOMVOICE",
            "qwen_base_path": "LOCALPLAYTTS_QWEN_BASE",
            "qwen_voicedesign_path": "LOCALPLAYTTS_QWEN_VOICEDESIGN",
            "qwen_stress_lora_path": "LOCALPLAYTTS_STRESS_LORA",
            "ruaccent_workdir": "LOCALPLAYTTS_RUACCENT_WORKDIR",
        }
        for src_key, dest in aliases.items():
            if dest not in mapping and data.get(src_key):
                mapping[dest] = str(data[src_key])
        source = "settings/env"
    except Exception:
        source = "env"
    return source, mapping, warnings


def _quiet_asr_probe(garble: Any, data: Dict[str, Any]) -> Tuple[Dict[str, Any], List[str]]:
    """Run the real ASR probe with the worker's log lines captured instead of printed."""
    import logging

    lines: List[str] = []

    class _Keep(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            lines.append(record.getMessage())

    log = logging.getLogger("localplaytts.garble_asr")
    handler = _Keep()
    old_propagate = log.propagate
    log.addHandler(handler)
    log.propagate = False
    try:
        st = garble.asr_status(data, wait=True)
        garble.close_external_workers()  # doctor is done with it; no late stderr lines
    finally:
        log.removeHandler(handler)
        log.propagate = old_propagate
    worker_lines = [l.split("stderr: ", 1)[1] if "stderr: " in l else l
                    for l in lines if "ASR" in l]
    return st, worker_lines


def garble_asr_line(ctx: ManageContext) -> Tuple[str, str]:
    """pc-run-fixes-3 #3: does the garble detector's ASR tier really run in the API's env?"""
    try:
        from localplaytts.config import Settings
        from localplaytts.tts import garble

        data = Settings(ctx.data_dir, migrate_on_disk=False).as_dict()
    except Exception as exc:  # noqa: BLE001
        return WARN, t("ops.9e0a51cf3f") % exc
    if not data.get("tts_garble_check_enabled"):
        return OK, t("ops.4d77d2885a")
    model = str(data.get("tts_garble_asr_model") or "").strip()
    py = str(data.get("tts_garble_asr_python") or "").strip()
    if not model:
        return WARN, t("ops.45f1b386d7")
    if py:
        # pc-run-fixes-4: a real worker start + mini-transcription, not just an import.
        # pc-run-fixes-5 #5: the worker's stderr (e.g. a harmless pynvml FutureWarning) is
        # captured, not printed; it is shown only when the probe fails.
        st, stderr_lines = _quiet_asr_probe(garble, data)
        if st.get("mode") == "external":
            return OK, t("ops.67cf997c7c") % (py, model)
        detail = t("ops.05474d5dba") % (
            py, st.get("mode"), st.get("warning") or st.get("error") or "?")
        if stderr_lines:
            detail += t("ops.49cdf8dd71") + " / ".join(stderr_lines[-5:])
        return WARN, detail
    # The API runs in the project venv: check faster_whisper THERE, not in doctor's python.
    venv_py = ctx.python() if ctx.venv_ok() else Path(sys.executable)
    try:
        rc = subprocess.run([str(venv_py), "-c", "import faster_whisper"], capture_output=True, timeout=60).returncode
    except Exception:  # noqa: BLE001
        rc = 1
    if rc == 0:
        return OK, t("ops.d4b91ebd09") % model
    return WARN, (t("ops.da6538ac2f") + t("ops.791b00f368")) % venv_py


def run_doctor(ctx: ManageContext, ports: Optional[Dict[str, int]] = None, host: Optional[str] = None) -> Tuple[int, List[str]]:
    lines: List[str] = []
    worst = OK
    secrets = collect_known_secrets(ctx)

    def add(status: str, title: str, detail: str) -> None:
        nonlocal worst
        if status == FAIL:
            worst = FAIL
        elif status == WARN and worst != FAIL:
            worst = WARN
        lines.append(_line(status, title, _redact(detail, secrets)))

    # Python (the interpreter running doctor, plus the project venv if different).
    st, detail = _python_status()
    add(st, "Python", "%s  [%s]" % (detail, sys.executable))
    venv_py = ctx.python()
    if ctx.venv_ok():
        try:
            out = subprocess.check_output(
                [str(venv_py), "-c", "import sys; print('%s.%s.%s' % sys.version_info[:3])"],
                text=True,
                stderr=subprocess.DEVNULL,
            ).strip()
        except (OSError, subprocess.CalledProcessError):
            out = "?"
        # 3.10 in the venv is OK.
        add(OK, "venv", "%s (Python %s)" % (venv_py, out))
    else:
        add(WARN, "venv", t("ops.5825b90bc6") % (ctx.root / ".venv"))

    st, detail = _torch_line()
    add(st, "torch / CUDA", detail)

    st, detail = _ffmpeg_line()
    add(st, "ffmpeg", detail)

    st, detail = _node_line()
    add(st, "node / npm", detail)

    host = host or ctx.resolve_host()
    ports = ports or ctx.all_ports()
    for name in ("api", "web", "dev"):
        port = int(ports.get(name, DEFAULT_PORTS[name]))
        title = t("ops.b5218b723a") % (port, name)
        pid_ours = managed_pid(ctx, name)
        listener = port_listener_pid(port, host=host)
        if pid_ours is not None:
            add(OK, title, t("ops.a365799584") % (pid_ours, host, port))
        elif listener is not None and belongs_to_project(listener, ctx.root, expected_hint=name):
            add(OK, title, t("ops.4c12861c2b") % listener)
        elif listener is not None:
            who = describe_foreign(listener)
            add(WARN, title, t("ops.8026730434") % who)
        elif not port_is_free(host, port):
            add(WARN, title, t("ops.f486ecd601") % (host, port))
        else:
            add(OK, title, t("ops.778dab2572") % (host, port))

    source, mapping, warnings = model_path_sources(ctx)
    add(OK, t("ops.dcbb69850f"), t("ops.877edaa1bf") % source)
    for warn in warnings:
        add(WARN, "PATHS.txt", warn)
    for key in iter_known_model_keys():
        value = mapping.get(key)
        if not value:
            add(WARN, key, t("ops.55331e77f7"))
            continue
        exists = Path(value).exists()
        # Show the path (these are model dirs, not secrets).
        mark = t("ops.669801e882") if exists else t("ops.25e8d60511")
        add(OK if exists else WARN, key, "%s  (%s)" % (value, mark))

    has, label = xai_has_key(ctx)
    add(OK, t("ops.ec506241fb"), t("ops.3243a2ceaa") % ("yes" if has else "no", label))

    for st, title, detail in runpod_lines(ctx):
        add(st, title, detail)

    st, detail = _hf_offline_line()
    add(st, "HF_HUB_OFFLINE", detail)

    st, detail = garble_asr_line(ctx)
    add(st, t("ops.079fe9664e"), detail)

    dubious, raw = detect_dubious_ownership(ctx.root)
    if dubious:
        add(
            WARN,
            "git safe.directory",
            (t("ops.733a0f6569") + t("ops.e8ae8d4b19"))
            % safe_directory_fix(ctx.root),
        )
        # Do not echo raw stderr in case it is huge; the fix command is enough.
    else:
        add(OK, "git safe.directory", t("ops.f76e0ac77c"))

    # Safety net: if any known secret slipped into the report, redact.
    lines = [_redact(x, secrets) for x in lines]
    code = 1 if worst == FAIL else 0
    return code, lines
