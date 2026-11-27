"""Optional RUAccent adapter.

The adapter never downloads model weights. If the `ruaccent` package is missing,
or its workdir does not already contain models, it returns a graceful fallback
and the sizes the user would need to fetch later.
"""

from __future__ import annotations

from typing import Any, Dict, Optional

from localplaytts.markup.syntax import plus_to_acute

# Sizes recorded 2026-11-26; do not download in this environment.
# Sources:
# - https://github.com/Den4ikAI/ruaccent
# - https://huggingface.co/ruaccent/accentuator
#   turbo3.1/model.onnx = 359,306,923 bytes (commit d7dee9e)
#   turbo2/model.onnx ≈ 343 MB; tiny ≈ 10 MB; tiny2 ≈ 10 MB; tiny2.1 ≈ 39.6 MB
#   small_poetry ≈ 39.6 MB; medium_poetry ≈ 326 MB; big_poetry ≈ 680 MB
#   nn_accent/model.onnx ≈ 785 KB; stress_usage_predictor ≈ 111 MB
RUACCENT_MODEL_SIZES = {
    "tiny": {"onnx_mb": 10.0, "notes": "omograph tiny; minimum RAM cited by upstream ≈ 512 MB"},
    "tiny2": {"onnx_mb": 10.0},
    "tiny2.1": {"onnx_mb": 39.6},
    "turbo": {"onnx_mb": 313},
    "turbo2": {"onnx_mb": 343},
    "turbo3": {"onnx_mb": 343},
    "turbo3.1": {
        "onnx_bytes": 359306923,
        "onnx_mb": 342.7,
        "source": "https://huggingface.co/ruaccent/accentuator/tree/main/nn/nn_omograph/turbo3.1 (model.onnx size 359306923)",
    },
    "small_poetry": {"onnx_mb": 39.6},
    "medium_poetry": {"onnx_mb": 326},
    "big_poetry": {"onnx_mb": 680},
}

REPO = "https://huggingface.co/ruaccent/accentuator"
PACKAGE = "https://github.com/Den4ikAI/ruaccent"


class RuAccentAdapter:
    def __init__(
        self,
        enabled: bool = False,
        model_size: str = "turbo3.1",
        workdir: Optional[str] = None,
        allow_download: bool = False,
    ):
        self.enabled = enabled
        self.model_size = model_size or "turbo3.1"
        self.workdir = workdir or None
        self.allow_download = allow_download
        self._impl = None
        self.available = False
        self.unavailable_reason = self._describe_unavailable()

    def info(self) -> Dict[str, Any]:
        return {
            "enabled": self.enabled,
            "available": self.available,
            "unavailable_reason": self.unavailable_reason,
            "model_size": self.model_size,
            "workdir": self.workdir,
            "allow_download": self.allow_download,
            "package": PACKAGE,
            "weights": REPO,
            "sizes": RUACCENT_MODEL_SIZES,
            "default_format": "plus (зам+ок); converted to LoRA acute (замо́к) for TTS",
        }

    def _describe_unavailable(self) -> str:
        if not self.enabled:
            return "RUAccent is disabled in settings (ruaccent_enabled=false)."
        return (
            "RUAccent models are not loaded. The adapter will not download weights. "
            "Install the `ruaccent` package and place models in ruaccent_workdir "
            "(from %s). Default turbo3.1 omograph ONNX is 359,306,923 bytes (~343 MB), "
            "plus a dictionary and smaller helper ONNX files. See %s."
            % (REPO, PACKAGE)
        )

    def process(self, text: str, as_acute: bool = True) -> Dict[str, Any]:
        """Return marked text or a fallback copy of the input."""
        if not self.enabled:
            return {
                "ok": False,
                "marked_text": text,
                "reason": self.unavailable_reason,
                "source": "local",
            }
        loaded = self._try_load()
        if not loaded:
            return {
                "ok": False,
                "marked_text": text,
                "reason": self.unavailable_reason,
                "source": "local",
            }
        marked = self._impl.process_all(text)
        if as_acute:
            marked = plus_to_acute(marked)
        return {"ok": True, "marked_text": marked, "reason": None, "source": "local"}

    def _try_load(self) -> bool:
        if self._impl is not None:
            return True
        try:
            from ruaccent import RUAccent  # type: ignore
        except ImportError:
            self.unavailable_reason = (
                "Python package `ruaccent` is not installed. "
                "Install it later on the GPU PC (`pip install ruaccent`) and point "
                "ruaccent_workdir at already-downloaded weights. Sizes: %s"
                % RUACCENT_MODEL_SIZES.get(self.model_size, {})
            )
            return False
        if not self.allow_download:
            # Refuse to call load() if it would contact the network to fetch models.
            # Upstream load() downloads into workdir / HF cache when files are missing.
            if not self.workdir:
                self.unavailable_reason = (
                    "ruaccent is installed, but no ruaccent_workdir is set and "
                    "downloads are disabled. Unpack models from %s first."
                    % REPO
                )
                return False
            from pathlib import Path as _P
            wd = _P(self.workdir)
            if not wd.exists():
                self.unavailable_reason = (
                    "Каталог RUAccent не найден: %s. "
                    "Проверьте ruaccent_workdir в настройках. Загрузка из сети отключена."
                    % self.workdir
                )
                return False
        try:
            accentizer = RUAccent()
            accentizer.load(
                omograph_model_size=self.model_size,
                use_dictionary=True,
                device="CPU",
                workdir=self.workdir,
            )
            self._impl = accentizer
            self.available = True
            self.unavailable_reason = None
            return True
        except Exception as exc:  # noqa: BLE001 — surface any load failure as fallback
            self.unavailable_reason = "RUAccent failed to load: %s" % type(exc).__name__
            return False
