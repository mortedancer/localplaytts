"""GPU / VRAM status. Must never raise and must never invent a demo GPU."""

from __future__ import annotations

import shutil
import subprocess
from typing import Any, Dict, Optional

from localplaytts.i18n import t

def NO_DATA() -> str:
    return t("gpu.no_data")



def _empty() -> Dict[str, Any]:
    return {
        "available": False,
        "label": NO_DATA(),
        "gpu_name": None,
        "vram_used_mib": None,
        "vram_total_mib": None,
        "vram_used_gb": None,
        "vram_total_gb": None,
        "temperature_c": None,
        "source": None,
    }


def _finalize(data: Dict[str, Any]) -> Dict[str, Any]:
    used = data.get("vram_used_mib")
    total = data.get("vram_total_mib")
    if used is not None:
        data["vram_used_gb"] = round(float(used) / 1024.0, 2)
    if total is not None:
        data["vram_total_gb"] = round(float(total) / 1024.0, 2)
    if data.get("gpu_name"):
        data["available"] = True
        data["label"] = data["gpu_name"]
    else:
        data["available"] = False
        data["label"] = NO_DATA()
        data["gpu_name"] = None
    return data


def _from_nvidia_smi() -> Optional[Dict[str, Any]]:
    exe = shutil.which("nvidia-smi")
    if not exe:
        return None
    try:
        proc = subprocess.run(
            [
                exe,
                "--query-gpu=name,memory.used,memory.total,temperature.gpu",
                "--format=csv,noheader,nounits",
            ],
            capture_output=True,
            text=True,
            timeout=3,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode != 0 or not (proc.stdout or "").strip():
        return None
    line = proc.stdout.strip().splitlines()[0]
    parts = [p.strip() for p in line.split(",")]
    if len(parts) < 3:
        return None
    data = _empty()
    data["gpu_name"] = parts[0] or None
    try:
        data["vram_used_mib"] = int(float(parts[1]))
        data["vram_total_mib"] = int(float(parts[2]))
    except (TypeError, ValueError):
        pass
    if len(parts) >= 4:
        try:
            data["temperature_c"] = int(float(parts[3]))
        except (TypeError, ValueError):
            pass
    data["source"] = "nvidia-smi"
    return data


def _from_torch() -> Optional[Dict[str, Any]]:
    try:
        import torch  # type: ignore
    except Exception:
        return None
    try:
        if not torch.cuda.is_available():
            return None
        idx = 0
        props = torch.cuda.get_device_properties(idx)
        data = _empty()
        data["gpu_name"] = getattr(props, "name", None) or "CUDA"
        try:
            free_b, total_b = torch.cuda.mem_get_info(idx)
            data["vram_total_mib"] = int(total_b // (1024 * 1024))
            data["vram_used_mib"] = int((total_b - free_b) // (1024 * 1024))
        except Exception:
            total_b = int(getattr(props, "total_memory", 0) or 0)
            if total_b:
                data["vram_total_mib"] = int(total_b // (1024 * 1024))
        data["source"] = "torch"
        return data
    except Exception:
        return None


def gpu_status() -> Dict[str, Any]:
    """Return real GPU data, or «no data». Never raises."""
    try:
        data = _from_nvidia_smi()
        if data and data.get("gpu_name"):
            return _finalize(data)
        data = _from_torch()
        if data and data.get("gpu_name"):
            return _finalize(data)
    except Exception:
        pass
    return _empty()



def vram_snapshot() -> Dict[str, Any]:
    """Free/total VRAM if CUDA is available, else «no data»."""
    status = gpu_status()
    snap = {
        "label": status.get("label") or NO_DATA(),
        "available": bool(status.get("available")),
        "gpu_name": status.get("gpu_name"),
        "free_mib": None,
        "used_mib": status.get("vram_used_mib"),
        "total_mib": status.get("vram_total_mib"),
        "free_gb": None,
        "used_gb": status.get("vram_used_gb"),
        "total_gb": status.get("vram_total_gb"),
        "source": status.get("source"),
    }
    used = status.get("vram_used_mib")
    total = status.get("vram_total_mib")
    if used is not None and total is not None:
        free = max(0, int(total) - int(used))
        snap["free_mib"] = free
        snap["free_gb"] = round(free / 1024.0, 2)
    else:
        # Try torch.cuda.mem_get_info directly for a free-bytes figure.
        try:
            import torch  # type: ignore
            if torch.cuda.is_available():
                free_b, total_b = torch.cuda.mem_get_info()
                snap["free_mib"] = int(free_b // (1024 * 1024))
                snap["total_mib"] = int(total_b // (1024 * 1024))
                snap["used_mib"] = snap["total_mib"] - snap["free_mib"]
                snap["free_gb"] = round(snap["free_mib"] / 1024.0, 2)
                snap["total_gb"] = round(snap["total_mib"] / 1024.0, 2)
                snap["used_gb"] = round(snap["used_mib"] / 1024.0, 2)
                snap["available"] = True
                snap["source"] = snap["source"] or "torch"
                if not snap["gpu_name"]:
                    try:
                        snap["gpu_name"] = torch.cuda.get_device_properties(0).name
                        snap["label"] = snap["gpu_name"]
                    except Exception:
                        pass
        except Exception:
            pass
    if not snap["available"]:
        snap["label"] = NO_DATA()
    return snap


def clear_cuda_cache() -> bool:
    """gc + torch.cuda.empty_cache. Returns True if CUDA cache was cleared."""
    import gc
    gc.collect()
    try:
        import torch  # type: ignore
    except Exception:
        return False
    try:
        if torch.cuda.is_available():
            torch.cuda.empty_cache()
            return True
    except Exception:
        return False
    return False
