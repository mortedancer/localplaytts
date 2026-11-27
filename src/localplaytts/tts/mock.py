from __future__ import annotations

import hashlib
from pathlib import Path
from typing import List

from localplaytts.audio.wavutil import duration_ms, generate_mock_tone, silence, write_pcm16_mono
from localplaytts.tts.base import TTSBackend, TTSRequest, TTSResult


def _seed_int(request: TTSRequest) -> int:
    raw = "%s|%s|%s|%s" % (
        request.seed if request.seed is not None else 0,
        request.text,
        request.instruct or "",
        request.speaker or (request.voice_profile or {}).get("qwen_speaker") or "",
    )
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()
    # Mix the explicit seed in so that changing only the seed changes the waveform.
    base = int(digest[:8], 16)
    if request.seed is not None:
        return (base ^ int(request.seed)) & 0xFFFFFFFF
    return base


class MockTTS(TTSBackend):
    """Deterministic sine/noise WAV, used in tests and on the GPU-less box."""

    name = "mock"

    def __init__(self, sample_rate: int = 24000, chars_per_sec: float = 15.0):
        self.sample_rate = sample_rate
        self.chars_per_sec = chars_per_sec
        self.last_request: TTSRequest | None = None
        self.requests: List[TTSRequest] = []

    def generate(self, request: TTSRequest, dest: Path) -> TTSResult:
        self.last_request = request
        self.requests.append(request)
        rate = request.sample_rate or self.sample_rate
        speech_rate = request.rate if request.rate and request.rate > 0 else 1.0
        chars = max(1, len(request.text.strip()))
        duration = max(0.3, chars / (self.chars_per_sec * speech_rate))
        seed = _seed_int(request)
        samples: List[int] = generate_mock_tone(request.text, seed, rate, duration)
        write_pcm16_mono(dest, samples, rate)
        return TTSResult(
            path=Path(dest),
            duration_ms=duration_ms(dest),
            sample_rate=rate,
            backend=self.name,
            cache_hit=False,
            meta={"seed": seed, "mock": True},
        )


def append_silence(path: Path, sample_rate: int, ms: int) -> None:
    if ms <= 0:
        return
    from localplaytts.audio.wavutil import read_pcm16_mono

    samples, rate = read_pcm16_mono(path)
    if rate != sample_rate:
        sample_rate = rate
    samples = samples + silence(sample_rate, ms)
    write_pcm16_mono(path, samples, sample_rate)
