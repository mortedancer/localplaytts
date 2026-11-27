"""runpod_fish: Fish Audio Drama 3 on a Runpod Serverless endpoint (paid, remote GPU).

The endpoint runs the worker from github.com/mortedancer/fish-drama3-runpod-worker (JSON job API in front of the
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
from localplaytts.compat import utcnow_iso
from localplaytts.tts.base import TTSBackend, TTSRequest, TTSResult

ENDPOINT_ID_RE = re.compile(r"^[A-Za-z0-9_-]{4,64}$")
TERMINAL = ("COMPLETED", "FAILED", "CANCELLED", "TIMED_OUT")
MIN_EXECUTION_TIMEOUT_S = 5  # Runpod minimum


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
    "TEXT_TOO_LONG": ("реплика длиннее MAX_TEXT_LENGTH эндпоинта — разбейте её", False),
    "BAD_REFERENCE": ("референс голоса не принят воркером", False),
    "INVALID_INPUT": ("воркер отклонил запрос", False),
    "UNSUPPORTED_FORMAT": ("формат не поддерживается воркером", False),
    "CUDA_OOM": ("на GPU эндпоинта не хватило памяти (нужно 48 ГБ; попробуйте реплику короче)", False),
    "GENERATION_FAILED": ("воркер не смог синтезировать реплику", False),
    "WEIGHTS_MISSING": ("на эндпоинте нет весов Drama 3 — один раз выполните download_weights (см. docs/runpod_fish.md)", True),
    "SERVER_FAILED": ("на эндпоинте упал сервер fish-speech", False),
    "SERVER_START_TIMEOUT": ("модель на эндпоинте не загрузилась за отведённое время", True),
    "DOWNLOAD_FAILED": ("загрузка весов не удалась", True),
}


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
    frames = b"".join(struct.pack("<h", int(7000 * math.sin(2 * math.pi * freq * i / rate)
                                              * (0.6 + 0.4 * math.sin(2 * math.pi * 3 * i / rate))))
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

class MockRunpodTransport:
    """Offline stand-in for a Runpod endpoint running the Drama 3 worker (tests, box, demos).

    Never touches the network. ``fail`` maps a text substring to a worker error code;
    ``http_status`` forces an HTTP error on /run (401, 404 ...).
    """

    def __init__(self, exec_ms_per_char: float = 60.0, cold_start_ms: int = 0, fail: Optional[Dict[str, str]] = None,
                 http_status: Optional[int] = None, polls_before_done: int = 1):
        self.exec_ms_per_char = exec_ms_per_char
        self.cold_start_ms = cold_start_ms
        self.fail = dict(fail or {})
        self.http_status = http_status
        self.polls_before_done = polls_before_done
        self.calls: List[Dict[str, Any]] = []
        self.jobs: Dict[str, Dict[str, Any]] = {}
        self._cold = cold_start_ms > 0
        self._n = 0

    def request(self, method, url, headers, body, timeout):
        self.calls.append({"method": method, "url": url, "body": body,
                           "auth": bool(headers.get("Authorization"))})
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
            limit_ms = ((body or {}).get("policy") or {}).get("executionTimeout")
            job: Dict[str, Any] = {"id": jid, "polls": 0, "delayTime": 120, "executionTime": exec_ms}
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
                        "server_load_s": round(self.cold_start_ms / 1000.0, 1) if cold else None,
                        "model": "fishaudio/drama-3", "worker_version": "mock",
                    }
            self.jobs[jid] = job
            return 200, {"id": jid, "status": "IN_QUEUE"}
        m = re.search(r"/status/([^/?]+)$", url)
        if m:
            job = self.jobs.get(m.group(1))
            if not job:
                return 404, {"error": "job not found"}
            job["polls"] += 1
            if job["polls"] < self.polls_before_done:
                return 200, {"id": job["id"], "status": "IN_PROGRESS"}
            out = {k: v for k, v in job.items() if k != "polls"}
            return 200, out
        if "/cancel/" in url:
            return 200, {"status": "CANCELLED"}
        return 404, {"error": "unknown route"}


def transport_from_env():
    if (os.environ.get("LOCALPLAYTTS_RUNPOD_TRANSPORT") or "").strip().lower() == "mock":
        return MockRunpodTransport()
    return UrllibTransport()


# --------------------------------------------------------------------------- spend ledger
class SpendLedger:
    """data/runpod_spend.json: money per generation job, per project, per day (Europe/Moscow)."""

    def __init__(self, path: Optional[Path]):
        self.path = Path(path) if path else None
        self._lock = threading.Lock()
        self._data: Dict[str, Any] = {"jobs": {}, "total_usd": 0.0}
        if self.path and self.path.is_file():
            try:
                loaded = json.loads(self.path.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    self._data.update(loaded)
            except (OSError, ValueError):
                pass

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
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self._data, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(self.path)


# --------------------------------------------------------------------------- backend
class RunpodFishTTS(TTSBackend):
    name = "runpod_fish"
    #: the queue hands over Drama 3 text (tts/fish_markup.py) instead of plain text + instruct
    markup_native = True

    def __init__(self, settings: Dict[str, Any], key_provider: Callable[[], Optional[str]] = lambda: None,
                 transport: Any = None, ledger: Optional[SpendLedger] = None,
                 sleep: Callable[[float], None] = time.sleep, clock: Callable[[], float] = time.time):
        self.settings: Dict[str, Any] = {}
        self.key_provider = key_provider
        self.transport = transport if transport is not None else transport_from_env()
        self.ledger = ledger or SpendLedger(None)
        self.sleep = sleep
        self.clock = clock
        self.log: Callable[[str, str], None] = lambda level, msg: None
        self._job: Optional[Dict[str, Any]] = None
        self._warm_until = 0.0
        self.apply_settings(settings)

    # ----- configuration
    def apply_settings(self, settings: Dict[str, Any]) -> None:
        self.settings = dict(settings or {})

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
            return "Runpod: не задан endpoint_id (Настройки → Общие → Runpod · Fish Audio Drama 3)"
        if not ENDPOINT_ID_RE.match(ep):
            return "Runpod: endpoint_id «%s» выглядит неверно (буквы, цифры, - и _)" % ep[:70]
        if not self.key_provider():
            return "Runpod: нет ключа API (Настройки → Общие → Runpod, или переменная RUNPOD_API_KEY)"
        return None

    # ----- job accounting (called by GenerationQueue)
    def begin_job(self, project_id: str, job_id: str) -> None:
        self._job = {"project_id": project_id, "job_id": job_id, "usd": 0.0, "gpu_s": 0.0, "requests": 0,
                     "limit": self.limit, "cold_starts": 0}
        self.ledger.update(job_id, project_id=project_id, limit_usd=self.limit, price_usd_per_s=self.price,
                           status="running")

    def end_job(self, job_id: str, status: str = "done") -> Dict[str, Any]:
        job = self._job if self._job and self._job["job_id"] == job_id else None
        extra = 0.0
        if job and job["requests"]:
            # The worker keeps running (billed) for idle_timeout after the last request.
            idle = max(0.0, _num(self.settings, "runpod_fish_idle_timeout_s", 5))
            extra = idle * self.price
            job["usd"] += extra
            job["gpu_s"] += idle
        entry = self.ledger.update(job_id, add_usd=extra, add_gpu_s=(extra / self.price if self.price else 0.0),
                                   status=status)
        if job and job["requests"]:
            self.log("INFO", "Runpod: задание %s — %d запр., GPU %.1f с, ≈ $%.4f (лимит $%g, цена $%.6f/с)"
                     % (job_id, job["requests"], job["gpu_s"], job["usd"], job["limit"], self.price))
        self._job = None
        return entry

    def job_spend(self) -> Dict[str, Any]:
        return dict(self._job or {})

    # ----- cost helpers
    def estimate_request_usd(self, text: str) -> float:
        per_char = max(0.0, _num(self.settings, "runpod_fish_est_gpu_s_per_char", 0.1))
        seconds = 2.0 + per_char * len(text)
        if self.clock() > self._warm_until:
            seconds += _num(self.settings, "runpod_fish_cold_start_s", 60) + \
                _num(self.settings, "runpod_fish_boot_overhead_s", 45)
        return seconds * self.price

    # ----- synthesis
    def generate(self, request: TTSRequest, dest: Path) -> TTSResult:
        problem = self.config_problem()
        if problem:
            raise RunpodFatalError(problem, code="CONFIG")
        job = self._job or {"job_id": "adhoc", "project_id": None, "usd": 0.0, "gpu_s": 0.0, "requests": 0,
                            "limit": self.limit, "cold_starts": 0}
        if self._job is None:
            self._job = job
        remaining = job["limit"] - job["usd"]
        estimate = self.estimate_request_usd(request.text)
        if remaining <= 0 or estimate > remaining:
            raise RunpodSpendLimitError(
                "Лимит расхода Runpod на задание: потрачено ≈ $%.4f из $%g, следующая реплика оценена в "
                "≈ $%.4f — дальше не отправляю. Поднимите лимит в Настройки → Общие → Runpod или "
                "запустите оставшиеся реплики отдельным заданием." % (job["usd"], job["limit"], estimate),
                code="SPEND_LIMIT")
        payload = self._payload(request)
        # Runpod kills the job once the remaining budget is used up (execution part).
        budget_s = remaining / self.price if self.price > 0 else float("inf")
        exec_s = min(_num(self.settings, "runpod_fish_request_timeout_s", 600), budget_s)
        exec_s = max(MIN_EXECUTION_TIMEOUT_S, int(exec_s))
        body = {"input": payload, "policy": {"executionTimeout": int(exec_s * 1000), "ttl": 3600 * 1000}}
        status = self._run_and_wait(body, exec_s)
        exec_ms = float(status.get("executionTime") or 0)
        out = status.get("output") if isinstance(status.get("output"), dict) else {}
        gpu_s = exec_ms / 1000.0
        cold = bool(out.get("cold_start"))
        if cold:
            gpu_s += max(0.0, _num(self.settings, "runpod_fish_boot_overhead_s", 45))
            job["cold_starts"] += 1
        usd = gpu_s * self.price
        job["usd"] += usd
        job["gpu_s"] += gpu_s
        job["requests"] += 1
        self._warm_until = self.clock() + max(0.0, _num(self.settings, "runpod_fish_idle_timeout_s", 5))
        self.ledger.update(job["job_id"], project_id=job.get("project_id"), add_usd=usd, add_gpu_s=gpu_s,
                           add_requests=1, limit_usd=job["limit"])
        self.log("INFO", "Runpod: %s, GPU %.1f с × $%.6f = $%.4f; задание ≈ $%.4f из $%g%s"
                 % (status.get("id", "?"), gpu_s, self.price, usd, job["usd"], job["limit"],
                    " (холодный старт %s с)" % out.get("server_load_s") if cold else ""))
        st = status.get("status")
        if st == "TIMED_OUT" and exec_s < _num(self.settings, "runpod_fish_request_timeout_s", 600):
            raise RunpodSpendLimitError(
                "Runpod: задание прервано через %d с — столько GPU-времени оплачивает остаток лимита "
                "($%.4f из $%g потрачено). Поднимите лимит или сократите реплику." % (exec_s, job["usd"], job["limit"]),
                code="SPEND_LIMIT")
        if st != "COMPLETED":
            raise self._failure(status)
        audio_b64 = out.get("audio_base64")
        if not audio_b64:
            raise RunpodFishError("Runpod: в ответе нет аудио", code="NO_AUDIO")
        try:
            wav = base64.b64decode(audio_b64)
        except (ValueError, TypeError):
            raise RunpodFishError("Runpod: аудио в ответе повреждено", code="BAD_AUDIO")
        rate = self._write_resampled(wav, Path(dest), int(request.sample_rate or 24000))
        from localplaytts.audio.wavutil import duration_ms
        return TTSResult(
            path=Path(dest), duration_ms=duration_ms(dest), sample_rate=rate, backend=self.name,
            meta={"seed": out.get("seed_used", request.seed), "runpod_job": status.get("id"),
                  "gpu_s": round(gpu_s, 3), "usd": round(usd, 6), "cold_start": cold,
                  "vram_peak_gb": out.get("vram_peak_gb"), "gen_time_s": out.get("gen_time_s")},
        )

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
                raise RunpodFishError("Runpod: файл референса голоса не найден: %s" % ref.name, code="NO_REFERENCE")
            if not transcript:
                raise RunpodFishError("Runpod/Drama 3: для клона голоса нужна расшифровка референса "
                                      "(карточка персонажа → «Текст референса»)", code="NO_TRANSCRIPT")
            payload["reference_audio"] = [base64.b64encode(ref.read_bytes()).decode("ascii")]
            payload["reference_text"] = [transcript]
        return payload

    def _headers(self) -> Dict[str, str]:
        return {"Authorization": "Bearer %s" % (self.key_provider() or ""), "Content-Type": "application/json"}

    def _url(self, path: str) -> str:
        base = str(self.settings.get("runpod_fish_api_base") or "https://api.runpod.ai/v2").rstrip("/")
        return "%s/%s/%s" % (base, self.endpoint_id(), path.lstrip("/"))

    def _call(self, method: str, path: str, body: Optional[Dict[str, Any]] = None, timeout: float = 30.0):
        try:
            code, data = self.transport.request(method, self._url(path), self._headers(), body, timeout)
        except Exception as exc:  # noqa: BLE001 - network errors of any kind
            raise RunpodFishError("Runpod недоступен: %s" % type(exc).__name__, code="NETWORK")
        if code in (401, 403):
            raise RunpodFatalError("Runpod отклонил ключ API (HTTP %d) — проверьте ключ" % code, code="AUTH")
        if code == 404 and path == "run":
            raise RunpodFatalError("Runpod: эндпоинт «%s» не найден (HTTP 404)" % self.endpoint_id(), code="ENDPOINT")
        if code == 429:
            raise RunpodFishError("Runpod: слишком много запросов (HTTP 429), повторите позже", code="RATE_LIMIT")
        if code >= 400:
            raise RunpodFishError("Runpod HTTP %d: %s" % (code, str((data or {}).get("error") or "")[:200]),
                                  code="HTTP_%d" % code)
        return data or {}

    def _run_and_wait(self, body: Dict[str, Any], exec_s: float) -> Dict[str, Any]:
        started = self._call("POST", "run", body)
        job_id = started.get("id")
        if not job_id:
            raise RunpodFishError("Runpod: /run не вернул id задания", code="NO_ID")
        poll = max(0.2, _num(self.settings, "runpod_fish_poll_s", 2.0))
        max_wait = max(exec_s, _num(self.settings, "runpod_fish_max_wait_s", 1500))
        deadline = self.clock() + max_wait
        status = started
        while status.get("status") not in TERMINAL:
            if self.clock() > deadline:
                try:
                    self._call("POST", "cancel/%s" % job_id)
                except RunpodFishError:
                    pass
                raise RunpodFishError("Runpod: задание %s не завершилось за %.0f с (отменено)" % (job_id, max_wait),
                                      code="WAIT_TIMEOUT")
            self.sleep(poll)
            status = self._call("GET", "status/%s" % job_id)
            status.setdefault("id", job_id)
        return status

    def _failure(self, status: Dict[str, Any]) -> RunpodFishError:
        st = status.get("status")
        if st == "TIMED_OUT":
            return RunpodFishError("Runpod: реплика не уложилась в runpod_fish_request_timeout_s", code="TIMED_OUT")
        if st == "CANCELLED":
            return RunpodFishError("Runpod: задание отменено", code="CANCELLED")
        err = str(status.get("error") or "")
        out = status.get("output") if isinstance(status.get("output"), dict) else {}
        code = str(out.get("error_code") or err.split(":", 1)[0].strip() or "FAILED")
        detail = err.split(":", 1)[1].strip() if ":" in err else err
        text, fatal = WORKER_ERRORS.get(code, ("воркер вернул ошибку", False))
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
                raise RunpodFishError("Runpod: ответ не WAV (%s)" % type(exc).__name__, code="BAD_AUDIO")
        if src_rate != rate and samples:
            samples = _resample(samples, src_rate, rate)
            src_rate = rate
        write_pcm16_mono(dest, samples, src_rate)
        return src_rate


def build_runpod_backend(settings: Dict[str, Any], layout=None, key_provider=None, transport=None) -> RunpodFishTTS:
    ledger = SpendLedger(layout.runpod_spend_path if layout is not None else None)
    return RunpodFishTTS(settings, key_provider=key_provider or (lambda: None), transport=transport, ledger=ledger)
