"""pc-run-fixes-6: does a character have a usable voice? (no silent fallback to the first speaker)

custom_voice needs a chosen ready-made speaker, a clone needs its reference file, VoiceDesign
needs a description. Used by POST .../generate with ``require_voice`` (the UI always sends it)
and by GET .../voice-check."""
from __future__ import annotations

from typing import Any, Dict, Optional

from localplaytts.i18n import t
from localplaytts.paths import resolve_voice_reference

CLONE_MODES = {"clone", "base", "base_clone"}
DESIGN_MODES = {"voice_design", "design", "voicedesign"}
FISH_MODES = {"fish_design", "fish"}


def voice_mode(vp: Optional[Dict[str, Any]]) -> str:
    vp = vp or {}
    mode = str(vp.get("mode") or vp.get("voice_mode") or "custom_voice").strip().lower()
    if mode in CLONE_MODES:
        return "clone"
    if mode in DESIGN_MODES:
        return "voice_design"
    if mode in FISH_MODES:
        return "fish_design"
    return "custom_voice"


def voice_problem(layout, project_id: str, character: Dict[str, Any]) -> Optional[str]:
    """None when the voice is usable, else a short localized reason."""
    vp = character.get("voice_profile") or {}
    mode = voice_mode(vp)
    if mode == "custom_voice":
        return None if str(vp.get("qwen_speaker") or "").strip() else t("voice.problem.no_qwen_speaker")
    if mode == "fish_design":
        # voices library B: Fish Drama 3 voice = description + seed (generated via runpod_fish)
        return None if str(vp.get("voice_description") or vp.get("description") or "").strip() \
            else t("voice.problem.fish_no_description")
    if mode == "voice_design":
        return None if str(vp.get("voice_description") or vp.get("description") or "").strip() \
            else t("voice.problem.no_description")
    if not (vp.get("reference_audio_path") or vp.get("reference_audio")):
        return t("voice.problem.no_clone_sample")
    try:
        ref = resolve_voice_reference(layout, project_id, vp)
    except Exception:  # noqa: BLE001
        ref = None
    if ref is None or not ref.is_file():
        return t("voice.problem.sample_missing")
    return None
