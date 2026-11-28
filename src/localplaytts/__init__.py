"""LocalPlayTTS backend core."""

from __future__ import annotations

__version__ = "0.1.0"
APP_NAME = "LocalPlayTTS"
APP_TITLE_RU = "\u041F\u044C\u0435\u0441\u0430\u041E\u0437\u0432\u0443\u0447\u043A\u0430"
# Default HTTP port. Avoid 8787, 5090, 3181-3183 as requested.
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 4120

# The GPU PC has CUDA_LAUNCH_BLOCKING=1 in the *machine* environment (a debug
# switch: every kernel launch waits for the GPU). It makes Qwen3-TTS ~1.6x
# slower. Turn it off for this process only, before torch creates its CUDA
# context; the system variable itself is left untouched.
# Set LOCALPLAYTTS_KEEP_CUDA_LAUNCH_BLOCKING=1 to keep the inherited value.
import os as _os

CUDA_LAUNCH_BLOCKING_OVERRIDDEN = False
if _os.environ.get("CUDA_LAUNCH_BLOCKING", "0") not in {"", "0"} and not _os.environ.get(
    "LOCALPLAYTTS_KEEP_CUDA_LAUNCH_BLOCKING"
):
    _os.environ["CUDA_LAUNCH_BLOCKING"] = "0"
    CUDA_LAUNCH_BLOCKING_OVERRIDDEN = True
