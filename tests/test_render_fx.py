from __future__ import annotations

import math
import wave
from pathlib import Path

from localplaytts.audio.wavutil import read_pcm16_stereo, write_pcm16_mono
from localplaytts.export.render import band_energy, build_stereo_mix, render_mix, rms
from localplaytts.storage.repo import AppStore
from localplaytts.paths import DataLayout


def _tone(path: Path, freq: float, seconds: float, sr: int = 24000, amp: float = 0.5) -> None:
    n = int(sr * seconds)
    samples = [int(amp * 32767 * math.sin(2 * math.pi * freq * i / sr)) for i in range(n)]
    write_pcm16_mono(path, samples, sr)


def _noise(path: Path, seconds: float, sr: int = 24000, amp: float = 0.4, seed: int = 1) -> None:
    # Deterministic LCG so the EQ comparison is stable.
    a, m, x = 1664525, 2**32, seed
    n = int(sr * seconds)
    samples = []
    for _ in range(n):
        x = (a * x + 1013904223) % m
        s = (x / m) * 2 - 1
        samples.append(int(amp * 32767 * s))
    write_pcm16_mono(path, samples, sr)


def _store_project(data_dir: Path, name="FX"):
    store = AppStore(DataLayout(data_dir))
    # AppStore may need ensure; creating via API is easier. Tests below use the client + store from data_dir.
    return store


def _setup(client, data_dir, name, audio_kind="tone", **clip_kw):
    pid = client.post("/api/v1/projects", json={"name": name}).json()["id"]
    audio = data_dir / "projects" / pid / "audio" / "clips" / "src.wav"
    audio.parent.mkdir(parents=True, exist_ok=True)
    if audio_kind == "noise":
        _noise(audio, 1.0)
    else:
        freq = clip_kw.pop("freq", 440.0)
        seconds = clip_kw.pop("seconds", 1.0)
        _tone(audio, freq, seconds)
    tr = client.post(
        "/api/v1/projects/%s/tracks" % pid,
        json={"type": "voice", "name": "Голос", "volume": 1.0, "pan": clip_kw.pop("track_pan", 0.0)},
    ).json()
    body = {
        "name": "клип",
        "start_time": 0,
        "duration": clip_kw.pop("duration", 1.0),
        "volume": clip_kw.pop("volume", 1.0),
        "pan": clip_kw.pop("pan", 0.0),
        "fade_in_ms": clip_kw.pop("fade_in_ms", 0),
        "fade_out_ms": clip_kw.pop("fade_out_ms", 0),
        "audio_path": "audio/clips/src.wav",
    }
    clip = client.post("/api/v1/projects/%s/tracks/%s/clips" % (pid, tr["id"]), json=body).json()
    if clip_kw.get("settings"):
        client.patch("/api/v1/projects/%s/mixes" % pid, json={"settings": clip_kw["settings"]})
    store = AppStore(DataLayout(data_dir))
    return pid, store, clip, tr


def test_fade_in_lowers_opening_rms(client, data_dir):
    pid, store, clip, _tr = _setup(
        client, data_dir, "Фейд", seconds=1.0, duration=1.0, fade_in_ms=200, freq=440,
    )
    left, right, sr = build_stereo_mix(store, pid)
    mid = [(l + r) * 0.5 for l, r in zip(left, right)]
    first = mid[: int(sr * 0.05)]
    centre = mid[int(sr * 0.4): int(sr * 0.5)]
    assert rms(first) < 0.45 * rms(centre)


def test_pan_hard_left_silences_right(client, data_dir):
    pid, store, _clip, _tr = _setup(
        client, data_dir, "Панорама", seconds=0.5, duration=0.5, pan=-1, freq=440,
    )
    left, right, _sr = build_stereo_mix(store, pid)
    assert rms(left) > 0.05
    assert rms(right) < 0.02 * rms(left)


def test_eq_low_boost_raises_bass_energy(client, data_dir):
    pid, store, clip, _tr = _setup(
        client, data_dir, "EQ", audio_kind="noise", duration=1.0,
    )
    flat_l, _r, sr = build_stereo_mix(store, pid)
    client.patch(
        "/api/v1/projects/%s/mixes" % pid,
        json={"settings": {"mixer": {"clip_fx": {clip["id"]: {"eq_low": 12, "eq_mid": 0, "eq_high": 0}}}}},
    )
    boosted_l, _r2, sr2 = build_stereo_mix(store, pid)
    assert sr2 == sr
    e_flat = band_energy(flat_l, sr, 20, 200)
    e_boost = band_energy(boosted_l, sr, 20, 200)
    assert e_boost > e_flat * 1.5


def test_render_mix_writes_stereo_wav(client, data_dir):
    pid, store, _clip, _tr = _setup(client, data_dir, "Стерео", seconds=0.4, duration=0.4)
    dest = render_mix(store, pid)
    assert dest.is_file()
    with wave.open(str(dest), "rb") as wf:
        assert wf.getnchannels() == 2
        assert wf.getsampwidth() == 2
        assert wf.getnframes() > 0
    # HTTP render endpoint also returns a stereo RIFF.
    res = client.post("/api/v1/projects/%s/mixes/render" % pid)
    assert res.status_code == 200, res.text
    assert res.content[:4] == b"RIFF"
    # Parse channels from the WAV header (byte 22).
    assert res.content[22] == 2


def test_clip_and_track_pan_are_multiplied(client, data_dir):
    # clip pan -1 and track pan -1 must stay left (product of gains), not flip to the right
    # as `track.pan or clip.pan` would if someone used the wrong combination.
    pid = client.post("/api/v1/projects", json={"name": "ПанПроизведение"}).json()["id"]
    audio = data_dir / "projects" / pid / "audio" / "clips" / "src.wav"
    audio.parent.mkdir(parents=True, exist_ok=True)
    _tone(audio, 440, 0.4)
    tr = client.post(
        "/api/v1/projects/%s/tracks" % pid,
        json={"type": "voice", "name": "Голос", "pan": -1},
    ).json()
    client.post(
        "/api/v1/projects/%s/tracks/%s/clips" % (pid, tr["id"]),
        json={"name": "клип", "start_time": 0, "duration": 0.4, "pan": -1, "audio_path": "audio/clips/src.wav"},
    )
    store = AppStore(DataLayout(data_dir))
    left, right, _ = build_stereo_mix(store, pid)
    assert rms(left) > 0.05
    assert rms(right) < 0.02 * rms(left)
