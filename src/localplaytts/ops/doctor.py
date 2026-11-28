"""Environment checks. Never prints secret values. Never mutates git config."""
from __future__ import annotations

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
        return FAIL, "Python %s (нужен 3.10 или новее; 3.11 необязателен)" % ver
    if (major, minor) == (3, 10):
        return OK, "Python %s — подходит (3.11 необязателен)" % ver
    return OK, "Python %s — подходит (3.10 достаточно, 3.11 необязателен)" % ver


def _torch_line() -> Tuple[str, str]:
    try:
        import torch  # type: ignore
    except Exception:
        return SKIP, "torch+CUDA: нет данных (пакет не установлен; это нормально для CPU/CI)"
    try:
        ver = getattr(torch, "__version__", "?")
        cuda_built = getattr(getattr(torch, "version", None), "cuda", None)
        available = bool(torch.cuda.is_available())
        if available:
            try:
                name = torch.cuda.get_device_name(0)
            except Exception:
                name = "CUDA"
            return OK, "torch %s, CUDA %s, устройство: %s" % (ver, cuda_built or "да", name)
        if cuda_built:
            return WARN, "torch %s собран с CUDA %s, но cuda.is_available()=False (нет данных о GPU)" % (
                ver,
                cuda_built,
            )
        return SKIP, "torch %s (CPU only) — CUDA: нет данных" % ver
    except Exception:
        return SKIP, "torch+CUDA: нет данных"


def _ffmpeg_line() -> Tuple[str, str]:
    path = shutil.which("ffmpeg")
    if not path:
        return WARN, "ffmpeg не найден (для WAV не обязателен, для mix/loudnorm — нужен)"
    try:
        out = subprocess.check_output(
            [path, "-version"], stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace"
        )
        first = out.splitlines()[0] if out else path
        return OK, first.strip()
    except (OSError, subprocess.CalledProcessError):
        return WARN, "ffmpeg найден (%s), но -version не удался" % path


def _node_line() -> Tuple[str, str]:
    node = shutil.which("node")
    npm = shutil.which("npm") or shutil.which("npm.cmd")
    if not node and not npm:
        return FAIL, "node/npm не найдены (нужны для web/dev)"
    bits = []
    for label, exe in (("node", node), ("npm", npm)):
        if not exe:
            bits.append("%s отсутствует" % label)
            continue
        try:
            ver = subprocess.check_output(
                [exe, "-v"], stderr=subprocess.DEVNULL, text=True, encoding="utf-8", errors="replace"
            ).strip()
            bits.append("%s %s" % (label, ver))
        except (OSError, subprocess.CalledProcessError):
            bits.append("%s найден" % label)
    status = OK if node and npm else WARN
    return status, ", ".join(bits)


def _hf_offline_line() -> Tuple[str, str]:
    raw = os.environ.get("HF_HUB_OFFLINE")
    if raw in {"1", "true", "TRUE", "yes", "YES"}:
        return OK, "HF_HUB_OFFLINE=%s (рекомендуется 1: все модели локальные, сеть не нужна)" % raw
    shown = raw if raw is not None else "(не задан)"
    return WARN, (
        "HF_HUB_OFFLINE=%s. Рекомендуется HF_HUB_OFFLINE=1, потому что все веса уже локальные "
        "и загрузка из сети отключена."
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
        return False, "git не найден"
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
            out = out.replace(secret, "«скрыто»")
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
        label = str(payload.get("label") or ("ключ сохранён (не проверен)" if has else "ключ не задан"))
        return has, label
    except Exception as exc:
        return False, "не удалось проверить ключ (%s)" % exc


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
        out.append((OK if has else WARN, "ключ Runpod",
                    "has_key=%s, %s (значение не печатается)" % ("yes" if has else "no", payload.get("label") or "")))
    except Exception as exc:
        has = False
        out.append((WARN, "ключ Runpod", "не удалось проверить (%s)" % exc))
    ep = str(data.get("runpod_fish_endpoint_id") or "").strip()
    if not ep:
        out.append((WARN, "Runpod endpoint", "не задан (Настройки → Общие → Runpod · Fish Audio Drama 3)"))
    else:
        from localplaytts.tts.runpod_fish import ENDPOINT_ID_RE
        ok = bool(ENDPOINT_ID_RE.match(ep))
        out.append((OK if ok else WARN, "Runpod endpoint", "%s%s" % (mask_id(ep), "" if ok else " — формат неверный")))
    from localplaytts.tts import runpod_guard
    transport = (os.environ.get("LOCALPLAYTTS_RUNPOD_TRANSPORT") or "").strip().lower()
    if runpod_guard.offline():
        mode = "offline (LOCALPLAYTTS_RUNPOD_OFFLINE=1): сетевые запросы к Runpod запрещены"
    elif transport == "mock":
        mode = "mock-транспорт (LOCALPLAYTTS_RUNPOD_TRANSPORT=mock)"
    else:
        mode = "боевой; связь doctor не проверяет (без запросов и без расходов)"
    ready = has and bool(ep)
    out.append((OK, "Runpod режим", "%s; %s" % (mode, "готов к работе" if ready else "не настроен")))
    warm = bool(data.get("qwen_warmup_on_start", False))
    out.append((OK, "прогрев Qwen при старте",
                "вкл. — API сразу займёт видеопамять" if warm else "выкл. (модель загрузится при первой реплике Qwen)"))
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
                warnings.append("ключ %s из PATHS.txt проигнорирован (секреты сюда не пишут)" % key)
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
    worker_lines = [l.split("stderr: ", 1)[1] if "stderr: " in l else l for l in lines if "ASR-воркер" in l]
    return st, worker_lines


def garble_asr_line(ctx: ManageContext) -> Tuple[str, str]:
    """pc-run-fixes-3 #3: does the garble detector's ASR tier really run in the API's env?"""
    try:
        from localplaytts.config import Settings
        from localplaytts.tts import garble

        data = Settings(ctx.data_dir, migrate_on_disk=False).as_dict()
    except Exception as exc:  # noqa: BLE001
        return WARN, "не удалось прочитать настройки: %s" % exc
    if not data.get("tts_garble_check_enabled"):
        return OK, "выключен (tts_garble_check_enabled=false)"
    model = str(data.get("tts_garble_asr_model") or "").strip()
    py = str(data.get("tts_garble_asr_python") or "").strip()
    if not model:
        return WARN, "включён без ASR (tts_garble_asr_model пуст): только эвристики"
    if py:
        # pc-run-fixes-4: a real worker start + mini-transcription, not just an import.
        # pc-run-fixes-5 #5: the worker's stderr (e.g. a harmless pynvml FutureWarning) is
        # captured, not printed; it is shown only when the probe fails.
        st, stderr_lines = _quiet_asr_probe(garble, data)
        if st.get("mode") == "external":
            return OK, "внешний python %s, модель %s: пробное распознавание прошло" % (py, model)
        detail = "внешний python %s не годится (%s): %s" % (
            py, st.get("mode"), st.get("warning") or st.get("error") or "?")
        if stderr_lines:
            detail += " | stderr воркера: " + " / ".join(stderr_lines[-5:])
        return WARN, detail
    # The API runs in the project venv: check faster_whisper THERE, not in doctor's python.
    venv_py = ctx.python() if ctx.venv_ok() else Path(sys.executable)
    try:
        rc = subprocess.run([str(venv_py), "-c", "import faster_whisper"], capture_output=True, timeout=60).returncode
    except Exception:  # noqa: BLE001
        rc = 1
    if rc == 0:
        return OK, "faster_whisper в окружении приложения, модель %s" % model
    return WARN, ("в окружении приложения (%s) нет faster_whisper — ASR-уровень выключен, только эвристики. "
                  "Задайте tts_garble_asr_python (например C:\\pys\\Python310\\python.exe)" % venv_py)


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
        add(WARN, "venv", "проектный .venv не найден; ожидается %s" % (ctx.root / ".venv"))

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
        title = "порт %s (%s)" % (port, name)
        pid_ours = managed_pid(ctx, name)
        listener = port_listener_pid(port, host=host)
        if pid_ours is not None:
            add(OK, title, "занят нашим процессом pid=%s  %s:%s" % (pid_ours, host, port))
        elif listener is not None and belongs_to_project(listener, ctx.root, expected_hint=name):
            add(OK, title, "занят нашим процессом pid=%s (без pid-файла)" % listener)
        elif listener is not None:
            who = describe_foreign(listener)
            add(WARN, title, "занят чужим процессом %s — укажите --port" % who)
        elif not port_is_free(host, port):
            add(WARN, title, "адрес %s:%s сейчас не биндится, pid слушателя не найден (возможен TIME_WAIT); попробуйте start" % (host, port))
        else:
            add(OK, title, "свободен  %s:%s" % (host, port))

    source, mapping, warnings = model_path_sources(ctx)
    add(OK, "пути моделей", "источник: %s" % source)
    for warn in warnings:
        add(WARN, "PATHS.txt", warn)
    for key in iter_known_model_keys():
        value = mapping.get(key)
        if not value:
            add(WARN, key, "не задан")
            continue
        exists = Path(value).exists()
        # Show the path (these are model dirs, not secrets).
        mark = "найден" if exists else "не найден (на этой машине это ожидаемо, если веса на ПК)"
        add(OK if exists else WARN, key, "%s  (%s)" % (value, mark))

    has, label = xai_has_key(ctx)
    add(OK, "ключ xAI", "has_key=%s, %s (значение не печатается)" % ("yes" if has else "no", label))

    for st, title, detail in runpod_lines(ctx):
        add(st, title, detail)

    st, detail = _hf_offline_line()
    add(st, "HF_HUB_OFFLINE", detail)

    st, detail = garble_asr_line(ctx)
    add(st, "детектор каши (ASR)", detail)

    dubious, raw = detect_dubious_ownership(ctx.root)
    if dubious:
        add(
            WARN,
            "git safe.directory",
            "git считает каталог «сомнительным» (dubious ownership). "
            "Сама команда исправления не выполняется. Выполните сами:\n      %s"
            % safe_directory_fix(ctx.root),
        )
        # Do not echo raw stderr in case it is huge; the fix command is enough.
    else:
        add(OK, "git safe.directory", "проблема dubious ownership не обнаружена")

    # Safety net: if any known secret slipped into the report, redact.
    lines = [_redact(x, secrets) for x in lines]
    code = 1 if worst == FAIL else 0
    return code, lines
