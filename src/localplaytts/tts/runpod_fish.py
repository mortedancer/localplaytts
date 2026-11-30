"""runpod_fish: Fish Audio Drama 3 on a Runpod Serverless endpoint (paid, remote GPU).

The endpoint runs the worker from /workspace/fish_runpod/worker (JSON job API in front of the
fish-speech api_server). This backend:

* sends one job per utterance via POST /v2/<endpoint>/run and polls /status/<id> (no blind
  retries: a retried /run would be a second billed job);
* maps a character's clone voice to reference_audio (base64 WAV) + reference_text;
* receives text already converted to Drama 3 syntax by tts/fish_markup.py;
* counts money: executionTime (GPU seconds billed for the job) x price, plus the worker's
  idle wait after the last request of a generation job and the container boot on a cold
  worker (both are billed by Runpod but not reported per request) -> ledger
  data/runpod_spend.json, queue log and UI;
* enforces a HARD per-job spending limit: a request is not sent when its estimate would
  cross the limit, and every request carries policy.executionTimeout = the time the
  remaining budget can pay for, so Runpod itself kills a runaway job.

The Runpod API key comes from data/secrets/runpod_key or env RUNPOD_API_KEY and is never
logged, returned or written anywhere else.
"""

from __future__ import annotations

import base64
import hashlib
import json
import math
import os
import re
import struct
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from localplaytts.audio.wavutil import read_pcm16_mono, write_pcm16_mono
from localplaytts.compat import parse_iso, utcnow, utcnow_iso
from localplaytts.tts.base import TTSBackend, TTSRequest, TTSResult
from localplaytts.tts import runpod_guard
from localplaytts.paid.journal import atomic_write_chunks, atomic_write_json
from localplaytts.paid.runpod_tickets import ACTIVE as ACTIVE_TICKETS, UNKNOWN as UNKNOWN_TICKETS, RunpodTickets

#: pc-run-fixes-10 (A2/A3): readable texts for unknown outcomes
MSG_SUBMIT_UNKNOWN = ("the connection to RunPod dropped during submit — the job may have been accepted and billed; "
                      "not sending again (retry only from the button, with a price)")
MSG_EXPIRED = "RunPod no longer returns the result — the job may have been billed"
GRAPHQL_URL = "https://api.runpod.io/graphql"
BILLING_URL = "https://rest.runpod.io/v1/billing/endpoints"

ENDPOINT_ID_RE = re.compile(r"^[A-Za-z0-9_-]{4,64}$")
TERMINAL = ("COMPLETED", "FAILED", "CANCELLED", "TIMED_OUT", "REJECTED")
MIN_EXECUTION_TIMEOUT_S = 5  # Runpod minimum

# pc-run-fixes-8: the worker's warm state is shared by every RunpodFishTTS of the process (queue,
# preview, editor), keyed by endpoint (and clock, so tests with fake clocks stay independent):
# a fresh job right after another one is priced warm.
_WARM: Dict[Tuple[str, int], float] = {}
_WARM_LOCK = threading.Lock()

# pc-run-fixes-8: per-thread callback the queue sets to see a line's state (runpod_queue /
# synth / check); the backend calls it while a request waits in Runpod's queue or runs.
_TL = threading.local()


def set_state_hook(hook: Optional[Callable[[str], None]]) -> None:
    _TL.hook = hook


def _state(state: str) -> None:
    hook = getattr(_TL, "hook", None)
    if hook is not None:
        try:
            hook(state)
        except Exception:  # noqa: BLE001 - progress must never break synthesis
            pass


class RunpodFishError(RuntimeError):
    """One utterance failed; the queue marks the line as error and goes on."""

    def __init__(self, message: str, code: str = "RUNPOD_ERROR"):
        super().__init__(message)
        self.code = code


class RunpodFatalError(RunpodFishError):
    """Every next line would fail the same way (no key, wrong endpoint, no weights): stop the job."""


class RunpodSpendLimitError(RunpodFatalError):
    """The per-job hard spending limit is reached; nothing more is sent."""


# Worker error codes (worker/src/errors.py) -> readable Russian text, fatal?
WORKER_ERRORS: Dict[str, Tuple[str, bool]] = {
    "TEXT_TOO_LONG": ("the line is longer than the endpoint MAX_TEXT_LENGTH — split it", False),
    "BAD_REFERENCE": ("the voice reference was rejected by the worker", False),
    "INVALID_INPUT": ("the worker rejected the request", False),
    "UNSUPPORTED_FORMAT": ("the format is not supported by the worker", False),
    "CUDA_OOM": ("the endpoint GPU ran out of memory (needs 48 GB; try a shorter line)", False),
    "GENERATION_FAILED": ("the worker could not synthesize the line", False),
    "WEIGHTS_MISSING": ("the endpoint has no Drama 3 weights — run download_weights once (see docs/runpod_fish.md)", True),
    "SERVER_FAILED": ("the fish-speech server crashed on the endpoint", False),
    "SERVER_START_TIMEOUT": ("the model on the endpoint did not load in the allotted time", True),
    "DOWNLOAD_FAILED": ("weight download failed", True),
}


def _never_sent(exc: BaseException) -> bool:
    """True only when the request certainly did not reach RunPod (DNS / connection refused)."""
    import socket
    reason = getattr(exc, "reason", None) if isinstance(exc, urllib.error.URLError) else exc
    return isinstance(reason, (ConnectionRefusedError, socket.gaierror))


def _num(settings: Dict[str, Any], key: str, default: float) -> float:
    try:
        value = settings.get(key)
        return float(default if value is None or value == "" else value)
    except (TypeError, ValueError):
        return float(default)


# --------------------------------------------------------------------------- transports
class UrllibTransport:
    """Real HTTPS calls to api.runpod.ai. Only used when a key and an endpoint are set."""

    def request(self, method: str, url: str, headers: Dict[str, str], body: Optional[Dict[str, Any]],
                timeout: float) -> Tuple[int, Dict[str, Any]]:
        runpod_guard.check_url(url)  # offline (tests/e2e): never leaves the machine
        data = json.dumps(body).encode("utf-8") if body is not None else None
        req = urllib.request.Request(url, data=data, method=method, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 - fixed https base
                raw = resp.read()
                return resp.status, (json.loads(raw.decode("utf-8")) if raw else {})
        except urllib.error.HTTPError as exc:
            raw = exc.read() or b""
            try:
                payload = json.loads(raw.decode("utf-8")) if raw else {}
            except ValueError:
                payload = {"error": raw.decode("utf-8", "replace")[:300]}
            return exc.code, payload if isinstance(payload, dict) else {"error": str(payload)}


def _wav_bytes(seconds: float, rate: int = 44100, seed: int = 0) -> bytes:
    n = max(1, int(seconds * rate))
    freq = 160 + (seed % 240)
    fade = max(1, int(rate * 0.02))  # like real speech the take decays at the end (pc7 D9 cut check)
    frames = b"".join(struct.pack("<h", int(7000 * math.sin(2 * math.pi * freq * i / rate)
                                              * (0.6 + 0.4 * math.sin(2 * math.pi * 3 * i / rate))
                                              * min(1.0, (n - i) / fade)))
                      for i in range(n))
    hdr = b"RIFF" + struct.pack("<I", 36 + len(frames)) + b"WAVE"
    hdr += b"fmt " + struct.pack("<IHHIIHH", 16, 1, 1, rate, rate * 2, 2, 16)
    return hdr + b"data" + struct.pack("<I", len(frames)) + frames



def _resample(samples, src_rate: int, rate: int):
    try:
        import array
        import audioop  # stdlib up to 3.12

        buf = array.array("h", [max(-32768, min(32767, int(x))) for x in samples]).tobytes()
        out, _ = audioop.ratecv(buf, 2, 1, int(src_rate), int(rate), None)
        return list(array.array("h", out))
    except ImportError:  # pragma: no cover - Python 3.13+: linear fallback
        ratio = src_rate / float(rate)
        n = int(len(samples) / ratio)
        res = []
        for i in range(n):
            pos = i * ratio
            j = int(pos)
            a = samples[j]
            b = samples[j + 1] if j + 1 < len(samples) else a
            res.append(int(a + (b - a) * (pos - j)))
        return res

_DEDUPE_LOCK = threading.Lock()


class MockRunpodTransport:
    """Offline stand-in for a Runpod endpoint running the Drama 3 worker (tests, box, demos).

    Never touches the network. ``fail`` maps a text substring to a worker error code;
    ``http_status`` forces an HTTP error on /run (401, 404 ...).
    """

    def __init__(self, exec_ms_per_char: float = 60.0, cold_start_ms: int = 0, fail: Optional[Dict[str, str]] = None,
                 http_status: Optional[int] = None, polls_before_done: int = 1,
                 worker_model: bool = False, idle_timeout_s: float = 5.0, cold_s: float = 45.0,
                 job_s: float = 0.0, clock: Callable[[], float] = time.time, fail_polls: int = 0,
                 cancel_fail: bool = False, accept_then_drop: int = 0, bad_audio: bool = False,
                 run_http_on: Optional[Dict[int, int]] = None, idle_timeout_graphql: Optional[float] = None,
                 billing_form: str = "list", billing_status: int = 200, hold: bool = False,
                 job_overrides: Optional[Dict[str, Any]] = None, output_overrides: Optional[Dict[str, Any]] = None):
        self.exec_ms_per_char = exec_ms_per_char
        #: merged into every job / its output (e.g. executionTime=7000, cold_start + server_load_s)
        self.job_overrides = dict(job_overrides or {})
        self.output_overrides = dict(output_overrides or {})
        self.cold_start_ms = cold_start_ms
        self.fail = dict(fail or {})
        self.http_status = http_status
        self.polls_before_done = polls_before_done
        self.calls: List[Dict[str, Any]] = []
        self.jobs: Dict[str, Dict[str, Any]] = {}
        self._cold = cold_start_ms > 0
        self._n = 0
        self._lock = threading.Lock()
        # pc-run-fixes-8 worker model: ONE Runpod worker drains a FIFO queue; it sleeps after
        # idle_timeout_s without work and the next request pays a cold start (cold_s, in the
        # mock's own time scale; the reported server_load_s stays realistic). Status follows
        # the clock: IN_QUEUE until the job starts, IN_PROGRESS while it runs.
        self.worker_model = worker_model
        self.idle_timeout_s = idle_timeout_s
        self.cold_s = cold_s
        self.job_s = job_s
        self.clock = clock
        self.cold_starts = 0
        self._worker_free_at: Optional[float] = None
        #: the first N GET /status calls raise URLError (network blip; pc8 item 9)
        self.fail_polls = fail_polls
        # pc-run-fixes-10 scripted failures (SPEC_fixes10 K):
        #: the next N /run calls: the job IS accepted (and billed), then the answer is lost
        self.accept_then_drop = accept_then_drop
        #: /cancel answers HTTP 500 (the job stays on RunPod)
        self.cancel_fail = cancel_fail
        #: COMPLETED with a body that is not a WAV
        self.bad_audio = bad_audio
        #: {n: http_code}: the n-th /run (1-based) is refused with that HTTP code (definite, not billed)
        self.run_http_on = dict(run_http_on or {})
        #: GraphQL endpoint config (None → HTTP 403)
        self.idle_timeout_graphql = idle_timeout_graphql
        self.billing_form = billing_form
        self.billing_status = billing_status
        #: jobs stay IN_QUEUE until release() (for cancel tests)
        self.hold = hold
        self.health = {"completed": 0, "failed": 0, "retried": 0}
        self.cancels: List[str] = []
        self.runs = 0
        #: endpoints the GraphQL mock reports (every endpoint id seen in a /v2/<id>/ URL + these)
        self.endpoint_ids = set()

    def forget_jobs(self) -> None:
        """RunPod dropped its results (ttl / 30 min after completion): /status → 404."""
        with self._lock:
            self.jobs.clear()

    def release(self, n: Optional[int] = None) -> None:
        """hold=True: let n (all) held jobs complete on their next poll."""
        with self._lock:
            k = 0
            for job in self.jobs.values():
                if job.get("held") and (n is None or k < n):
                    job["held"] = False
                    k += 1

    def start_one(self) -> Optional[str]:
        """hold=True: the oldest held job goes IN_PROGRESS (stays until release)."""
        with self._lock:
            for jid, job in self.jobs.items():
                if job.get("held") and not job.get("running") and not job.get("cancelled"):
                    job["running"] = True
                    return jid
        return None

    def configure(self, settings: Dict[str, Any]) -> None:
        """Offline e2e only: ``runpod_fish_mock_job_s`` > 0 turns the one-worker model on with that
        many (real) seconds per request, so per-line progress can be watched in a browser."""
        try:
            job_s = float(settings.get("runpod_fish_mock_job_s") or 0)
        except (TypeError, ValueError):
            job_s = 0.0
        if job_s > 0 and not self.worker_model:
            self.worker_model = True
            self.job_s = job_s
            self.cold_s = float(settings.get("runpod_fish_mock_cold_s") or 0.5)
            self.idle_timeout_s = float(settings.get("runpod_fish_mock_idle_s") or 2.0)
        elif job_s > 0:
            self.job_s = job_s
        elif self.worker_model and getattr(self, "_configured", False):
            self.worker_model = False  # back to the instant mock
        if job_s > 0:
            self._configured = True

    def run_calls(self) -> int:
        return sum(1 for c in self.calls if c["url"].endswith("/run"))

    def _schedule(self, job: Dict[str, Any], cold_flag: bool) -> bool:
        """Place a job on the simulated worker; returns whether it starts cold."""
        now = self.clock()
        free = self._worker_free_at
        cold = free is None or now - free > self.idle_timeout_s
        start = now if (free is None or free < now) else free
        run_s = self.job_s + (self.cold_s if cold else 0.0)
        job["t_start"] = start
        job["t_end"] = start + run_s
        self._worker_free_at = job["t_end"]
        if cold:
            self.cold_starts += 1
        return cold

    def request(self, method, url, headers, body, timeout):
        with self._lock:
            return self._request(method, url, headers, body, timeout)

    def _request(self, method, url, headers, body, timeout):
        m_ep = re.search(r"/v2/([^/]+)/", url)
        if m_ep:
            self.endpoint_ids.add(m_ep.group(1))
        self.calls.append({"method": method, "url": url, "body": body,
                           "auth": bool(headers.get("Authorization"))})
        if "/status/" in url and self.fail_polls > 0:
            self.fail_polls -= 1
            raise urllib.error.URLError("mock network blip")
        if url.endswith("/graphql"):
            if self.idle_timeout_graphql is None:
                return 403, {"error": "mock: no GraphQL access"}
            return 200, {"data": {"myself": {"endpoints": [
                {"id": eid, "idleTimeout": self.idle_timeout_graphql, "workersMax": 1, "flashBootType": "FLASHBOOT"}
                for eid in sorted(self.endpoint_ids)]}}}
        if "/v1/billing/endpoints" in url:
            if self.billing_status >= 400:
                return self.billing_status, {"error": "mock billing HTTP %d" % self.billing_status}
            now = time.time()
            hours = [time.strftime("%Y-%m-%dT%H:00:00Z", time.gmtime(now - 3600 * k)) for k in (2, 1)]
            if self.billing_form == "list":
                return 200, [{"amount": 0.0123, "timeBilledMs": 23400, "time": hours[0]},
                             {"amount": 0.0200, "timeBilledMs": 38100, "time": hours[1]}]  # type: ignore[return-value]
            return 200, {"billingData": [{"cost": 0.0123, "startTime": hours[0], "endTime": hours[1]},
                                         {"cost": 0.0200, "startTime": hours[1], "endTime": hours[1]}]}
        if url.endswith("/health"):
            return 200, {"jobs": dict(self.health, inQueue=0, inProgress=0), "workers": {"idle": 1, "running": 0}}
        if url.endswith("/run"):
            self.runs += 1
            code = self.run_http_on.get(self.runs)
            if code:
                return code, {"error": "mock HTTP %d on /run" % code}
        if self.http_status:
            return self.http_status, {"error": "mock HTTP %d" % self.http_status}
        if url.endswith("/run"):
            self._n += 1
            jid = "mock-%d" % self._n
            inp = (body or {}).get("input") or {}
            text = str(inp.get("text") or "")
            exec_ms = int(400 + self.exec_ms_per_char * len(text))
            cold = self._cold
            if cold:
                exec_ms += self.cold_start_ms
                self._cold = False
            job_model: Dict[str, Any] = {}
            if self.worker_model:
                cold = self._schedule(job_model, cold)
                # calibrated worker: 2 s + 0.1 s/char of GPU, +60 s model load when cold
                exec_ms = int((2.0 + 0.1 * len(text)) * 1000 + (60000 if cold else 0))
            limit_ms = ((body or {}).get("policy") or {}).get("executionTimeout")
            job: Dict[str, Any] = {"id": jid, "polls": 0, "delayTime": 120, "executionTime": exec_ms}
            job.update(job_model)
            for needle, code in self.fail.items():
                if needle in text:
                    job["status"] = "FAILED"
                    job["error"] = "%s: mock failure" % code
                    job["output"] = {"error_code": code}
                    break
            else:
                if limit_ms and exec_ms > limit_ms:
                    job.update(status="TIMED_OUT", executionTime=int(limit_ms))
                else:
                    seed = int(inp.get("seed") or 0)
                    secs = 0.3 + 0.06 * len(re.sub(r"\[[^\]]*\]|<[^>]*>", "", text))
                    job["status"] = "COMPLETED"
                    job["output"] = {
                        "audio_base64": base64.b64encode(_wav_bytes(secs, seed=seed)).decode("ascii"),
                        "format": "wav", "sample_rate": 44100, "duration_sec": round(secs, 3), "seed_used": seed,
                        "gen_time_s": round(exec_ms / 1000.0, 3), "vram_peak_gb": 44.2, "cold_start": cold,
                        "server_load_s": (45.0 if self.worker_model else round(self.cold_start_ms / 1000.0, 1)) if cold else None,
                        "model": "fishaudio/drama-3", "worker_version": "mock",
                    }
            job.update(self.job_overrides)
            if self.output_overrides:
                job["output"] = dict(job.get("output") or {}, **self.output_overrides)
            if self.bad_audio and job.get("status") == "COMPLETED":
                job["output"]["audio_base64"] = base64.b64encode(b"<html>not a wav</html>").decode("ascii")
            if self.hold:
                job["held"] = True
            self.jobs[jid] = job
            if job.get("status") == "COMPLETED":
                self.health["completed"] += 1
            elif job.get("status") == "FAILED":
                self.health["failed"] += 1
            if self.accept_then_drop > 0:
                self.accept_then_drop -= 1
                raise TimeoutError("mock: /run accepted, response lost")
            return 200, {"id": jid, "status": "IN_QUEUE"}
        m = re.search(r"/status/([^/?]+)$", url)
        if m:
            job = self.jobs.get(m.group(1))
            if not job:
                return 404, {"error": "job not found"}
            job["polls"] += 1
            if job.get("cancelled"):
                return 200, {"id": job["id"], "status": "CANCELLED"}
            if job.get("held"):
                return 200, {"id": job["id"], "status": "IN_PROGRESS" if job.get("running") else "IN_QUEUE"}
            if "t_start" in job:
                now = self.clock()
                if now < job["t_start"]:
                    return 200, {"id": job["id"], "status": "IN_QUEUE"}
                if now < job["t_end"]:
                    return 200, {"id": job["id"], "status": "IN_PROGRESS"}
            elif job["polls"] < self.polls_before_done:
                return 200, {"id": job["id"], "status": "IN_PROGRESS"}
            out = {k: v for k, v in job.items() if k not in ("polls", "t_start", "t_end", "cancelled")}
            return 200, out
        if "/cancel/" in url:
            jid = url.rsplit("/", 1)[-1]
            if self.cancel_fail:
                return 500, {"error": "mock: cancel failed"}
            self.cancels.append(jid)
            job = self.jobs.get(jid)
            if job is not None and job.get("held") and not job.get("running"):
                job["cancelled"] = True
            if job is not None and "t_start" in job and self.clock() < job["t_start"]:
                job["cancelled"] = True  # still waiting in the queue: never runs, never billed
            return 200, {"status": "CANCELLED"}
        return 404, {"error": "unknown route"}


def transport_from_env():
    if runpod_guard.offline() or (os.environ.get("LOCALPLAYTTS_RUNPOD_TRANSPORT") or "").strip().lower() == "mock":
        return MockRunpodTransport()
    return UrllibTransport()


# --------------------------------------------------------------------------- spend ledger
class SpendLedger:
    """data/runpod_spend.json: money per generation job, per project, per day (Europe/Moscow)."""

    def __init__(self, path: Optional[Path]):
        self.path = Path(path) if path else None
        self._lock = threading.Lock()
        self._data: Dict[str, Any] = {"jobs": {}, "total_usd": 0.0}
        self.corrupt_path: Optional[Path] = None
        if self.path and self.path.is_file():
            try:
                loaded = json.loads(self.path.read_text(encoding="utf-8"))
                if not isinstance(loaded, dict):
                    raise ValueError("not an object")
                self._data.update(loaded)
            except (OSError, ValueError) as exc:
                # D5/R12: never silently start empty and overwrite the history on the first save
                stamp = time.strftime("%Y%m%d-%H%M%S")
                target = self.path.with_name("runpod_spend.corrupt-%s.json" % stamp)
                try:
                    self.path.replace(target)
                    self.corrupt_path = target
                except OSError:
                    pass
                import logging
                logging.getLogger("localplaytts").error(
                    "runpod_spend.json cannot be read (%s) — saved as %s, started a new one", exc, target.name)

    def job(self, job_id: str) -> Dict[str, Any]:
        return dict(self._data["jobs"].get(job_id) or {})

    def update(self, job_id: str, **fields: Any) -> Dict[str, Any]:
        with self._lock:
            entry = self._data["jobs"].setdefault(job_id, {"usd": 0.0, "gpu_s": 0.0, "requests": 0,
                                                           "created": utcnow_iso()})
            add_usd = float(fields.pop("add_usd", 0.0) or 0.0)
            add_gpu = float(fields.pop("add_gpu_s", 0.0) or 0.0)
            add_req = int(fields.pop("add_requests", 0) or 0)
            entry["usd"] = round(entry.get("usd", 0.0) + add_usd, 6)
            entry["gpu_s"] = round(entry.get("gpu_s", 0.0) + add_gpu, 3)
            entry["requests"] = entry.get("requests", 0) + add_req
            entry.update(fields)
            entry["updated"] = utcnow_iso()
            self._data["total_usd"] = round(float(self._data.get("total_usd", 0.0)) + add_usd, 6)
            self._save()
            return dict(entry)

    def summary(self, project_id: Optional[str] = None) -> Dict[str, Any]:
        jobs = self._data["jobs"]
        items = {k: v for k, v in jobs.items() if not project_id or v.get("project_id") == project_id}
        return {
            "total_usd": round(sum(float(v.get("usd", 0.0)) for v in items.values()), 6),
            "gpu_s": round(sum(float(v.get("gpu_s", 0.0)) for v in items.values()), 3),
            "requests": sum(int(v.get("requests", 0)) for v in items.values()),
            "jobs": items,
        }

    def _save(self) -> None:
        if not self.path:
            return
        atomic_write_json(self.path, json.dumps(self._data, ensure_ascii=False, indent=2).encode("utf-8"))


# --------------------------------------------------------------------------- backend
class RunpodFishTTS(TTSBackend):
    name = "runpod_fish"
    #: the queue hands over Drama 3 text (tts/fish_markup.py) instead of plain text + instruct
    markup_native = True

    def __init__(self, settings: Dict[str, Any], key_provider: Callable[[], Optional[str]] = lambda: None,
                 transport: Any = None, ledger: Optional[SpendLedger] = None,
                 sleep: Callable[[float], None] = time.sleep, clock: Callable[[], float] = time.time,
                 tickets: Optional[RunpodTickets] = None, endpoint_info_path: Optional[Path] = None):
        self.settings: Dict[str, Any] = {}
        #: pc-run-fixes-10: every /run is a persisted ticket (in-memory store when standalone)
        self.tickets = tickets if tickets is not None else RunpodTickets(None)
        self._halted = threading.Event()
        self._unhalt = threading.Event()
        #: D1: cached endpoint settings read from RunPod (idleTimeout …) — data/runpod_endpoint.json
        self.endpoint_info_path = Path(endpoint_info_path) if endpoint_info_path else None
        self.key_provider = key_provider
        self.transport = transport if transport is not None else transport_from_env()
        self.ledger = ledger or SpendLedger(None)
        self.sleep = sleep
        self.clock = clock
        self.log: Callable[[str, str], None] = lambda level, msg: None
        self._job: Optional[Dict[str, Any]] = None
        self._lock = threading.RLock()
        #: Runpod request ids sent and not finished yet -> reserved estimate (pc8 budget)
        self._inflight: Dict[str, float] = {}
        self.apply_settings(settings)

    # pc-run-fixes-8: warm state shared across instances of the process (see _WARM)
    @property
    def _warm_key(self) -> Tuple[str, int]:
        return (self.endpoint_id(), id(self.clock))

    @property
    def _last_activity(self) -> float:
        """When a request last finished on this endpoint (process-wide). Warm while
        last_activity + the *current* idleTimeout (GraphQL, else the setting)."""
        with _WARM_LOCK:
            return _WARM.get(self._warm_key, 0.0)

    def _touch_warm(self) -> None:
        with _WARM_LOCK:
            _WARM[self._warm_key] = max(self.clock(), _WARM.get(self._warm_key, 0.0))

    @property
    def _warm_until(self) -> float:
        act = self._last_activity
        return (act + self.idle_timeout_s()) if act else 0.0

    # ----- configuration
    def apply_settings(self, settings: Dict[str, Any]) -> None:
        self.settings = dict(settings or {})
        if isinstance(getattr(self, "transport", None), MockRunpodTransport):
            self.transport.configure(self.settings)
        self.refresh_job_limit()

    def refresh_job_limit(self) -> None:
        """A settings change of runpod_fish_job_limit_usd applies to the current job at once."""
        job = self._job
        if not job:
            return
        new_limit = self.limit
        if abs(float(job.get("limit") or 0.0) - new_limit) <= 1e-12:
            return
        job["limit"] = new_limit
        # raising the limit lets sending resume if it had stopped on the old cap
        if job.get("stopped") and (job.get("usd") or 0.0) + (job.get("reserved") or 0.0) < new_limit:
            job["stopped"] = False
        try:
            self.ledger.update(job["job_id"], limit_usd=new_limit)
        except Exception:  # noqa: BLE001
            pass

    def attach_log(self, sink: Callable[[str, str], None]) -> None:
        self.log = sink

    @property
    def price(self) -> float:
        return max(0.0, _num(self.settings, "runpod_fish_gpu_price_usd_per_s", 0.000525))

    @property
    def limit(self) -> float:
        return max(0.0, _num(self.settings, "runpod_fish_job_limit_usd", 1.0))

    def endpoint_id(self) -> str:
        return str(self.settings.get("runpod_fish_endpoint_id") or "").strip()

    def config_problem(self) -> Optional[str]:
        ep = self.endpoint_id()
        if not ep:
            return "RunPod: endpoint_id is not set (Settings → General → RunPod · Fish Audio Drama 3)"
        if not ENDPOINT_ID_RE.match(ep):
            return "RunPod: endpoint_id “%s” looks invalid (letters, digits, - and _)" % ep[:70]
        if not self.key_provider():
            return "RunPod: no API key (Settings → General → RunPod, or the RUNPOD_API_KEY environment variable)"
        return None

    # ----- job accounting (called by GenerationQueue)
    def begin_job(self, project_id: str, job_id: str) -> None:
        self._job = {"project_id": project_id, "job_id": job_id, "usd": 0.0, "gpu_s": 0.0, "requests": 0,
                     "limit": self.limit, "cold_starts": 0, "reserved": 0.0, "stopped": False,
                     "submitted": 0}
        self.ledger.update(job_id, project_id=project_id, limit_usd=self.limit, price_usd_per_s=self.price,
                           status="running")

    def end_job(self, job_id: str, status: str = "done") -> Dict[str, Any]:
        job = self._job if self._job and self._job["job_id"] == job_id else None
        extra = 0.0
        idle = self.idle_timeout_s()
        if job and job["requests"]:
            # The worker keeps running (billed) for idle_timeout after the last request
            # (D1: the endpoint's real idleTimeout, read from RunPod; else the setting, default 60).
            extra = idle * self.price
            job["usd"] += extra
            job["gpu_s"] += idle
        entry = self.ledger.update(job_id, add_usd=extra, add_gpu_s=(extra / self.price if self.price else 0.0),
                                   status=status, idle_tail_s=idle if extra else 0.0,
                                   idle_source=self.idle_source(),
                                   possibly_spent_usd=self.tickets.possibly_spent(gen_job_id=job_id))
        if job and job["requests"]:
            self.log("INFO", "RunPod: job %s — %d req., GPU %.1f s, ≈ $%.4f (limit $%g, $%.6f/s; idle %g s %s)"
                     % (job_id, job["requests"], job["gpu_s"], job["usd"], job["limit"], self.price, idle,
                        "according to RunPod" if self.idle_source() == "runpod" else "from settings"))
        self._job = None
        return entry

    # ----- D1: endpoint settings from RunPod (free GraphQL read), cached on disk
    def endpoint_info(self) -> Dict[str, Any]:
        p = self.endpoint_info_path
        if p and p.is_file():
            try:
                data = json.loads(p.read_text(encoding="utf-8"))
                if isinstance(data, dict) and data.get("endpoint_id") == self.endpoint_id():
                    return data
            except (OSError, ValueError):
                pass
        return {}

    def idle_source(self) -> str:
        return "runpod" if self.endpoint_info().get("idleTimeout") is not None else "setting"

    def idle_timeout_s(self) -> float:
        info = self.endpoint_info()
        if info.get("idleTimeout") is not None:
            try:
                return max(0.0, float(info["idleTimeout"]))
            except (TypeError, ValueError):
                pass
        return max(0.0, _num(self.settings, "runpod_fish_idle_timeout_s", 60))

    def ensure_endpoint_info(self, max_age_s: float = 3600) -> Dict[str, Any]:
        """Use the cached GraphQL idleTimeout when it is fresh; otherwise refresh (free read)."""
        info = self.endpoint_info()
        age = None
        fetched = parse_iso(info.get("fetched_at") if info else None)
        if fetched is not None:
            try:
                age = max(0.0, (utcnow() - fetched).total_seconds())
            except Exception:  # noqa: BLE001
                age = None
        if info.get("idleTimeout") is not None and (age is None or age < max_age_s):
            return info
        fresh = self.refresh_endpoint_info()
        return self.endpoint_info() if not fresh.get("error") else info

    def _aux_url(self, url: str) -> str:
        if runpod_guard.offline():
            # hard guard: tests / e2e answer GraphQL and billing from the mock at localhost
            base = runpod_guard.MOCK_API_BASE.rsplit("/v2", 1)[0]
            return base + ("/graphql" if "graphql" in url else "/rest" + url.split("rest.runpod.io", 1)[-1])
        return url

    def refresh_endpoint_info(self) -> Dict[str, Any]:
        """POST https://api.runpod.io/graphql (read-only, free): the endpoint's idleTimeout etc."""
        ep = self.endpoint_id()
        if not ep or not self.key_provider():
            return {"error": "no endpoint_id or key"}
        query = {"query": "query { myself { endpoints { id idleTimeout workersMax flashBootType } } }"}
        try:
            code, data = self.transport.request("POST", self._aux_url(GRAPHQL_URL), self._headers(), query, 30.0)
        except Exception as exc:  # noqa: BLE001
            return {"error": "RunPod GraphQL is unavailable: %s" % type(exc).__name__}
        if code >= 400:
            return {"error": "RunPod GraphQL: HTTP %d" % code}
        eps = (((data or {}).get("data") or {}).get("myself") or {}).get("endpoints") or []
        mine = next((e for e in eps if isinstance(e, dict) and e.get("id") == ep), None)
        if not mine:
            return {"error": "endpoint %s was not found in the account" % ep}
        info = {"endpoint_id": ep, "idleTimeout": mine.get("idleTimeout"), "workersMax": mine.get("workersMax"),
                "flashBootType": mine.get("flashBootType"), "fetched_at": utcnow_iso()}
        prev = self.endpoint_info()
        for k in ("health",):
            if k in prev:
                info[k] = prev[k]
        if self.endpoint_info_path:
            atomic_write_json(self.endpoint_info_path, info)
        return info

    def check_health(self) -> Optional[Dict[str, Any]]:
        """D5/R19: free GET /health after a job; a growing ``jobs.retried`` means RunPod re-ran a
        job by itself (a dead worker) — possibly billed twice; it goes to the journal."""
        try:
            data = self._call("GET", "health")
        except RunpodFishError:
            return None
        jobs = (data or {}).get("jobs") or {}
        info = self.endpoint_info() or {"endpoint_id": self.endpoint_id()}
        prev = info.get("health") or {}
        d_retried = int(jobs.get("retried") or 0) - int(prev.get("retried") or 0)
        d_failed = int(jobs.get("failed") or 0) - int(prev.get("failed") or 0)
        if prev and d_retried > 0:
            self.log("WARN", "RunPod restarted the job itself (retried +%d) — a double charge is possible" % d_retried)
        if prev and d_failed > 0:
            self.log("WARN", "RunPod: +%d failed jobs on the endpoint (failed)" % d_failed)
        info["health"] = {"retried": int(jobs.get("retried") or 0), "failed": int(jobs.get("failed") or 0),
                          "completed": int(jobs.get("completed") or 0), "at": utcnow_iso()}
        if self.endpoint_info_path:
            atomic_write_json(self.endpoint_info_path, info)
        return {"retried_delta": d_retried if prev else 0, "failed_delta": d_failed if prev else 0, **info["health"]}

    # ----- D3: RunPod billing (free GET), both answer shapes
    def fetch_billing(self, start_iso: str, end_iso: str) -> Dict[str, Any]:
        ep = self.endpoint_id()
        url = "%s?endpointId=%s&bucketSize=hour&startTime=%s&endTime=%s" % (BILLING_URL, ep, start_iso, end_iso)
        try:
            code, data = self.transport.request("GET", self._aux_url(url), self._headers(), None, 30.0)
        except Exception as exc:  # noqa: BLE001
            return {"error": "rest.runpod.io is unavailable: %s" % type(exc).__name__, "hours": []}
        if code in (401, 403):
            return {"error": "the key has no RunPod billing permission (HTTP %d)" % code, "hours": []}
        if code >= 400:
            return {"error": "RunPod billing: HTTP %d" % code, "hours": []}
        return {"error": None, "hours": parse_billing(data)}

    def job_spend(self) -> Dict[str, Any]:
        return dict(self._job or {})

    # ----- cost helpers
    def warm_usd(self, text: str) -> float:
        per_char = max(0.0, _num(self.settings, "runpod_fish_est_gpu_s_per_char", 0.1))
        return (2.0 + per_char * len(text)) * self.price

    def cold_usd(self) -> float:
        return (_num(self.settings, "runpod_fish_cold_start_s", 60)
                + _num(self.settings, "runpod_fish_boot_overhead_s", 45)) * self.price

    def is_warm(self) -> bool:
        """The worker is warm: it ran recently (shared across the process) or a request of ours
        is still in its queue (batched sending keeps it busy)."""
        return bool(self._inflight) or self.clock() <= self._warm_until

    def estimate_request_usd(self, text: str, warm: Optional[bool] = None) -> float:
        w = self.is_warm() if warm is None else warm
        return self.warm_usd(text) + (0.0 if w else self.cold_usd())

    def estimate_batch(self, texts: List[str]) -> Dict[str, Any]:
        """pc-run-fixes-8: ONE estimate for the price dialog and the job limit. Lines of a job
        are sent together (Runpod's queue keeps the worker busy): the first request may be
        cold, every other one is warm."""
        texts = [str(t) for t in texts]
        if not texts:
            return {"usd_total": 0.0, "cold_start": False, "each": []}
        # pc8 nit: the price (warm vs cold) must use the endpoint's real idleTimeout,
        # not a stale runpod_fish_idle_timeout_s left in settings (the PC had 5, the endpoint 60).
        self.ensure_endpoint_info()
        cold = not self.is_warm()
        each = [self.warm_usd(t) for t in texts]
        each[0] += self.cold_usd() if cold else 0.0
        return {"usd_total": round(sum(each), 4), "cold_start": cold, "each": each,
                "idle_timeout_s": self.idle_timeout_s(), "idle_source": self.idle_source()}

    def honest_next_usd(self, text: str) -> float:
        """Reserve for the next /run: recent settled median of this job, capped by the official estimate.

        The official warm estimate uses 0.1 s/char and is often several times the billed exec_ms;
        stopping on that figure alone burns the job limit long before the real spend catches up.
        """
        official = self.estimate_request_usd(text)
        job = self._job
        samples: List[float] = []
        if job is not None:
            try:
                for row in self.tickets.list(gen_job_id=job["job_id"]):
                    if (row.get("spend_state") == "settled" or row.get("status") in
                            ("applied", "raw_saved", "completed", "failed", "orphaned_applied")):
                        usd = float(row.get("usd") or 0.0)
                        if usd <= 0:
                            continue
                        if row.get("cold_start"):
                            # The next /run is warm — size it from the warm portion of a cold ticket.
                            gpu_s = float(row.get("gpu_s") or 0.0)
                            load_s = float(row.get("server_load_s") or 0.0)
                            if gpu_s >= 20 and gpu_s - load_s >= 20:
                                # billed exec often includes a ~60 s load, longer than server_load_s
                                load_s = max(load_s, gpu_s - 15.0)
                            usd = usd - load_s * self.price
                        if usd > 0:
                            samples.append(usd)
            except Exception:  # noqa: BLE001
                samples = []
        if samples:
            samples.sort()
            typ = samples[len(samples) // 2]
            # headroom for a slower line, but never above the official figure
            return min(official, max(typ * 2.0, typ + 0.0005))
        # No settled fact yet — use the official figure (also the est_usd of an
        # unknown /run, counted as possibly-spent). After the first ticket settles,
        # the median above replaces this inflated per-char estimate.
        return official

    # ----- synthesis (pc-run-fixes-10: every /run is a ticket — SPEC_fixes10 A)
    def generate(self, request: TTSRequest, dest: Path) -> TTSResult:
        problem = self.config_problem()
        if problem:
            raise RunpodFatalError(problem, code="CONFIG")
        dedupe = getattr(request, "dedupe_key", None)
        if dedupe:
            # A finished answer for exactly this request (piece cache / a preview whose HTTP
            # call was dropped) is used for free; a live one is waited for, never re-sent.
            reused = self._reuse(dedupe, request, dest)
            if reused is not None:
                return reused
        with self._lock:
            job = self._job or {"job_id": "adhoc", "project_id": None, "usd": 0.0, "gpu_s": 0.0, "requests": 0,
                                "limit": self.limit, "cold_starts": 0, "reserved": 0.0, "stopped": False,
                                "submitted": 0}
            if self._job is None:
                self._job = job
            job.setdefault("reserved", 0.0)
            self.refresh_job_limit()
            possibly = self.tickets.possibly_spent(gen_job_id=job["job_id"])
            # A previous /run may have set stopped on an inflated reserve; once reserved
            # is released and settled usd still fits, sending can resume.
            if job.get("stopped") and (job.get("usd") or 0.0) + (job.get("reserved") or 0.0) + possibly < job["limit"]:
                job["stopped"] = False
            if job.get("stopped"):
                raise RunpodSpendLimitError("The RunPod job spend limit is exhausted — the line was not sent",
                                            code="SPEND_LIMIT")
            # pc-run-fixes-8: the estimate is RESERVED before /run (requests of a job go out
            # together, so money already promised to queued requests counts against the limit)
            # pc-run-fixes-10 D4: requests with an unknown outcome count as «possibly spent».
            job["possibly_spent"] = possibly
            # Official per-char estimates can be 5–8× the settled exec_ms bill. Gate new /run on
            # settled fact + a fact-based reserve, not on that official figure alone.
            estimate = self.honest_next_usd(request.text)
            remaining = job["limit"] - job["usd"] - job["reserved"] - possibly
            if remaining <= 0 or estimate > remaining + 1e-9:
                job["stopped"] = True
                raise RunpodSpendLimitError(
                    "RunPod job spend limit: about $%.4f of $%g spent (another ≈ $%.4f still queued%s); the next "
                    "the line is estimated at ≈ $%.4f — not sending any more. Raise the limit in Settings → General → RunPod "
                    "or send the remainder as a separate job." % (
                        job["usd"], job["limit"], job["reserved"],
                        (", another ≈ $%.4f may have been charged" % possibly) if possibly > 0 else "", estimate),
                    code="SPEND_LIMIT")
            job["reserved"] += estimate
            job["submitted"] = job.get("submitted", 0) + 1
            token = "pending-%d-%s" % (job["submitted"], id(request))
            self._inflight[token] = estimate
            # executionTimeout from what the reservation leaves for this request
            budget_s = (remaining / self.price) if self.price > 0 else float("inf")
        try:
            payload = self._payload(request)
        except Exception:
            with self._lock:
                job["reserved"] = max(0.0, job["reserved"] - self._inflight.pop(token, estimate))
            raise
        exec_s = min(_num(self.settings, "runpod_fish_request_timeout_s", 600), budget_s)
        exec_s = max(MIN_EXECUTION_TIMEOUT_S, int(exec_s))
        ttl_s = 3600
        body = {"input": payload, "policy": {"executionTimeout": int(exec_s * 1000), "ttl": ttl_s * 1000}}
        ctx = dict(getattr(request, "ticket_ctx", None) or {})
        with _DEDUPE_LOCK:
            # two threads with the SAME request (identical text, voice, seed): only one is sent,
            # the other waits for its answer (checked and created atomically in this process)
            if dedupe and any(r["status"] in ACTIVE_TICKETS + ("submitting",)
                              for r in self.tickets.by_dedupe(dedupe)):
                ticket = None
            else:
                ticket = self._create_ticket(ctx, job, dedupe, payload, request, estimate, exec_s, ttl_s)
        if ticket is None:
            with self._lock:
                job["reserved"] = max(0.0, job["reserved"] - self._inflight.pop(token, estimate))
                job["submitted"] = max(0, job.get("submitted", 1) - 1)
            reused = self._reuse(dedupe, request, dest)
            if reused is not None:
                return reused
            return self.generate(request, dest)
        tid = ticket["id"]
        self.tickets.own(tid)
        try:
            return self._finish(tid, job, body, exec_s, token, estimate, request, dest)
        finally:
            # owned until the answer is decoded and applied — the poller never races the waiter
            self.tickets.disown(tid)

    def _create_ticket(self, ctx, job, dedupe, payload, request, estimate, exec_s, ttl_s):
        return self.tickets.create(
            kind=ctx.get("kind") or ("preview" if str(job["job_id"]).startswith("preview-") else "line"),
            gen_job_id=job["job_id"], project_id=ctx.get("project_id") or job.get("project_id"),
            line_id=ctx.get("line_id"), piece_index=ctx.get("piece_index"), piece_total=ctx.get("piece_total"),
            attempt=int(ctx.get("attempt") or 1), endpoint_id=self.endpoint_id(),
            text_sha1=hashlib.sha1(request.text.encode("utf-8")).hexdigest(), line_sha1=ctx.get("line_sha1"),
            dedupe_key=dedupe, seed=payload.get("seed"), sample_rate=int(request.sample_rate or 24000),
            est_usd=round(estimate, 6),
            deadline_ts=time.time() + ttl_s + exec_s + _num(self.settings, "runpod_fish_expire_extra_s", 1800),
            meta={k: v for k, v in ctx.items() if k not in ("kind",)})

    def _finish(self, tid, job, body, exec_s, token, estimate, request, dest) -> TTSResult:
        try:
            status = self._submit_and_wait(tid, body, exec_s, token)
        finally:
            with self._lock:
                job["reserved"] = max(0.0, job["reserved"] - self._inflight.pop(token, estimate))
        ticket = self.tickets.get(tid)
        if status.get("status") == "CANCELLED" and job.get("stopped"):
            raise RunpodSpendLimitError("RunPod job spend limit — the request was cancelled from the RunPod queue (/cancel), "
                                        "not billed", code="SPEND_LIMIT")
        gpu_s = float(ticket.get("gpu_s") or 0.0)
        usd = float(ticket.get("usd") or 0.0)
        cold = bool(ticket.get("cold_start"))
        out = status.get("output") if isinstance(status.get("output"), dict) else {}
        with self._lock:
            job["usd"] += usd
            job["gpu_s"] += gpu_s
            job["requests"] += 1
            if cold:
                job["cold_starts"] += 1
            if job.get("stopped") and job["usd"] + job["reserved"] < job["limit"]:
                job["stopped"] = False
            over = job["usd"] + job["reserved"] > job["limit"] + 1e-9
        self._touch_warm()
        if over:
            # more was spent than reserved (e.g. an unexpected cold start): nothing new goes out
            # and requests still waiting in Runpod's queue are taken back
            self.stop_and_cancel()
        self.log("INFO", "RunPod: %s, GPU %.1f s × $%.6f = $%.4f; job ≈ $%.4f of $%g%s [ticket %s, price: %s]"
                 % (status.get("id", "?"), gpu_s, self.price, usd, job["usd"], job["limit"],
                    " (cold start %s s)" % out.get("server_load_s") if cold else "", tid[:8],
                    "worker data" if ticket.get("usd_source") == "worker" else "estimate"))
        st = status.get("status")
        if st == "TIMED_OUT" and exec_s < _num(self.settings, "runpod_fish_request_timeout_s", 600):
            raise RunpodSpendLimitError(
                "RunPod: the job was stopped after %d s — that is the GPU time the remaining limit will pay for "
                "($%.4f of $%g spent). Raise the limit or shorten the line." % (exec_s, job["usd"], job["limit"]),
                code="SPEND_LIMIT")
        if st != "COMPLETED":
            raise self._failure(status)
        return self._result_from_ticket(tid, request, dest, status)

    def _result_from_ticket(self, tid: str, request: TTSRequest, dest: Path,
                            status: Optional[Dict[str, Any]] = None, reused: bool = False) -> TTSResult:
        """Decode the SAVED raw answer (never the in-memory one) → dest; ticket → applied."""
        ticket = self.tickets.get(tid)
        wav_path = Path(ticket["raw_path"]) if ticket.get("raw_path") else None
        if wav_path is None or not wav_path.is_file():
            err = ticket.get("error") or "RunPod: the response has no audio"
            raise RunpodFishError(err if err.startswith(("Runpod", "RunPod")) else "RunPod: " + err,
                                  code="NO_AUDIO" if "no audio" in err else "BAD_AUDIO")
        try:
            rate = self._write_resampled(wav_path.read_bytes(), Path(dest), int(request.sample_rate or 24000))
        except RunpodFishError as exc:
            # A3/A4: the raw answer stays on disk; “Reprocess” decodes it without paying
            self.tickets.update(tid, error="processing error: %s" % exc)
            raise RunpodFishError("%s — the RunPod reply was saved (ticket %s); “Reprocess” is free"
                                  % (exc, tid[:8]), code=exc.code)
        if not reused:
            self.tickets.claim(tid, ("raw_saved",), "applied", take_path=str(dest), error=None)
        out = {}
        if status is None:
            raw = self.tickets.raw_json_path(tid)
            try:
                status = json.loads(raw.read_text(encoding="utf-8")) if raw and raw.is_file() else {}
            except ValueError:
                status = {}
        out = status.get("output") if isinstance(status.get("output"), dict) else {}
        from localplaytts.audio.wavutil import duration_ms
        usd = 0.0 if reused else float(ticket.get("usd") or 0.0)
        gpu_s = 0.0 if reused else float(ticket.get("gpu_s") or 0.0)
        return TTSResult(
            path=Path(dest), duration_ms=duration_ms(dest), sample_rate=rate, backend=self.name,
            meta={"seed": out.get("seed_used", request.seed), "runpod_job": ticket.get("remote_id"),
                  "ticket_id": tid, "reused": reused,
                  "gpu_s": round(gpu_s, 3), "usd": round(usd, 6), "cold_start": bool(ticket.get("cold_start")) and not reused,
                  "vram_peak_gb": out.get("vram_peak_gb"), "gen_time_s": out.get("gen_time_s")},
        )

    def _reuse(self, dedupe: str, request: TTSRequest, dest: Path) -> Optional[TTSResult]:
        rows = self.tickets.by_dedupe(dedupe)
        for row in rows if getattr(request, "reuse_done", True) else []:
            if row["status"] in ("raw_saved", "applied", "orphaned_applied") and row.get("raw_path") \
                    and Path(row["raw_path"]).is_file() and not row.get("error"):
                self.log("INFO", "RunPod: the reply for ticket %s is already on disk — using it without billing" % row["id"][:8])
                return self._result_from_ticket(row["id"], request, dest, reused=True)
        for row in rows:
            if row["status"] in ACTIVE_TICKETS or row["status"] == "submitting":
                # the same request is already on Runpod (e.g. a preview whose HTTP call dropped):
                # wait for its answer instead of paying again
                self.log("INFO", "RunPod: the same request is already in the RunPod queue (ticket %s) — waiting for it" % row["id"][:8])
                end = self.clock() + max(30.0, _num(self.settings, "runpod_fish_max_wait_s", 1500))
                while self.clock() < end:
                    cur = self.tickets.get(row["id"])
                    if cur["status"] in ("raw_saved", "applied", "orphaned_applied") and cur.get("raw_path"):
                        return self._result_from_ticket(cur["id"], request, dest, reused=cur["status"] != "raw_saved")
                    if cur["status"] in ACTIVE_TICKETS and not self.tickets.owned_by_someone(cur["id"]):
                        self.tickets.own(cur["id"])
                        try:
                            status = self._wait(cur["id"], cur["remote_id"], {"status": "IN_QUEUE"},
                                                _num(self.settings, "runpod_fish_request_timeout_s", 600))
                        finally:
                            self.tickets.disown(cur["id"])
                        if status.get("status") != "COMPLETED":
                            raise self._failure(status)
                        return self._result_from_ticket(cur["id"], request, dest, status)
                    if cur["status"] not in ACTIVE_TICKETS + ("submitting",):
                        break
                    self.sleep(max(0.05, _num(self.settings, "runpod_fish_poll_s", 2.0)))
        return None

    def _submit_and_wait(self, tid: str, body: Dict[str, Any], exec_s: float, token: Optional[str]) -> Dict[str, Any]:
        run_timeout = max(1.0, _num(self.settings, "runpod_fish_run_timeout_s", 60))
        self._halt_point()
        try:
            code, data = self.transport.request("POST", self._url("run"), self._headers(), body, run_timeout)
        except runpod_guard.RunpodBlockedError as exc:
            self.tickets.update(tid, status="rejected", error=str(exc)[:300])
            raise RunpodFatalError(str(exc), code="OFFLINE")
        except Exception as exc:  # noqa: BLE001 — the answer to /run is lost: RunPod MAY have taken the job
            if _never_sent(exc):
                # DNS failure / connection refused: the request never left — nothing to pay for
                self.tickets.update(tid, status="rejected", error="%s: %s" % (type(exc).__name__, str(exc)[:200]))
                raise RunpodFishError("RunPod is unavailable: %s (the request was not sent)" % type(exc).__name__, code="NETWORK")
            self.tickets.update(tid, status="submit_unknown", spend_state="possible",
                                error="%s: %s" % (type(exc).__name__, str(exc)[:200]))
            self._note_possible(tid)
            raise RunpodFishError(MSG_SUBMIT_UNKNOWN, code="SUBMIT_UNKNOWN")
        try:
            data = self._check_http(code, data, "run")
        except RunpodFishError as exc:
            self.tickets.update(tid, status="rejected", error=str(exc)[:300])  # definite refusal: not billed
            raise
        job_id = data.get("id")
        if not job_id:
            self.tickets.update(tid, status="submit_unknown", spend_state="possible", error="/run with no id")
            self._note_possible(tid)
            raise RunpodFishError("RunPod: /run did not return a job id — " + MSG_SUBMIT_UNKNOWN, code="NO_ID")
        # A2: the remote id and «submitted» in ONE update, before the first poll
        self.tickets.claim(tid, ("submitting",), "submitted", remote_id=str(job_id), submitted_at=utcnow_iso())
        self._charge_inter_request_idle()
        if token is not None:
            with self._lock:
                if token in self._inflight:
                    self._inflight[job_id] = self._inflight.pop(token)
                    token_now = job_id
                else:
                    token_now = None
        try:
            return self._wait(tid, str(job_id), data, exec_s)
        finally:
            if token is not None and token_now:
                with self._lock:
                    # hand the reservation back under the original token for generate()'s release
                    if job_id in self._inflight:
                        self._inflight[token] = self._inflight.pop(job_id)

    def _wait(self, tid: str, job_id: str, started: Dict[str, Any], exec_s: float) -> Dict[str, Any]:
        """Poll /status (free) until a terminal answer. Network errors never fail the ticket."""
        _state("runpod_queue")
        poll = max(0.05, _num(self.settings, "runpod_fish_poll_s", 2.0))
        max_wait = max(exec_s, _num(self.settings, "runpod_fish_max_wait_s", 1500))
        deadline = self.clock() + max_wait
        status = dict(started or {})
        status.setdefault("id", job_id)
        seen = None
        net_since: Optional[float] = None
        while status.get("status") not in TERMINAL:
            self._halt_point()
            st = status.get("status")
            if st != seen:
                seen = st
                if st == "IN_PROGRESS":
                    _state("synth")
                if st in ("IN_QUEUE", "IN_PROGRESS"):
                    self.tickets.claim(tid, ("submitted", "in_queue", "in_progress"),
                                       "in_queue" if st == "IN_QUEUE" else "in_progress", last_poll_at=utcnow_iso())
            if self.clock() > deadline:
                # R5: a request stuck in Runpod's queue is taken back; a failed /cancel leaves
                # the ticket with the poller (cancel_failed) — its result is still saved later
                try:
                    self._call("POST", "cancel/%s" % job_id)
                    self.tickets.claim(tid, ACTIVE_TICKETS, "cancelling")
                except RunpodFishError as exc:
                    self.tickets.claim(tid, ACTIVE_TICKETS, "cancel_failed", error=str(exc)[:300])
                raise RunpodFishError("RunPod: job %s did not finish in %.0f s (cancelled)" % (job_id, max_wait),
                                      code="WAIT_TIMEOUT")
            cur = self.tickets.get(tid)
            if cur.get("deadline_ts") and time.time() > float(cur["deadline_ts"]):
                self._expire(tid)
                raise RunpodFishError(MSG_EXPIRED, code="EXPIRED")
            self.sleep(poll)
            # user cancel or /cancel already applied: stop polling this ticket
            if cur.get("status") in ("cancelling", "cancelled", "rejected", "expired"):
                status = {"id": job_id, "status": "CANCELLED" if cur["status"] in ("cancelling", "cancelled") else cur["status"].upper()}
                return self.settle(tid, status) if status["status"] in TERMINAL else status
            try:
                status = self._call("GET", "status/%s" % job_id)
            except RunpodFatalError as exc:
                # 401/403: terminal, do not poll until TTL
                self.tickets.claim(tid, ACTIVE_TICKETS + ("submitting",), "rejected",
                                   error=str(exc)[:300], completed_at=utcnow_iso(), spend_state="none")
                raise
            except RunpodFishError as exc:
                if exc.code == "RATE_LIMIT" or exc.code == "HTTP_429":
                    self.tickets.bump_poll_error(tid, str(exc))
                    self.sleep(min(15.0, max(poll, 1.0) * (1 + int(cur.get("poll_errors") or 0))))
                    status = {"status": "IN_QUEUE" if cur["status"] in ("submitted", "in_queue") else "IN_PROGRESS",
                              "id": job_id}
                    continue
                if exc.code == "NETWORK":
                    # A3: not a ticket failure — count it and keep asking (polling is free)
                    self.tickets.bump_poll_error(tid, str(exc))
                    if net_since is None:
                        net_since = self.clock()
                    _state("runpod_wait_net")
                    self.log("WARN", "RunPod: polling %s failed (%s) — retry %d (waiting for a RunPod reply, no connection for %.0f s)"
                             % (job_id, exc, int(cur.get("poll_errors") or 0) + 1, self.clock() - net_since))
                    seen = None
                    status = {"status": "IN_QUEUE" if cur["status"] in ("submitted", "in_queue") else "IN_PROGRESS",
                              "id": job_id}
                    continue
                if exc.code == "HTTP_404":
                    self._expire(tid)
                    raise RunpodFishError(MSG_EXPIRED, code="EXPIRED")
                raise
            net_since = None
            status.setdefault("id", job_id)
        return self.settle(tid, status)

    # ----- money from the provider's answer (shared with the poller)
    def billed_gpu_s(self, exec_ms: float, delay_ms: float, cold: bool, server_load_s: Optional[float]) -> Tuple[float, str]:
        """GPU seconds RunPod bills for one request + where the number comes from (D2).

        executionTime is billed; on a COLD worker the container boot + model load happen before
        the job starts (the worker loads the model before serverless.start) — that time is in
        the first request's delayTime (and ≥ the worker's server_load_s). The configured
        constant is only a fallback when the worker reported neither."""
        gpu_s = max(0.0, float(exec_ms or 0) / 1000.0)
        if not cold:
            return gpu_s, "worker"
        boot = max(float(delay_ms or 0) / 1000.0, float(server_load_s or 0.0))
        if boot >= 1.0:
            return gpu_s + boot, "worker"
        return gpu_s + max(0.0, _num(self.settings, "runpod_fish_boot_overhead_s", 45)), "estimate"

    def settle(self, tid: str, status: Dict[str, Any]) -> Dict[str, Any]:
        """A terminal /status answer → spend recorded ONCE (atomic claim), raw saved BEFORE any
        decoding (tmp → fsync → rename), ticket ``raw_saved`` (COMPLETED) or failed/…"""
        st = str(status.get("status") or "")
        target = {"COMPLETED": "completed", "FAILED": "failed", "TIMED_OUT": "timed_out",
                  "CANCELLED": "cancelled", "REJECTED": "rejected"}.get(st)
        if target is None:
            return status
        out = status.get("output") if isinstance(status.get("output"), dict) else {}
        exec_ms = float(status.get("executionTime") or 0)
        delay_ms = float(status.get("delayTime") or 0)
        cold = bool(out.get("cold_start"))
        server_load = out.get("server_load_s")
        gpu_s, source = self.billed_gpu_s(exec_ms, delay_ms, cold, server_load)
        if st == "CANCELLED" and exec_ms <= 0:
            gpu_s, source = 0.0, "worker"   # taken back from the queue: never ran, not billed
        usd = round(gpu_s * self.price, 6)
        err = None if st == "COMPLETED" else (str(status.get("error") or st)[:300])
        ticket = self.tickets.get(tid)
        won = self.tickets.claim(tid, ACTIVE_TICKETS + ("submitting", "expired"), target, completed_at=utcnow_iso(),
                                 exec_ms=int(exec_ms), delay_ms=int(delay_ms), cold_start=cold,
                                 server_load_s=server_load, gpu_s=round(gpu_s, 3), usd=usd, usd_source=source,
                                 error=err, spend_state="settled", last_poll_at=utcnow_iso())
        if not won:
            return status
        if gpu_s > 0 or st != "CANCELLED":
            self.ledger.update(ticket.get("gen_job_id") or "adhoc", project_id=ticket.get("project_id"),
                               add_usd=usd, add_gpu_s=gpu_s, add_requests=1)
        self._mark_worker_idle(ticket.get("gen_job_id") or "adhoc")
        if ticket.get("status") == "expired":
            self._note_possible(tid)  # an expired one came back after all: no longer «possibly»
        if st == "COMPLETED":
            raw_json = self.tickets.raw_json_path(tid)
            atomic_write_json(raw_json, status)
            wav_path = self.tickets.raw_wav_path(tid)
            error = None
            b64 = out.get("audio_base64")
            if not b64:
                error = "RunPod: the response has no audio"
            else:
                try:
                    atomic_write_chunks(wav_path, [base64.b64decode(b64, validate=False)])
                except (ValueError, TypeError):
                    error = "RunPod: audio in the response is damaged"
            self.tickets.claim(tid, ("completed",), "raw_saved", raw_path=str(wav_path) if not error else None,
                               error=error)
        return status

    def _expire(self, tid: str) -> None:
        if self.tickets.claim(tid, ACTIVE_TICKETS + ("submitting",), "expired", spend_state="possible",
                              error="RunPod no longer returns the result", completed_at=utcnow_iso()):
            self._note_possible(tid)

    def _note_possible(self, tid: str) -> None:
        """D4: the ledger shows «possibly spent» of the ticket's job (counted in the limit)."""
        try:
            t = self.tickets.get(tid)
            job_id = t.get("gen_job_id") or "adhoc"
            self.ledger.update(job_id, project_id=t.get("project_id"),
                               possibly_spent_usd=self.tickets.possibly_spent(gen_job_id=job_id))
            if t["status"] in UNKNOWN_TICKETS:
                self.log("WARN", "RunPod: ticket %s — %s; ≈ $%.4f counted as “may have been charged”"
                         % (tid[:8], MSG_EXPIRED if t["status"] == "expired" else MSG_SUBMIT_UNKNOWN,
                            float(t.get("est_usd") or 0)))
        except Exception:  # noqa: BLE001
            pass

    def _live_runpod_count(self, gen_job_id: str) -> int:
        try:
            return len(self.tickets.list(("submitted", "in_queue", "in_progress", "submitting"),
                                         gen_job_id=gen_job_id))
        except Exception:  # noqa: BLE001
            return 0

    def _mark_worker_idle(self, gen_job_id: str) -> None:
        """After a ticket settles: if nothing else is in flight, the worker starts an idle stretch."""
        job = self._job
        if job is None or job.get("job_id") != gen_job_id:
            return
        if self._live_runpod_count(gen_job_id) > 0:
            job["worker_idle_since"] = None
            return
        job["worker_idle_since"] = self.clock()

    def _charge_inter_request_idle(self) -> None:
        """On the next /run: if the worker was idle since the last settle, add that billed gap.

        Prefetch aims to keep this near zero; the idle tail at end_job is separate.
        """
        job = self._job
        if job is None:
            return
        since = job.get("worker_idle_since")
        job["worker_idle_since"] = None
        if not since:
            return
        gap = max(0.0, self.clock() - float(since))
        cap = self.idle_timeout_s()
        gap = min(gap, cap) if cap else gap
        if gap < 0.05:
            return
        extra = gap * self.price
        job["usd"] = float(job.get("usd") or 0.0) + extra
        job["gpu_s"] = float(job.get("gpu_s") or 0.0) + gap
        job["idle_gaps_s"] = float(job.get("idle_gaps_s") or 0.0) + gap
        try:
            self.ledger.update(job["job_id"], add_usd=extra, add_gpu_s=gap)
        except Exception:  # noqa: BLE001
            pass

    def reprocess(self, tid: str, dest: Path, sample_rate: int = 24000) -> TTSResult:
        """“Reprocess”: decode the saved raw answer again — no network, no money."""
        t = self.tickets.get(tid)
        if t["status"] not in ("raw_saved", "applied", "orphaned_applied"):
            raise RunpodFishError("ticket %s: no raw reply (status %s)" % (tid[:8], t["status"]), code="NO_RAW")
        self.tickets.update(tid, error=None)
        req = TTSRequest(text="", seed=t.get("seed"), sample_rate=sample_rate)
        return self._result_from_ticket(tid, req, dest, reused=t["status"] != "raw_saved")

    def cancel_tickets(self, gen_job_id: str) -> Dict[str, int]:
        """C: user “Cancel” → /cancel every request of the job still WAITING in Runpod's queue
        (in_progress ones are left alone: the GPU already works, their result is kept)."""
        n_ok = n_fail = 0
        for t in self.tickets.list(("submitted", "in_queue"), gen_job_id=gen_job_id):
            try:
                self._call("POST", "cancel/%s" % t["remote_id"])
                if self.tickets.claim(t["id"], ("submitted", "in_queue"), "cancelling"):
                    n_ok += 1
            except RunpodFishError as exc:
                self.tickets.claim(t["id"], ("submitted", "in_queue"), "cancel_failed", error=str(exc)[:300])
                n_fail += 1
        if n_ok or n_fail:
            self.log("WARN", "RunPod: cancel — cancelled from the RunPod queue: %d%s" % (
                n_ok, (", /cancel failed: %d (the result will be kept if it arrives)" % n_fail) if n_fail else ""))
        return {"cancelled": n_ok, "cancel_failed": n_fail}

    def _payload(self, request: TTSRequest) -> Dict[str, Any]:
        payload: Dict[str, Any] = {"text": request.text, "format": "wav"}
        if request.seed is not None:
            payload["seed"] = int(request.seed) & 0x7FFFFFFF
        temp = request.temperature if request.temperature is not None else self.settings.get("runpod_fish_temperature")
        top_p = request.top_p if request.top_p is not None else self.settings.get("runpod_fish_top_p")
        if temp is not None:
            payload["temperature"] = min(1.0, max(0.1, float(temp)))
        if top_p is not None:
            payload["top_p"] = min(1.0, max(0.1, float(top_p)))
        mnt = self.settings.get("runpod_fish_max_new_tokens")
        if mnt not in (None, ""):
            payload["max_new_tokens"] = int(mnt)
        ref = request.reference_audio
        if ref:
            ref = Path(ref)
            transcript = (request.reference_transcript or "").strip()
            if not ref.is_file():
                raise RunpodFishError("RunPod: voice reference file not found: %s" % ref.name, code="NO_REFERENCE")
            if not transcript:
                raise RunpodFishError("RunPod/Drama 3: a voice clone needs a transcript of the reference "
                                      "(character card → “Reference text”)", code="NO_TRANSCRIPT")
            payload["reference_audio"] = [base64.b64encode(ref.read_bytes()).decode("ascii")]
            payload["reference_text"] = [transcript]
        return payload

    def _headers(self) -> Dict[str, str]:
        return {"Authorization": "Bearer %s" % (self.key_provider() or ""), "Content-Type": "application/json"}

    def _url(self, path: str) -> str:
        base = str(self.settings.get("runpod_fish_api_base") or "https://api.runpod.ai/v2").rstrip("/")
        if runpod_guard.offline():
            base = runpod_guard.MOCK_API_BASE  # hard guard: tests/e2e never address api.runpod.ai
        return "%s/%s/%s" % (base, self.endpoint_id(), path.lstrip("/"))

    def _call(self, method: str, path: str, body: Optional[Dict[str, Any]] = None, timeout: float = 30.0):
        try:
            code, data = self.transport.request(method, self._url(path), self._headers(), body, timeout)
        except runpod_guard.RunpodBlockedError as exc:
            raise RunpodFatalError(str(exc), code="OFFLINE")
        except Exception as exc:  # noqa: BLE001 - network errors of any kind
            raise RunpodFishError("RunPod is unavailable: %s" % type(exc).__name__, code="NETWORK")
        return self._check_http(code, data, path)

    def _check_http(self, code: int, data: Any, path: str) -> Dict[str, Any]:
        if code in (401, 403):
            raise RunpodFatalError("RunPod rejected the API key (HTTP %d) — check the key" % code, code="AUTH")
        if code == 404 and path == "run":
            raise RunpodFatalError("RunPod: endpoint “%s” was not found (HTTP 404)" % self.endpoint_id(), code="ENDPOINT")
        if code == 429:
            raise RunpodFishError("RunPod: too many requests (HTTP 429), try again later", code="RATE_LIMIT")
        if code >= 400:
            raise RunpodFishError("Runpod HTTP %d: %s" % (code, str((data or {}).get("error") or "")[:200]),
                                  code="HTTP_%d" % code)
        return data or {}

    def halt(self) -> None:
        """Test hook: simulate the API process dying — every waiter freezes where it is (no
        writes, no network) until ``unhalt``; the tickets stay as a crash would leave them."""
        self._halted.set()

    def unhalt(self) -> None:
        self._unhalt.set()

    def _halt_point(self) -> None:
        if self._halted.is_set():
            self._unhalt.wait()
            raise RunpodFishError("RunPod: the process was stopped", code="HALTED")

    def _remote_still_queued(self, rid: str) -> bool:
        """True only when the request has not started on the GPU (IN_QUEUE / submitted).
        In-flight (IN_PROGRESS) requests must finish and be kept — do not /cancel them."""
        for t in self.tickets.list(("in_progress",)):
            if t.get("remote_id") == rid:
                return False
        for t in self.tickets.list(("submitted", "in_queue")):
            if t.get("remote_id") == rid:
                return True
        try:
            st = (self._call("GET", "status/%s" % rid) or {}).get("status")
        except RunpodFishError:
            return False  # unknown: do not risk cancelling a running job
        return st in ("IN_QUEUE",)

    def stop_and_cancel(self) -> int:
        """Stop sending for the current job and /cancel only requests still waiting in
        Runpod's queue. Requests already IN_PROGRESS finish; their result is kept."""
        with self._lock:
            if self._job is not None:
                self._job["stopped"] = True
            ids = [k for k in self._inflight if not k.startswith("pending-")]
        n = 0
        for rid in ids:
            if not self._remote_still_queued(rid):
                continue
            try:
                self._call("POST", "cancel/%s" % rid)
                n += 1
            except RunpodFishError as exc:
                for t in self.tickets.list(ACTIVE_TICKETS):
                    if t.get("remote_id") == rid:
                        self.tickets.claim(t["id"], ACTIVE_TICKETS, "cancel_failed", error=str(exc)[:300])
        if n:
            self.log("WARN", "RunPod: limit — requests cancelled from the RunPod queue: %d" % n)
        return n

    def _failure(self, status: Dict[str, Any]) -> RunpodFishError:
        st = status.get("status")
        if st == "TIMED_OUT":
            return RunpodFishError("RunPod: the line did not finish within runpod_fish_request_timeout_s", code="TIMED_OUT")
        if st == "CANCELLED":
            return RunpodFishError("RunPod: the job was cancelled", code="CANCELLED")
        err = str(status.get("error") or "")
        out = status.get("output") if isinstance(status.get("output"), dict) else {}
        code = str(out.get("error_code") or err.split(":", 1)[0].strip() or "FAILED")
        detail = err.split(":", 1)[1].strip() if ":" in err else err
        text, fatal = WORKER_ERRORS.get(code, ("the worker returned an error", False))
        msg = "Runpod/Drama 3: %s [%s]%s" % (text, code, (": " + detail[:240]) if detail else "")
        return (RunpodFatalError if fatal else RunpodFishError)(msg, code=code)

    @staticmethod
    def _write_resampled(wav: bytes, dest: Path, rate: int) -> int:
        """Write the 44.1 kHz worker WAV as mono PCM16 at the project rate (24 kHz by default).

        In-process (stdlib audioop.ratecv, C speed): no ffmpeg subprocess per line — that hung
        under memory pressure on the box and costs a fork per utterance.
        """
        dest.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "in.wav"
            src.write_bytes(wav)
            try:
                samples, src_rate = read_pcm16_mono(src)
            except Exception as exc:  # noqa: BLE001
                raise RunpodFishError("RunPod: the response is not WAV (%s)" % type(exc).__name__, code="BAD_AUDIO")
        if src_rate != rate and samples:
            samples = _resample(samples, src_rate, rate)
            src_rate = rate
        write_pcm16_mono(dest, samples, src_rate)
        return src_rate


def build_runpod_backend(settings: Dict[str, Any], layout=None, key_provider=None, transport=None,
                         tickets: Optional[RunpodTickets] = None) -> RunpodFishTTS:
    ledger = SpendLedger(layout.runpod_spend_path if layout is not None else None)
    if tickets is None and layout is not None:
        tickets = RunpodTickets(layout.runpod_requests_db, layout.runpod_results_dir)
    return RunpodFishTTS(settings, key_provider=key_provider or (lambda: None), transport=transport, ledger=ledger,
                         tickets=tickets,
                         endpoint_info_path=layout.runpod_endpoint_path if layout is not None else None)


def parse_billing(data: Any) -> List[Dict[str, Any]]:
    """RunPod billing answers come as ``[{amount, timeBilledMs, time}]`` or
    ``{billingData: [{cost, startTime, endTime}]}`` — both → ``[{time, usd, billed_ms}]``."""
    rows = data
    if isinstance(data, dict):
        rows = data.get("billingData") or data.get("data") or []
    out: List[Dict[str, Any]] = []
    for r in rows if isinstance(rows, list) else []:
        if not isinstance(r, dict):
            continue
        usd = r.get("amount", r.get("cost"))
        t = r.get("time") or r.get("startTime")
        try:
            usd = float(usd or 0)
        except (TypeError, ValueError):
            continue
        out.append({"time": str(t or ""), "usd": round(usd, 6), "billed_ms": r.get("timeBilledMs")})
    return out


class RunpodPoller:
    """A3/A5: ONE background thread per process asks /status for every live ticket nobody in
    this process waits on (after an API restart: all of them; after a line gave up waiting;
    cancel_failed ones), backoff 2 s → 15 s. Network errors only count ``poll_errors``.
    A saved answer nobody waits for goes to ``apply_hook(ticket)`` (the queue applies it to its
    line, or keeps it as a recovered take); nothing is ever re-sent."""

    def __init__(self, backend_provider: Callable[[], "RunpodFishTTS"], tickets: RunpodTickets,
                 apply_hook: Optional[Callable[[Dict[str, Any]], Optional[str]]] = None,
                 tick_s: float = 0.5, initial_s: float = 2.0, max_s: float = 15.0):
        self.backend_provider = backend_provider
        self.tickets = tickets
        self.apply_hook = apply_hook
        self.tick_s = tick_s
        self.initial_s = initial_s
        self.max_s = max_s
        self.stop_event = threading.Event()
        self._due: Dict[str, Tuple[float, float]] = {}
        self._thread: Optional[threading.Thread] = None
        self.polls = 0

    def start(self) -> None:
        if self._thread is None or not self._thread.is_alive():
            self.stop_event.clear()
            self._thread = threading.Thread(target=self._run, name="runpod-poller", daemon=True)
            self._thread.start()

    def stop(self, timeout: float = 2.0) -> None:
        self.stop_event.set()
        if self._thread is not None:
            self._thread.join(timeout)

    def _run(self) -> None:
        while not self.stop_event.is_set():
            try:
                self.run_once()
            except Exception:  # noqa: BLE001 — the poller never dies
                import logging
                logging.getLogger("localplaytts").exception("runpod poller")
            self.stop_event.wait(self.tick_s)

    def run_once(self) -> int:
        """One pass (also called directly by tests). Returns how many tickets were touched."""
        n = 0
        now = time.monotonic()
        for t in self.tickets.list(ACTIVE_TICKETS + ("raw_saved",)):
            if self.stop_event.is_set():
                break
            tid = t["id"]
            if self.tickets.owned_by_someone(tid):
                continue
            if t["status"] in ("rejected", "cancelled", "expired", "failed", "timed_out"):
                self._due.pop(tid, None)
                continue
            if t["status"] == "raw_saved":
                if not t.get("error") and self.apply_hook is not None:
                    n += 1
                    try:
                        self.apply_hook(t)
                    except Exception as exc:  # noqa: BLE001
                        self.tickets.update(tid, error="processing error: %s" % exc)
                continue
            due, delay = self._due.get(tid, (0.0, 0.0))
            if now < due:
                continue
            delay = self.initial_s if delay <= 0 else min(self.max_s, delay * 1.5)
            self._due[tid] = (now + delay, delay)
            n += 1
            self.poll_ticket(t)
        return n

    def poll_ticket(self, t: Dict[str, Any]) -> Optional[str]:
        be = self.backend_provider()
        tid = t["id"]
        if t.get("deadline_ts") and time.time() > float(t["deadline_ts"]):
            be._expire(tid)
            return "expired"
        if not t.get("remote_id"):
            return None
        self.polls += 1
        try:
            status = be._call("GET", "status/%s" % t["remote_id"])
        except RunpodFatalError as exc:
            # 401/403 (and other fatal auth/endpoint errors): stop polling, do not hold the project queue
            self.tickets.claim(tid, ACTIVE_TICKETS + ("submitting", "raw_saved"), "rejected",
                               error=str(exc)[:300], completed_at=utcnow_iso(), spend_state="none")
            self._due.pop(tid, None)
            return "rejected"
        except RunpodFishError as exc:
            if exc.code == "HTTP_404":
                be._expire(tid)       # RunPod keeps results ~30 min: gone → terminal «expired»
                self._due.pop(tid, None)
                return "expired"
            if exc.code in ("RATE_LIMIT", "HTTP_429"):
                self.tickets.bump_poll_error(tid, str(exc))
                self._due[tid] = (time.monotonic() + min(15.0, self.initial_s * 2), min(self.max_s, delay * 2))
                return None
            self.tickets.bump_poll_error(tid, str(exc))
            return None
        st = status.get("status")
        if st in TERMINAL:
            status.setdefault("id", t["remote_id"])
            be.settle(tid, status)
            cur = self.tickets.get(tid)
            if cur["status"] == "raw_saved" and not cur.get("error") and self.apply_hook is not None:
                try:
                    self.apply_hook(cur)
                except Exception as exc:  # noqa: BLE001
                    self.tickets.update(tid, error="processing error: %s" % exc)
            self._due.pop(tid, None)
            return cur["status"]
        if st in ("IN_QUEUE", "IN_PROGRESS"):
            self.tickets.claim(tid, ("submitted", "in_queue", "in_progress"),
                               "in_queue" if st == "IN_QUEUE" else "in_progress", last_poll_at=utcnow_iso())
        else:
            self.tickets.update(tid, last_poll_at=utcnow_iso())
        return None
