#!/usr/bin/env python3
"""Load each Qwen voice mode, generate one Russian line, free the GPU, print VRAM.

Intended for the GPU PC after weights and the CUDA torch wheel are in place.
Never downloads models. Exits with a clear message if a path or CUDA is missing.
Do not run this as part of the box test suite.

Order: CustomVoice -> Base clone (+ stress LoRA, reference = the CustomVoice wav)
-> Base clone without LoRA (same text, for an A/B by ear) -> VoiceDesign.
Only one model is in memory at a time. Per mode it prints load time,
generation time and peak VRAM (torch max_memory_allocated / reserved).
Add --no-ab to skip the clone-without-LoRA pass.
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
src = ROOT / "src"
if str(src) not in sys.path:
    sys.path.insert(0, str(src))

from localplaytts.config import Settings
from localplaytts.gpu import vram_snapshot
from localplaytts.tts.base import TTSRequest
from localplaytts.tts.qwen import CUDAOOMError, QwenNotAvailable, QwenTTS

# Sample Russian utterances (SPEC §3.6); escaped so the file has no raw Cyrillic.
CV_TEXT = "\u041F\u0440\u0438\u0432\u0435\u0442! \u042D\u0442\u043E \u043F\u0440\u043E\u0432\u0435\u0440\u043A\u0430 \u0433\u043E\u043B\u043E\u0441\u0430 CustomVoice: \u0441\u0435\u0433\u043E\u0434\u043D\u044F \u0442\u0438\u0445\u0438\u0439 \u0432\u0435\u0447\u0435\u0440, \u0438 \u043C\u044B \u0447\u0438\u0442\u0430\u0435\u043C \u043F\u044C\u0435\u0441\u0443."
STRESS_TEXT = "\u0417\u0430Ì\u043C\u043E\u043A \u0441\u0442\u043E\u0438Ì\u0442 \u043D\u0430 \u0445\u043E\u043B\u043C\u0435Ì, \u0430 \u043C\u0430Ì\u0441\u0442\u0435\u0440 \u043F\u043E\u0447\u0438\u043D\u0438Ì\u043B \u0437\u0430\u043C\u043EÌ\u043A \u0432 \u0434\u0432\u0435\u0440\u0438Ì."
DESIGN_TEXT = "\u0417\u0434\u0440\u0430\u0432\u0441\u0442\u0432\u0443\u0439\u0442\u0435. \u042D\u0442\u043E \u043F\u0440\u043E\u0432\u0435\u0440\u043A\u0430 \u0440\u0435\u0436\u0438\u043C\u0430 VoiceDesign, \u0433\u043E\u043B\u043E\u0441 \u043F\u043E \u043E\u043F\u0438\u0441\u0430\u043D\u0438\u044E."



def _fmt(snap):
    if not snap or not snap.get("available"):
        return "no data"
    free = snap.get("free_gb")
    total = snap.get("total_gb")
    if free is None or total is None:
        return snap.get("label") or "no data"
    return "%.2f / %.2f GB free/total (%s)" % (free, total, snap.get("label") or "")


def _torch():
    try:
        import torch  # type: ignore

        return torch if torch.cuda.is_available() else None
    except Exception:
        return None


def _reset_peak():
    t = _torch()
    if t is not None:
        t.cuda.synchronize()
        t.cuda.reset_peak_memory_stats()


def _peak():
    t = _torch()
    if t is None:
        return "no data"
    t.cuda.synchronize()
    return "alloc %.2f GB, reserved %.2f GB" % (
        t.cuda.max_memory_allocated() / 1024 ** 3,
        t.cuda.max_memory_reserved() / 1024 ** 3,
    )


def main() -> int:
    ab = "--no-ab" not in sys.argv
    settings = Settings()
    cfg = settings.as_dict()
    out_dir = settings.layout.root / "smoke"
    out_dir.mkdir(parents=True, exist_ok=True)
    t = _torch()
    print("Python:", sys.version.split()[0])
    if t is not None:
        print("torch:", t.__version__, "CUDA", t.version.cuda, "device", t.cuda.get_device_name(0))
    else:
        print("torch CUDA: no")
    print("Settings data dir:", settings.layout.root)
    print("CustomVoice:", cfg.get("qwen_customvoice_path"))
    print("Base:       ", cfg.get("qwen_base_path"))
    print("VoiceDesign:", cfg.get("qwen_voicedesign_path"))
    print("LoRA:       ", cfg.get("qwen_stress_lora_path"))
    print("VRAM before:", _fmt(vram_snapshot()))

    paths = {
        "custom_voice": cfg.get("qwen_customvoice_path") or "",
        "base": cfg.get("qwen_base_path") or "",
        "voice_design": cfg.get("qwen_voicedesign_path") or "",
    }
    size = cfg.get("qwen_model_size") or "1.7B"
    tts = QwenTTS(model_size=size, stress_lora_path=cfg.get("qwen_stress_lora_path") or "", model_paths=paths)
    tts_nolora = QwenTTS(model_size=size, stress_lora_path="", model_paths=paths)

    cv_wav = out_dir / "custom_voice.wav"
    jobs = [
        ("custom_voice", tts, TTSRequest(text=CV_TEXT, seed=1234,
                                         voice_profile={"mode": "custom_voice", "qwen_speaker": "Ryan"})),
        ("clone_lora", tts, TTSRequest(text=STRESS_TEXT, seed=1234, voice_profile={"mode": "clone"},
                                       reference_audio=cv_wav, reference_transcript=CV_TEXT)),
    ]
    if ab:
        jobs.append(("clone_nolora", tts_nolora, TTSRequest(text=STRESS_TEXT, seed=1234, voice_profile={"mode": "clone"},
                                                            reference_audio=cv_wav, reference_transcript=CV_TEXT)))
    jobs.append(("voice_design", tts, TTSRequest(text=DESIGN_TEXT, seed=1234, voice_profile={
        "mode": "voice_design", "voice_description": "\u0422\u0451\u043F\u043B\u044B\u0439 \u0441\u043F\u043E\u043A\u043E\u0439\u043D\u044B\u0439 \u0436\u0435\u043D\u0441\u043A\u0438\u0439 \u0433\u043E\u043B\u043E\u0441 \u0441\u0440\u0435\u0434\u043D\u0438\u0445 \u043B\u0435\u0442, \u043C\u044F\u0433\u043A\u0430\u044F \u0434\u0438\u043A\u0446\u0438\u044F."})))

    failed = 0
    summary = []
    for name, engine, request in jobs:
        dest = out_dir / ("%s.wav" % name)
        print("\n=== %s ===" % name)
        # exclusive slot across both engines
        for other in (tts, tts_nolora):
            if other is not engine:
                other.unload()
        _reset_peak()
        try:
            t0 = time.perf_counter()
            mode = request.voice_profile.get("mode")
            engine._ensure_loaded(mode)
            t1 = time.perf_counter()
            result = engine.generate(request, dest)
            t2 = time.perf_counter()
            lora = engine.lora_applied
            line = "%s: load %.1f s, gen %.1f s, audio %.2f s, peak %s, LoRA layers %s" % (
                name, t1 - t0, t2 - t1, result.duration_ms / 1000.0, _peak(), lora)
            print("ok:", result.path)
            print(line)
            print("VRAM now:", _fmt(vram_snapshot()))
            summary.append(line)
        except (QwenNotAvailable, CUDAOOMError) as exc:
            print("ERROR:", exc)
            summary.append("%s: ERROR %s" % (name, exc))
            failed += 1
        except Exception as exc:  # noqa: BLE001
            print("ERROR:", type(exc).__name__, exc)
            summary.append("%s: ERROR %s: %s" % (name, type(exc).__name__, exc))
            failed += 1
    print("\n=== Free GPU memory ===")
    tts_nolora.unload()
    info = tts.free_vram()
    before = (info.get("before") or {}).get("free_gb")
    after = (info.get("after") or {}).get("free_gb")
    if not info.get("available"):
        print("no data")
    else:
        print("Free before: %s GB · after: %s GB" % (before, after))
    print("VRAM after:", _fmt(vram_snapshot()))
    print("\n=== SUMMARY ===")
    for line in summary:
        print(line)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
