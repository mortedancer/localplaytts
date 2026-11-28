"""Recommend 0.6B vs 1.7B from available VRAM. Default is 1.7B (maintainer). Never downloads weights."""

from __future__ import annotations

from typing import Any, Dict, Optional

# Download sizes from Hugging Face API (usedStorage / sibling blobs), retrieved 2026-11-26.
# https://huggingface.co/Qwen/Qwen3-TTS-12Hz-0.6B-CustomVoice
#   model.safetensors 1,811,626,576 + speech_tokenizer 682,293,092; usedStorage 2,493,919,668
# https://huggingface.co/Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice
#   model.safetensors 3,833,402,552 + speech_tokenizer 682,293,092; usedStorage 4,617,449,338
# License: Apache-2.0. Official repo: https://github.com/QwenLM/Qwen3-TTS
#
# VRAM (bf16/fp16) sources:
# - KloudiHub (updated 2026-09-30): 1.7B bf16 ≈ 3.9 GB weights, 6 GB cited as a minimum;
#   0.6B weights download 2.5 GB, 4–6 GB GPU "comfortable". Qwen does not publish official VRAM.
#   https://news.kloudihub.com/qwen3-tts-deep-dive-design/
# - DeepWiki / groxaxo (RTX 3090): 0.6B bf16 ~2–3 GB, 1.7B ~3.89 GB, min 6 GB.
#   https://deepwiki.com/groxaxo/Qwen3-TTS-Openai-Fastapi/7.4-hardware-considerations
# - Kimono Oyaji, RTX 3070 8 GB, qwen-tts 0.1.1, bf16, sdpa, 856-character batch
#   (article 2026-11-03/08, measured 2026-10-28):
#   0.6B CustomVoice peak nvidia-smi 3,276 MiB (PyTorch reserved 2,986, used 2,556)
#   1.7B CustomVoice peak nvidia-smi 5,920 MiB (PyTorch reserved 5,630, used 4,702)
#   https://kimono-oyaji.com/en/voicevox-qwen3-tts-rtx3070-speed-en/
#
# Stress LoRA: siriusfreak/qwen3-tts-12hz-1.7b-ru-stress-cf adapter ≈ 35 MB (r=16, ≈17.4M params).
# https://huggingface.co/siriusfreak/qwen3-tts-12hz-1.7b-ru-stress-cf
# Merged BF16 checkpoint is a drop-in ~4.5 GB (community reports 3.9–4.5 GB).

MODEL_INFO = {
    "0.6B": {
        "hf_id": "Qwen/Qwen3-TTS-12Hz-0.6B-CustomVoice",
        "params_reported": 905788672,
        "weights_bytes": 1811626576,
        "tokenizer_bytes": 682293092,
        "repo_used_storage_bytes": 2493919668,
        "peak_vram_mib_measured": 3276,
        "weight_vram_gb_community": 2.5,
    },
    "1.7B": {
        "hf_id": "Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice",
        "params_reported": 1916676352,
        "weights_bytes": 3833402552,
        "tokenizer_bytes": 682293092,
        "repo_used_storage_bytes": 4617449338,
        "peak_vram_mib_measured": 5920,
        "weight_vram_gb_community": 3.9,
    },
}

LORA_INFO = {
    "id": "siriusfreak/qwen3-tts-12hz-1.7b-ru-stress-cf",
    "adapter_mb": 35,
    "format": "LoRA r=16 alpha=32, or merged BF16 (~4.5 GB)",
    "stress_mark": "combining acute U+0301 after the stressed vowel",
    "license_note": "Adapter Apache-2.0; author asks to review training-data licenses before commercial use.",
    "source": "https://huggingface.co/siriusfreak/qwen3-tts-12hz-1.7b-ru-stress-cf",
}

# Headroom we want above measured peak for OS, CUDA context growth, longer lines.
HEADROOM_MIB = 1024
LORA_MIB = 70  # adapter in VRAM, upper bound


def detect_cuda_vram_mib() -> Optional[int]:
    try:
        import torch  # type: ignore
    except ImportError:
        return None
    try:
        if not torch.cuda.is_available():
            return None
        free_b, total_b = torch.cuda.mem_get_info()
        return int(free_b // (1024 * 1024))
    except Exception:
        try:
            props = torch.cuda.get_device_properties(0)
            return int(props.total_memory // (1024 * 1024))
        except Exception:
            return None


def recommend_model(free_vram_mib: Optional[int] = None, other_processes_mib: int = 0) -> Dict[str, Any]:
    """Recommend a size for ~8 GB usable (RTX 3080 10 GB minus ~2 GB already in use)."""
    detected = detect_cuda_vram_mib()
    usable = free_vram_mib if free_vram_mib is not None else detected
    # Conservative peaks: measured 3070 figures + LoRA + headroom.
    need_06 = MODEL_INFO["0.6B"]["peak_vram_mib_measured"] + LORA_MIB + HEADROOM_MIB
    need_17 = MODEL_INFO["1.7B"]["peak_vram_mib_measured"] + LORA_MIB + HEADROOM_MIB
    recommended = "1.7B"
    reason = (
        "Default 1.7B CustomVoice (project decision): measured peak 5,920 MiB on an RTX 3070 (bf16) plus "
        "~70 MiB LoRA and ~1 GiB headroom is comfortable in ~8 GiB usable VRAM."
    )
    if usable is not None and usable >= need_17:
        recommended = "1.7B"
        reason = (
            "Detected free VRAM (%s MiB) covers the measured 1.7B peak 5,920 MiB "
            "+ LoRA + ~1 GiB headroom, so 1.7B is feasible for one job at a time."
            % usable
        )
    elif usable is not None and usable < need_06:
        recommended = "0.6B"
        reason = (
            "Free VRAM (%s MiB) is tight even for 0.6B (budget ~%s MiB). "
            "Нажмите «Освободить память GPU», остановите другие процессы или используйте MockTTS."
            % (usable, need_06)
        )
    elif usable is not None and usable < need_17:
        recommended = "1.7B"
        reason = (
            "По умолчанию выбран 1.7B, но свободная VRAM (%s MiB) ниже бюджета ~%s MiB. "
            "Перед загрузкой нажмите «Освободить память GPU» или временно выберите 0.6B."
            % (usable, need_17)
        )
    return {
        "recommended": recommended,
        "reason": reason,
        "detected_free_vram_mib": detected,
        "usable_vram_mib_override": free_vram_mib,
        "budgets_mib": {"0.6B": need_06, "1.7B": need_17},
        "models": MODEL_INFO,
        "lora": LORA_INFO,
        "note": (
            "On the maintainer's RTX 3080 10 GB with ~2 GB already used (~8 GB usable), "
            "prefer 0.6B while those processes run. 1.7B can fit if they are stopped "
            "and generation is single-job; long lines and concurrent jobs may OOM. "
            "Weights are not downloaded by this software until explicitly requested."
        ),
        "sources": [
            "https://huggingface.co/Qwen/Qwen3-TTS-12Hz-0.6B-CustomVoice",
            "https://huggingface.co/Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice",
            "https://github.com/QwenLM/Qwen3-TTS",
            "https://news.kloudihub.com/qwen3-tts-deep-dive-design/",
            "https://deepwiki.com/groxaxo/Qwen3-TTS-Openai-Fastapi/7.4-hardware-considerations",
            "https://kimono-oyaji.com/en/voicevox-qwen3-tts-rtx3070-speed-en/",
            "https://huggingface.co/siriusfreak/qwen3-tts-12hz-1.7b-ru-stress-cf",
        ],
    }
