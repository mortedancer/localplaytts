"""Standalone faster-whisper worker for the garble detector (pc-run-fixes-3 #3, -4).

Run by an EXTERNAL python that has faster_whisper (on the PC: C:\\pys\\Python310\\python.exe,
the app venv has none). Stdlib + faster_whisper only; never downloads (HF offline,
local_files_only). Protocol: one JSON object per line on stdin
  {"wav": "<path to 16 kHz mono int16 wav>", "model": "medium", "device": "cpu"}
and one JSON line on stdout: {"ok": true, "text": "..."} or {"ok": false, "error": "..."}.
{"ping": true} answers {"ok": true, "pong": true} without loading a model.
pc-run-fixes-5: {"load": true, "model", "device"} only loads the model ({"ok": true, "loaded": true})
so the API can give model loading a long timeout and each clip a short one; a request may
carry "opts" (decode options: condition_on_previous_text, no_speech_threshold,
max_new_tokens, temperature, ...) — options this faster_whisper version does not know are
dropped (reported back in "dropped").
Diagnostics (tracebacks) go to stderr, which the API copies into its log.

pc-run-fixes-4: when run as a script, Python puts THIS folder first in sys.path.  It used to
live in localplaytts/tts next to queue.py, which then shadowed the stdlib ``queue`` inside
huggingface_hub («No module named 'localplaytts'»).  The worker now lives in its own folder
(nothing stdlib-named next to it) AND drops its own folder from sys.path before importing
anything else.
"""
import sys



def _drop_own_dir():
    import os

    here = os.path.normcase(os.path.abspath(os.path.dirname(os.path.abspath(__file__))))
    sys.path[:] = [p for p in sys.path
                   if os.path.normcase(os.path.abspath(p or os.curdir)) != here]


_drop_own_dir()

import io  # noqa: E402
import json  # noqa: E402
import os  # noqa: E402
import traceback  # noqa: E402

os.environ.setdefault("HF_HUB_OFFLINE", "1")


def _err(msg):
    try:
        sys.stderr.write(msg.rstrip("\n") + "\n")
        sys.stderr.flush()
    except Exception:  # noqa: BLE001
        pass


def _decode_opts(fn, opts):
    """Keep only keyword arguments that this faster_whisper's transcribe() accepts."""
    import inspect

    try:
        params = inspect.signature(fn).parameters
    except (TypeError, ValueError):
        return dict(opts), []
    if any(p.kind == p.VAR_KEYWORD for p in params.values()):
        return dict(opts), []
    keep = {k: v for k, v in opts.items() if k in params}
    return keep, sorted(k for k in opts if k not in params)


def main():
    out = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", line_buffering=True)
    inp = io.TextIOWrapper(sys.stdin.buffer, encoding="utf-8")
    models = {}
    try:
        from faster_whisper import WhisperModel
    except Exception as exc:  # noqa: BLE001
        _err(traceback.format_exc())
        out.write(json.dumps({"ok": False, "error": "faster_whisper cannot be imported: %s" % exc},
                             ensure_ascii=False) + "\n")
        return 3
    out.write(json.dumps({"ok": True, "ready": True}) + "\n")
    for raw in inp:
        raw = raw.strip()
        if not raw:
            continue
        try:
            req = json.loads(raw)
            if req.get("ping"):
                out.write(json.dumps({"ok": True, "pong": True}) + "\n")
                continue
            name = req.get("model") or "medium"
            device = req.get("device") or "cpu"
            key = (name, device)
            if key not in models:
                models[key] = WhisperModel(name, device=device,
                                           compute_type="float16" if device == "cuda" else "int8",
                                           local_files_only=True)
            if req.get("load"):
                out.write(json.dumps({"ok": True, "loaded": True}) + "\n")
                continue
            opts, dropped = _decode_opts(models[key].transcribe, req.get("opts") or {})
            # pc-run-fixes-6 #3: soft per-clip deadline. faster_whisper decodes lazily, segment by
            # segment; past the deadline we stop asking for more and answer «timeout» ourselves,
            # so the parent does not have to kill this worker (and reload the model, ~21 s).
            # A single segment that never ends is still caught by the parent's hard timeout.
            import time as _time
            deadline = float(req.get("deadline_s") or 0)
            t0 = _time.monotonic()
            segments, _ = models[key].transcribe(req["wav"], language="ru", beam_size=1, **opts)
            parts, over = [], False
            for seg in segments:
                parts.append(seg.text)
                if deadline and _time.monotonic() - t0 > deadline:
                    over = True
                    break
            resp = {"ok": True, "text": " ".join(parts), "dropped": dropped}
            if over:
                resp = {"ok": False, "timeout": True, "soft": True, "dropped": dropped,
                        "error": "ASR did not finish in %d s" % round(deadline)}
            out.write(json.dumps(resp, ensure_ascii=False) + "\n")
        except Exception as exc:  # noqa: BLE001
            _err(traceback.format_exc())
            out.write(json.dumps({"ok": False, "error": ("%s: %s" % (type(exc).__name__, exc))[:300]},
                                 ensure_ascii=False) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
