#!/usr/bin/env python3
"""A/B harness for Qwen3-TTS intelligibility (pc-run-fixes #3c). Run it on the GPU PC.

Matrix:  fast_code_predictor x talker_graph x Stress LoRA
         (talker_graph only exists together with fast_code_predictor, and the LoRA is
         applied only in clone mode, so meaningless combinations are skipped and listed).
Per combination: every line x every seed x --repeat takes, through the same text path
as the app's queue (strip_spoken_remarks -> plan_tts -> prepare_tts_text, utterances
joined with the planned pauses).  Every take is seeded the same way as in the app.

Measures per take: duration, RMS dBFS, voiced share, sha256 of the WAV, the app's
result validator verdict (tts/validate.py), generation time, and — only if a local ASR
is already installed — the recognised text and its similarity to the line text with
all markup stripped (tags, pauses, stress marks; yo folded to ye).  “Clear” means
similarity >= --threshold (0.6, as in the 27.11 PC run).

Determinism: the same (combination, line, seed) repeated --repeat times must give the
same WAV hash (or at least RMS within 0.1 dB); the share of such groups is reported.

Default text: examples/chekhov_medved.txt (Chekhov, The Bear, public domain), first
18 dialogue lines.  Never downloads anything: Qwen weights load with
local_files_only=True; ASR models are used only from the local cache unless
--allow-asr-download is given (the script prints the size first).

Examples (PC, PowerShell, from the repo root):
  .venv\\Scripts\\python scripts\\ab_qwen.py --out data\\ab_qwen
  .venv\\Scripts\\python scripts\\ab_qwen.py --mode clone --ref F:\\refs\\kira.wav --ref-text "..." --seeds 12345,777
  .venv\\Scripts\\python scripts\\ab_qwen.py --backend mock --max-lines 3 --asr off   # dry run, no GPU
Outputs: <out>/takes.csv, <out>/summary.csv, <out>/report.md, <out>/wav/*.wav
"""
from __future__ import annotations

import argparse
import csv
import difflib
import hashlib
import itertools
import json
import re
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

import localplaytts  # noqa: E402,F401  (drops an inherited CUDA_LAUNCH_BLOCKING=1 before CUDA init)
from localplaytts.audio.wavutil import read_pcm16_mono, silence, write_pcm16_mono  # noqa: E402
from localplaytts.markup.syntax import plan_tts  # noqa: E402
from localplaytts.parse.script import parse_text  # noqa: E402
from localplaytts.tts.base import TTSRequest  # noqa: E402
from localplaytts.tts.textprep import prepare_tts_text, strip_spoken_remarks, strip_stress_marks  # noqa: E402
from localplaytts.tts.validate import audio_stats, validate_utterance  # noqa: E402

DEFAULT_SCRIPT = ROOT / "examples" / "chekhov_medved.txt"
# Approximate download sizes of faster-whisper (CTranslate2) models, for the prompt.
ASR_SIZES_MB = {"tiny": 75, "base": 145, "small": 484, "medium": 1530, "large-v3": 3090}
_TAG_RE = re.compile(r"\[[^\]]*\]|<[^>]*>|instruct:\s*«[^»]*»")


# ------------------------------------------------------------------ text

def norm_words(text: str) -> List[str]:
    t = strip_stress_marks(_TAG_RE.sub(" ", text or "")).replace("\u0451", "\u0435").replace("\u0401", "\u0415").casefold()
    return re.findall(r"[\u0430-\u044Fa-z0-9]+", t)


def similarity(ref: str, hyp: str) -> float:
    a, b = norm_words(ref), norm_words(hyp)
    if not a and not b:
        return 1.0
    return difflib.SequenceMatcher(None, a, b).ratio()


def load_lines(script: Path, scene: int, max_lines: int) -> List[Dict[str, Any]]:
    parsed = parse_text(script.read_text(encoding="utf-8"), fmt="txt")
    if not 1 <= scene <= len(parsed.scenes):
        raise SystemExit("The file has %d scenes, but %d was requested" % (len(parsed.scenes), scene))
    out = []
    for ln in parsed.scenes[scene - 1].lines:
        if ln.line_type != "dialogue":
            continue
        marked = strip_spoken_remarks(ln.original_text, [ln.character] if ln.character else [])
        plan = plan_tts(marked)
        utts = [u for u in plan.get("utterances") or [] if (u.get("text") or u.get("silence_after_ms"))]
        if not utts and plan.get("text"):
            utts = [{"text": plan["text"], "rate": plan.get("rate"), "silence_after_ms": 0}]
        spoken = " ".join(u["text"] for u in utts if u.get("text"))
        if not norm_words(spoken):
            continue
        out.append({
            "n": len(out) + 1,
            "character": ln.character or "",
            "marked": ln.original_text,
            "instruct": plan.get("instruct"),
            "utterances": utts,
            # What ASR is compared against: the line with all markup stripped.
            "plain": " ".join(norm_words(spoken)),
        })
        if max_lines and len(out) >= max_lines:
            break
    return out


# ------------------------------------------------------------------ ASR

class Asr:
    def __init__(self, model: Any, name: str):
        self.model, self.name = model, name

    def transcribe(self, wav: Path) -> str:
        segments, _info = self.model.transcribe(str(wav), language="ru", beam_size=5, vad_filter=False)
        return " ".join(s.text.strip() for s in segments).strip()


def load_asr(args) -> Optional[Asr]:
    if args.asr == "off":
        return None
    try:
        from faster_whisper import WhisperModel  # type: ignore
    except ImportError:
        print("[ASR] faster-whisper is not installed in this venv — ASR scoring skipped "
              "(duration/silence/determinism metrics are still computed).")
        if args.asr == "require":
            raise SystemExit(2)
        return None
    name = args.asr_model
    try:
        model = WhisperModel(name, device=args.asr_device, compute_type=args.asr_compute,
                             local_files_only=not args.allow_asr_download)
    except Exception as exc:  # not in the local cache
        size = ASR_SIZES_MB.get(name)
        print("[ASR] model %r was not found locally (%s)." % (name, type(exc).__name__))
        print("[ASR] Download needs ~%s MB. Downloading only with the explicit --allow-asr-download flag."
              % (size if size else "?"))
        if args.asr == "require":
            raise SystemExit(2)
        return None
    print("[ASR] faster-whisper %s on %s (%s)" % (name, args.asr_device, args.asr_compute))
    return Asr(model, name)


# ------------------------------------------------------------------ synthesis

def combos(args) -> List[Dict[str, Any]]:
    out, skipped = [], []
    for fcp, tg, lora in itertools.product((False, True), (False, True), (False, True)):
        tag = "fcp%d_tg%d_lora%d" % (fcp, tg, lora)
        if tg and not fcp:
            skipped.append((tag, "talker_graph only works together with fast_code_predictor"))
            continue
        if lora and args.mode != "clone":
            skipped.append((tag, "LoRA is only applied in clone mode"))
            continue
        if args.only and tag not in args.only.split(","):
            continue
        out.append({"tag": tag, "fcp": fcp, "tg": tg, "lora": lora})
    for tag, why in skipped:
        print("[matrix] skipping %s: %s" % (tag, why))
    return out


def make_backend(args, combo: Dict[str, Any]):
    if args.backend == "mock":
        from localplaytts.tts.mock import MockTTS

        return MockTTS(sample_rate=24000)
    from localplaytts.config import Settings
    from localplaytts.tts.generation_queue import build_backend

    s = Settings(Path(args.data_dir) if args.data_dir else None).as_dict()
    s.update({
        "tts_backend": "qwen",
        "qwen_fast_code_predictor": combo["fcp"],
        "qwen_talker_graph": combo["tg"],
        "qwen_stress_lora_enabled": combo["lora"],
        "qwen_deterministic": bool(args.deterministic) and not args.no_deterministic,
    })
    if args.model_size:
        s["qwen_model_size"] = args.model_size
    return build_backend(s)


def synth_line(backend, line, args, seed: int, dest: Path) -> Dict[str, Any]:
    voice: Dict[str, Any] = {"mode": args.mode}
    if args.speaker:
        voice["qwen_speaker"] = args.speaker
    lora_path = getattr(backend, "stress_lora_path", "") or ""
    pieces: List[int] = []
    rate = 24000
    t0 = time.perf_counter()
    for utt in line["utterances"]:
        if utt.get("text"):
            text = prepare_tts_text(utt["text"], mode=args.mode, lora_path=lora_path)
            req = TTSRequest(
                text=text, instruct=line["instruct"], rate=utt.get("rate"), seed=seed,
                language="Russian", speaker=args.speaker, voice_profile=voice,
                reference_audio=Path(args.ref) if args.ref else None,
                reference_transcript=args.ref_text or None,
            )
            part = dest.with_suffix(".part.wav")
            res = backend.generate(req, part)
            samples, rate = read_pcm16_mono(res.path)
            part.unlink(missing_ok=True)
            pieces.extend(samples)
        if utt.get("silence_after_ms"):
            pieces.extend(silence(rate, int(utt["silence_after_ms"])))
    gen_s = time.perf_counter() - t0
    write_pcm16_mono(dest, pieces, rate)
    st = audio_stats(pieces, rate)
    verdict = validate_utterance(line["plain"], pieces, rate)
    return {
        "gen_s": round(gen_s, 3),
        "duration_s": round(st.duration_ms / 1000, 3),
        "rtf": round(gen_s / max(0.001, st.duration_ms / 1000), 3),
        "rms_dbfs": round(st.rms_dbfs, 2),
        "voiced": round(st.voiced_ratio, 3),
        "sha256": hashlib.sha256(dest.read_bytes()).hexdigest()[:16],
        "valid": verdict.ok,
        "valid_reason": verdict.reason,
    }


# ------------------------------------------------------------------ main

def parse_args(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--script", default=str(DEFAULT_SCRIPT), help="txt play (default: examples/chekhov_medved.txt)")
    ap.add_argument("--scene", type=int, default=1, help="scene number (default 1)")
    ap.add_argument("--max-lines", type=int, default=18, help="how many scene lines (0 = all)")
    ap.add_argument("--seeds", default="12345", help="comma-separated")
    ap.add_argument("--repeat", type=int, default=2, help="repeats per seed (determinism)")
    ap.add_argument("--mode", choices=["custom_voice", "clone", "voice_design"], default=None)
    ap.add_argument("--speaker", default=None, help="CustomVoice speaker id")
    ap.add_argument("--ref", default=None, help="WAV reference for clone")
    ap.add_argument("--ref-text", default=None, help="reference transcript")
    ap.add_argument("--model-size", default=None)
    ap.add_argument("--data-dir", default=None, help="data folder (model paths from settings.json)")
    ap.add_argument("--only", default=None, help="only these combinations, e.g. fcp0_tg0_lora1")
    ap.add_argument("--deterministic", action="store_true",
                    help="enable torch deterministic mode (off by default: breaks clone on torch 2.11)")
    ap.add_argument("--no-deterministic", action="store_true", help="(default) without deterministic mode")
    ap.add_argument("--backend", choices=["qwen", "mock"], default="qwen", help="mock = dry run without a GPU")
    ap.add_argument("--asr", choices=["auto", "off", "require"], default="auto")
    ap.add_argument("--asr-model", default="small")
    ap.add_argument("--asr-device", default="cpu", help="cpu by default: do not take VRAM from TTS")
    ap.add_argument("--asr-compute", default="int8")
    ap.add_argument("--allow-asr-download", action="store_true", help="allow downloading the ASR model")
    ap.add_argument("--threshold", type=float, default=0.6, help="‘clear’ threshold")
    ap.add_argument("--out", default=str(ROOT / "data" / "ab_qwen"))
    args = ap.parse_args(argv)
    if args.mode is None:
        args.mode = "clone" if args.ref else "custom_voice"
    if args.mode == "clone" and not args.ref and args.backend != "mock":
        ap.error("--mode clone requires --ref")
    return args


def main(argv=None) -> int:
    args = parse_args(argv)
    out = Path(args.out)
    (out / "wav").mkdir(parents=True, exist_ok=True)
    lines = load_lines(Path(args.script), args.scene, args.max_lines)
    seeds = [int(s) for s in str(args.seeds).split(",") if s.strip()]
    print("[ab] %s, scene %d: %d lines; seeds %s x %d repeat(s); mode %s"
          % (Path(args.script).name, args.scene, len(lines), seeds, args.repeat, args.mode))
    asr = load_asr(args)
    rows: List[Dict[str, Any]] = []
    for combo in combos(args):
        print("[ab] === %s ===" % combo["tag"])
        backend = make_backend(args, combo)
        try:
            for line in lines:
                for seed in seeds:
                    for rep in range(args.repeat):
                        dest = out / "wav" / ("%s_l%02d_s%d_r%d.wav" % (combo["tag"], line["n"], seed, rep))
                        row = {"combo": combo["tag"], "line": line["n"], "character": line["character"],
                               "seed": seed, "repeat": rep, "plain": line["plain"]}
                        try:
                            row.update(synth_line(backend, line, args, seed, dest))
                        except Exception as exc:  # keep going: one failure is a data point
                            row.update({"error": "%s: %s" % (type(exc).__name__, exc), "valid": False})
                            rows.append(row)
                            print("  l%02d s%d r%d ERROR %s" % (line["n"], seed, rep, row["error"]))
                            continue
                        if asr is not None:
                            row["asr"] = asr.transcribe(dest)
                            row["similarity"] = round(similarity(line["plain"], row["asr"]), 3)
                            row["intelligible"] = row["similarity"] >= args.threshold
                        rows.append(row)
                        print("  l%02d s%d r%d %.2fs %s %s%s" % (
                            line["n"], seed, rep, row["duration_s"], row["sha256"],
                            "ok" if row["valid"] else "FAIL",
                            (" sim=%.2f" % row["similarity"]) if "similarity" in row else ""))
        finally:
            unload = getattr(backend, "unload", None)
            if callable(unload):
                unload()
    summary = summarize(rows, len(lines), asr is not None)
    write_outputs(out, rows, summary, args, len(lines), asr)
    print("[ab] done: %s" % (out / "report.md"))
    return 0


def summarize(rows: List[Dict[str, Any]], n_lines: int, with_asr: bool) -> List[Dict[str, Any]]:
    out = []
    for tag in dict.fromkeys(r["combo"] for r in rows):
        rs = [r for r in rows if r["combo"] == tag]
        groups: Dict[tuple, List[Dict[str, Any]]] = {}
        for r in rs:
            groups.setdefault((r["line"], r["seed"]), []).append(r)
        same_hash = sum(1 for g in groups.values() if len({r.get("sha256") for r in g}) == 1 and "sha256" in g[0])
        same_rms = sum(1 for g in groups.values() if "rms_dbfs" in g[0]
                       and max(r.get("rms_dbfs", -999) for r in g) - min(r.get("rms_dbfs", 999) for r in g) <= 0.1)
        first = [r for r in rs if r["repeat"] == 0]
        item = {
            "combo": tag,
            "takes": len(rs),
            "errors": sum(1 for r in rs if r.get("error")),
            "valid_pct": round(100 * sum(1 for r in rs if r.get("valid")) / max(1, len(rs)), 1),
            "determinism_hash_pct": round(100 * same_hash / max(1, len(groups)), 1),
            "determinism_rms_pct": round(100 * same_rms / max(1, len(groups)), 1),
            "mean_rtf": round(sum(r.get("rtf", 0) for r in rs) / max(1, len(rs)), 3),
        }
        if with_asr:
            per_seed = {}
            for r in first:
                per_seed.setdefault(r["seed"], []).append(bool(r.get("intelligible")))
            item["intelligible_per_seed"] = " ".join("%d:%d/%d" % (s, sum(v), n_lines) for s, v in per_seed.items())
            item["intelligible_min"] = min((sum(v) for v in per_seed.values()), default=0)
            item["mean_similarity"] = round(sum(r.get("similarity", 0) for r in rs) / max(1, len(rs)), 3)
        out.append(item)
    return out


def write_outputs(out: Path, rows, summary, args, n_lines: int, asr) -> None:
    keys = ["combo", "line", "character", "seed", "repeat", "duration_s", "gen_s", "rtf", "rms_dbfs", "voiced",
            "sha256", "valid", "valid_reason", "similarity", "intelligible", "asr", "plain", "error"]
    with (out / "takes.csv").open("w", encoding="utf-8-sig", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=keys, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    skeys = list(dict.fromkeys(k for s in summary for k in s))
    with (out / "summary.csv").open("w", encoding="utf-8-sig", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=skeys)
        w.writeheader()
        w.writerows(summary)
    md = ["# A/B Qwen3-TTS — %s" % time.strftime("%Y-%m-%d %H:%M"), "",
          "- Text: `%s`, scene %d, lines: %d" % (Path(args.script).name, args.scene, n_lines),
          "- Mode: %s; seeds: %s; repeats: %d; deterministic: %s; backend: %s"
          % (args.mode, args.seeds, args.repeat, bool(args.deterministic) and not args.no_deterministic, args.backend),
          "- ASR: %s (compared with markup-stripped text, threshold %.2f)"
          % ("faster-whisper " + asr.name if asr else "no (not installed or disabled)", args.threshold),
          "- Goal: clear ≥16/18 on the best combination.", "",
          "| " + " | ".join(skeys) + " |", "|" + "---|" * len(skeys)]
    for s in summary:
        md.append("| " + " | ".join(str(s.get(k, "")) for k in skeys) + " |")
    md += ["", "Per-take details: `takes.csv`; WAV: `wav/`.", ""]
    (out / "report.md").write_text("\n".join(md), encoding="utf-8")
    (out / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    sys.exit(main())
