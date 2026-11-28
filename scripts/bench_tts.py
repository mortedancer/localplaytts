#!/usr/bin/env python3
"""Speed bench on the GPU PC: same short phrase, CustomVoice and Base+LoRA.

For each mode: load once, then run 'baseline' (stock qwen-tts generate) and
'fast' (patched code predictor), two takes each, fixed seed.
Prints gen time, RTF, average/peak GPU utilisation (nvidia-smi polling),
time inside the code predictor, and writes fast_*.wav to data/smoke/.
Usage: python scripts/bench_tts.py [--attn sdpa|flash_attention_2|auto]
"""
from __future__ import annotations

import subprocess
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import localplaytts  # noqa: E402,F401  (drops an inherited CUDA_LAUNCH_BLOCKING=1 before CUDA init)
import torch  # noqa: E402

from localplaytts.config import Settings  # noqa: E402
from localplaytts.tts.base import TTSRequest  # noqa: E402
from localplaytts.tts.qwen import QwenTTS  # noqa: E402
from localplaytts.tts import qwen_fast  # noqa: E402

VARIANTS = [v for v in ("baseline", "loop", "graph", "graph2") if "--only" not in sys.argv or v in sys.argv[sys.argv.index("--only") + 1].split(",")]
PHRASE = "\u041F\u0440\u0438\u0432\u0435\u0442, \u044D\u0442\u043E \u043A\u043E\u0440\u043E\u0442\u043A\u0430\u044F \u043F\u0440\u043E\u0432\u0435\u0440\u043A\u0430 \u0441\u043A\u043E\u0440\u043E\u0441\u0442\u0438."
STRESS = "\u0417\u0430Ì\u043C\u043E\u043A \u0441\u0442\u043E\u0438Ì\u0442 \u043D\u0430 \u0445\u043E\u043B\u043C\u0435Ì, \u0430 \u043C\u0430Ì\u0441\u0442\u0435\u0440 \u043F\u043E\u0447\u0438\u043D\u0438Ì\u043B \u0437\u0430\u043C\u043EÌ\u043A."
class GpuPoll:
    def __init__(self):
        self.samples = []
        self._stop = threading.Event()

    def _run(self):
        while not self._stop.is_set():
            try:
                out = subprocess.run(
                    ["nvidia-smi", "--query-gpu=utilization.gpu", "--format=csv,noheader,nounits"],
                    capture_output=True, text=True, timeout=5,
                ).stdout.strip().splitlines()
                self.samples.append(int(out[0]))
            except Exception:
                pass
            self._stop.wait(0.25)

    def __enter__(self):
        self._t = threading.Thread(target=self._run, daemon=True)
        self._t.start()
        return self

    def __exit__(self, *a):
        self._stop.set()
        self._t.join()

    def stats(self):
        if not self.samples:
            return "n/a"
        return "avg %d%% / max %d%%" % (sum(self.samples) / len(self.samples), max(self.samples))


def greedy_check(model, name, req, ref, ref_text):
    """Greedy decode stock vs graphed: the audio codes should be (nearly) identical."""
    import numpy as np

    def run():
        kw = dict(text=req.text, language="Russian", do_sample=False, subtalker_dosample=False, max_new_tokens=400)
        if name == "custom_voice":
            w, sr = model.generate_custom_voice(speaker="Ryan", **kw)
        else:
            w, sr = model.generate_voice_clone(ref_audio=str(ref), ref_text=ref_text, **kw)
        return np.asarray(w[0], dtype=np.float32)

    qwen_fast.disable_fast_code_predictor(model)
    qwen_fast.disable_talker_graph(model)
    a = run()
    qwen_fast.enable_fast_code_predictor(model, cuda_graphs=True)
    qwen_fast.enable_talker_graph(model)
    b = run()
    n = min(len(a), len(b))
    corr = float(np.corrcoef(a[:n], b[:n])[0, 1]) if n > 10 else float("nan")
    print("greedy check %s: stock %d samples, graphed %d samples, corr %.4f, talker graph %s" % (
        name, len(a), len(b), corr, qwen_fast.talker_graph_info(model)))
    qwen_fast.disable_fast_code_predictor(model)
    qwen_fast.disable_talker_graph(model)


def main() -> int:
    attn = "auto"
    if "--attn" in sys.argv:
        attn = sys.argv[sys.argv.index("--attn") + 1]
    cfg = Settings().as_dict()
    out_dir = Settings().layout.root / "smoke"
    out_dir.mkdir(parents=True, exist_ok=True)
    ref = out_dir / "custom_voice.wav"
    ref_text = "\u041F\u0440\u0438\u0432\u0435\u0442! \u042D\u0442\u043E \u043F\u0440\u043E\u0432\u0435\u0440\u043A\u0430 \u0433\u043E\u043B\u043E\u0441\u0430 CustomVoice: \u0441\u0435\u0433\u043E\u0434\u043D\u044F \u0442\u0438\u0445\u0438\u0439 \u0432\u0435\u0447\u0435\u0440, \u0438 \u043C\u044B \u0447\u0438\u0442\u0430\u0435\u043C \u043F\u044C\u0435\u0441\u0443."
    print("CUDA_LAUNCH_BLOCKING overridden:", localplaytts.CUDA_LAUNCH_BLOCKING_OVERRIDDEN)
    print("torch", torch.__version__, "cuda", torch.version.cuda, "flash_attn usable:", qwen_fast.flash_attn_usable())
    tts = QwenTTS(
        model_size="1.7B", stress_lora_path=cfg.get("qwen_stress_lora_path") or "",
        model_paths={"custom_voice": cfg.get("qwen_customvoice_path") or "", "base": cfg.get("qwen_base_path") or "",
                     "voice_design": cfg.get("qwen_voicedesign_path") or ""},
        attn_implementation=attn, fast_code_predictor=False,
    )
    jobs = [
        ("custom_voice", TTSRequest(text=PHRASE, seed=7, voice_profile={"mode": "custom_voice", "qwen_speaker": "Ryan"})),
        ("clone_lora", TTSRequest(text=PHRASE, seed=7, voice_profile={"mode": "clone"},
                                  reference_audio=ref, reference_transcript=ref_text)),
    ]
    rows = []
    for name, req in jobs:
        t0 = time.perf_counter()
        model = tts._ensure_loaded(req.voice_profile["mode"])
        load = time.perf_counter() - t0
        impl = getattr(model.model.config, "_attn_implementation", "?")
        print("\n== %s: load %.1f s, attn=%s, dtype=%s, LoRA layers=%s" % (
            name, load, impl, next(model.model.parameters()).dtype, tts.lora_applied))
        cp = model.model.talker.code_predictor
        if "--check" in sys.argv:
            greedy_check(model, name, req, ref, ref_text)
        for variant in VARIANTS:
            qwen_fast.disable_fast_code_predictor(model)
            qwen_fast.disable_talker_graph(model)
            if variant == "graph2":
                qwen_fast.enable_fast_code_predictor(model, cuda_graphs=True)
                qwen_fast.enable_talker_graph(model)
            elif variant == "loop":
                qwen_fast.enable_fast_code_predictor(model, cuda_graphs=False)
            elif variant == "graph":
                qwen_fast.enable_fast_code_predictor(model, cuda_graphs=True)
            gen_fn = cp.generate
            acc = {"t": 0.0, "n": 0}

            def timed(*a, _f=gen_fn, **k):
                s = time.perf_counter()
                r = _f(*a, **k)
                acc["t"] += time.perf_counter() - s
                acc["n"] += 1
                return r

            cp.generate = timed
            for take in (1, 2):
                acc["t"], acc["n"] = 0.0, 0
                dest = out_dir / ("%s_%s_%s.wav" % ("fast" if variant == "graph2" else variant, name, take))
                torch.cuda.synchronize()
                with GpuPoll() as poll:
                    s = time.perf_counter()
                    res = tts.generate(req, dest)
                    torch.cuda.synchronize()
                    dt = time.perf_counter() - s
                audio = res.duration_ms / 1000.0
                row = "%-12s %-8s take%d gen %6.1f s audio %5.2f s RTF %5.2f GPU %s code_predictor %5.1f s in %d calls" % (
                    name, variant, take, dt, audio, dt / max(audio, 1e-6), poll.stats(), acc["t"], acc["n"])
                print(row)
                rows.append(row)
            cp.generate = gen_fn
            if variant == "graph2":
                print("talker graph:", qwen_fast.talker_graph_info(model))
            if variant in ("graph", "graph2"):
                err = getattr(cp, "_localplaytts_graph_error", None)
                print("cuda graph:", "FAILED " + err if err else ("on, " + str(getattr(cp, "_localplaytts_graph_check", "")) if getattr(cp, "_localplaytts_graph", None) else "not used"))
        qwen_fast.disable_fast_code_predictor(model)
        qwen_fast.disable_talker_graph(model)
        # Drop every local reference, otherwise two 1.7B models sit in VRAM and
        # Windows spills to shared system memory (GPU 100%, 10x slower).
        del model, cp, gen_fn, timed
        tts.unload()
        print("VRAM allocated after unload: %.2f GB" % (torch.cuda.memory_allocated() / 1024 ** 3))
    print("\n=== SUMMARY ===")
    for r in rows:
        print(r)
    return 0


if __name__ == "__main__":
    sys.exit(main())
