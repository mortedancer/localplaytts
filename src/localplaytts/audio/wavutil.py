"""Minimal WAV helpers using only the standard library (no numpy required)."""

from __future__ import annotations

import math
import random
import struct
import wave
from pathlib import Path
from typing import Iterable, List, Sequence, Tuple, Union

SamplePath = Union[str, Path]


def write_pcm16_mono(path: SamplePath, samples: Sequence[int], sample_rate: int) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(int(sample_rate))
        wf.writeframes(b"".join(struct.pack("<h", _clip(s)) for s in samples))


def read_pcm16_mono(path: SamplePath) -> Tuple[List[int], int]:
    with wave.open(str(path), "rb") as wf:
        channels = wf.getnchannels()
        width = wf.getsampwidth()
        rate = wf.getframerate()
        n = wf.getnframes()
        raw = wf.readframes(n)
    if width != 2:
        raise ValueError("only 16-bit PCM is supported, got sample width %s" % width)
    samples = list(struct.unpack("<" + "h" * (len(raw) // 2), raw))
    if channels == 1:
        return samples, rate
    # Downmix
    mono = []
    for i in range(0, len(samples), channels):
        chunk = samples[i:i + channels]
        mono.append(int(sum(chunk) / len(chunk)))
    return mono, rate


def duration_ms(path: SamplePath) -> int:
    with wave.open(str(path), "rb") as wf:
        frames = wf.getnframes()
        rate = wf.getframerate()
    if rate <= 0:
        return 0
    return int(round(frames / rate * 1000))


def silence(sample_rate: int, ms: int) -> List[int]:
    n = max(0, int(round(sample_rate * (ms / 1000.0))) )
    return [0] * n


def _clip(value: int) -> int:
    if value > 32767:
        return 32767
    if value < -32768:
        return -32768
    return int(value)


def mix_and_scale(tracks: Sequence[Sequence[int]], volumes: Sequence[float]) -> List[int]:
    length = max((len(t) for t in tracks), default=0)
    out = [0] * length
    for track, vol in zip(tracks, volumes):
        for i, sample in enumerate(track):
            out[i] += int(sample * vol)
    return [_clip(s) for s in out]


def concat(parts: Iterable[Sequence[int]]) -> List[int]:
    out: List[int] = []
    for part in parts:
        out.extend(part)
    return out


def apply_volume_pan(samples: Sequence[int], volume: float = 1.0, pan: float = 0.0) -> List[int]:
    """Mono output: pan is recorded but only volume is applied to the mono mix."""
    # Pan is stored on Track and reserved for a future stereo mixer (addition).
    _ = pan
    return [_clip(int(s * volume)) for s in samples]


def offset_with_start(samples: Sequence[int], sample_rate: int, start_time: float) -> List[int]:
    pad = silence(sample_rate, int(round(max(0.0, start_time) * 1000)))
    return pad + list(samples)


def generate_mock_tone(
    text: str,
    seed: int,
    sample_rate: int,
    duration_sec: float,
    noise_level: float = 0.04,
) -> List[int]:
    """Deterministic sine + noise so the same seed+text always yields the same WAV."""
    rng = random.Random(seed)
    # Frequency depends on seed so different voices/seeds are distinguishable.
    base = 180 + (seed % 400)
    # Fold a cheap text checksum into a second partial.
    checksum = 0
    for ch in text:
        checksum = (checksum * 33 + ord(ch)) & 0xFFFFFFFF
    partial = 90 + (checksum % 500)
    n = max(1, int(round(sample_rate * duration_sec)))
    samples = []
    amp = 0.28
    for i in range(n):
        t = i / float(sample_rate)
        # Soft fade in/out to avoid clicks
        fade = 1.0
        fade_n = int(sample_rate * 0.01)
        if i < fade_n:
            fade = i / float(fade_n)
        elif i > n - fade_n:
            fade = (n - i) / float(max(1, fade_n))
        s = math.sin(2 * math.pi * base * t) * 0.7 + math.sin(2 * math.pi * partial * t) * 0.3
        s += (rng.random() * 2 - 1) * noise_level
        samples.append(_clip(int(s * amp * fade * 32767)))
    return samples

def write_pcm16_stereo(path: SamplePath, left: Sequence[Union[int, float]], right: Sequence[Union[int, float]], sample_rate: int) -> None:
    """Write a 16-bit stereo WAV. Values may be int16 or float (-1..1)."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    n = max(len(left), len(right))
    buf = bytearray()
    for i in range(n):
        lv = left[i] if i < len(left) else 0
        rv = right[i] if i < len(right) else 0
        buf += struct.pack("<hh", _as_int16(lv), _as_int16(rv))
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(int(sample_rate))
        wf.writeframes(bytes(buf))


def _as_int16(value: Union[int, float]) -> int:
    if isinstance(value, float):
        if value <= -1.0:
            return -32768
        if value >= 1.0:
            return 32767
        return _clip(int(round(value * 32767.0)))
    return _clip(int(value))


def samples_to_float(samples: Sequence[int]) -> List[float]:
    return [s / 32768.0 for s in samples]


def read_pcm16_stereo(path: SamplePath) -> Tuple[List[float], List[float], int]:
    """Return (left, right, sample_rate) as float -1..1. Mono is duplicated."""
    with wave.open(str(path), "rb") as wf:
        channels = wf.getnchannels()
        width = wf.getsampwidth()
        rate = wf.getframerate()
        n = wf.getnframes()
        raw = wf.readframes(n)
    if width != 2:
        raise ValueError("only 16-bit PCM is supported, got sample width %s" % width)
    samples = list(struct.unpack("<" + "h" * (len(raw) // 2), raw))
    if channels == 1:
        left = samples_to_float(samples)
        return left, list(left), rate
    left: List[float] = []
    right: List[float] = []
    for i in range(0, len(samples), channels):
        left.append(samples[i] / 32768.0)
        right.append(samples[i + 1] / 32768.0 if channels > 1 else samples[i] / 32768.0)
    return left, right, rate


def wav_channels(path: SamplePath) -> int:
    with wave.open(str(path), "rb") as wf:
        return wf.getnchannels()
