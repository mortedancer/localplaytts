"""D3 (pc-run-fixes-7): export tempo ×1.5 keeps the pitch; project / scene / line levels."""
from __future__ import annotations

import cmath
import csv
import io
import math
import shutil
import zipfile
from pathlib import Path

import pytest

from localplaytts.audio import tempo as tm
from localplaytts.audio.wavutil import read_pcm16_mono, read_pcm16_stereo, write_pcm16_mono

pytestmark = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg is required for tempo")
SR = 24000


def _tone(path: Path, freq: float, seconds: float, amp: float = 0.5) -> None:
    n = int(SR * seconds)
    write_pcm16_mono(path, [int(amp * 32767 * math.sin(2 * math.pi * freq * i / SR)) for i in range(n)], SR)


def _fft(x):
    n = len(x)
    if n == 1:
        return [complex(x[0])]
    ev, od = _fft(x[0::2]), _fft(x[1::2])
    out = [0j] * n
    for k in range(n // 2):
        t = cmath.exp(-2j * math.pi * k / n) * od[k]
        out[k] = ev[k] + t
        out[k + n // 2] = ev[k] - t
    return out


def fft_peak_hz(samples, rate: int, start_s: float = 0.2, n: int = 8192) -> float:
    """Peak frequency of a Hann-windowed 8192-point FFT with parabolic interpolation."""
    i0 = int(start_s * rate)
    seg = [float(v) for v in samples[i0:i0 + n]]
    assert len(seg) == n, "segment too short for the FFT"
    win = [s * (0.5 - 0.5 * math.cos(2 * math.pi * i / (n - 1))) for i, s in enumerate(seg)]
    mag = [abs(c) for c in _fft(win)[: n // 2]]
    k = max(range(2, len(mag) - 1), key=lambda i: mag[i])
    a, b, c = math.log(mag[k - 1] + 1e-12), math.log(mag[k] + 1e-12), math.log(mag[k + 1] + 1e-12)
    p = 0.5 * (a - c) / (a - 2 * b + c) if (a - 2 * b + c) else 0.0
    return (k + p) * rate / n


def test_fft_helper_is_accurate():
    samples = [math.sin(2 * math.pi * 441.3 * i / SR) for i in range(SR)]
    assert abs(fft_peak_hz(samples, SR) - 441.3) < 0.5


def test_atempo_chain_stays_in_range_and_multiplies():
    for t in (0.3, 0.5, 1.0, 1.25, 1.5, 2.0, 2.5, 3.0):
        chain = tm.atempo_chain(t)
        assert all(0.5 - 1e-9 <= f <= 2.0 + 1e-9 for f in chain), chain
        assert abs(math.prod(chain) - t) < 1e-6
    assert tm.atempo_chain(3.0) == [2.0, 1.5]
    assert tm.tempo_filter(3.0, "atempo") == "atempo=2.000000,atempo=1.500000"


def test_auto_engine_is_atempo_and_rubberband_is_opt_in():
    assert tm.pick_engine("auto") == "atempo" and tm.pick_engine(None) == "atempo"
    assert tm.pick_engine("rubberband") == ("rubberband" if tm.has_rubberband() else "atempo")


def test_clean_tempo_and_levels():
    assert tm.clean_tempo(None) is None and tm.clean_tempo("") is None
    assert tm.clean_tempo(1.5) == 1.5
    with pytest.raises(ValueError):
        tm.clean_tempo(5)
    assert tm.effective_tempo(1.5, None, None) == 1.5
    assert tm.effective_tempo(1.5, 1.25, None) == 1.25
    assert tm.effective_tempo(1.5, 1.25, 2.0) == 2.0
    assert tm.effective_tempo(None, None, None) == 1.0


def test_time_warp_integral():
    w = tm.TimeWarp([(0.0, 1.5)])
    assert abs(w(3.0) - 2.0) < 1e-9
    w2 = tm.TimeWarp([(0.0, 1.0), (2.0, 2.0), (4.0, 1.0)])
    assert abs(w2(2.0) - 2.0) < 1e-9 and abs(w2(4.0) - 3.0) < 1e-9 and abs(w2(5.0) - 4.0) < 1e-9


ENGINES = ["atempo"] + (["rubberband"] if tm.has_rubberband() else [])


@pytest.mark.parametrize("engine", ENGINES)
@pytest.mark.parametrize("tempo", [1.25, 1.5, 2.0, 3.0])
def test_stretch_file_duration_and_pitch(tmp_path, engine, tempo):
    src, out = tmp_path / "a.wav", tmp_path / "b.wav"
    _tone(src, 440.0, 3.0)
    tm.stretch_file(src, out, tempo, engine)
    samples, rate = read_pcm16_mono(out)
    dur = len(samples) / rate
    assert abs(dur - 3.0 / tempo) / (3.0 / tempo) < 0.04, (engine, tempo, dur)
    if dur > 0.2 + 8192 / rate:
        tol = 0.5 if engine == "atempo" else 440.0 * 0.01  # rubberband (opt-in): ≤ 1 %
        assert abs(fft_peak_hz(samples, rate) - 440.0) < tol, engine


# ------------------------------------------------------------------ project-level via the API

def _project_with_lines(client, data_dir, freqs=(300.0, 440.0, 600.0), seconds=2.0):
    pid = client.post("/api/v1/projects", json={"name": "Темп"}).json()["id"]
    text = "Сцена 1\nАННА: Первая реплика.\nБОРИС: Вторая реплика.\nАННА: Третья реплика.\n"
    r = client.post("/api/v1/projects/%s/import" % pid, data={"text": text, "fmt": "txt"})
    assert r.status_code < 300, r.text
    lines = client.get("/api/v1/projects/%s/lines" % pid).json()
    speech = [l for l in lines if l.get("character_id")]
    assert len(speech) == 3
    from localplaytts.paths import DataLayout
    from localplaytts.storage.repo import AppStore
    store = AppStore(DataLayout(data_dir))
    for line, f in zip(speech, freqs):
        rel = "audio/clips/%s.wav" % line["id"]
        p = data_dir / "projects" / pid / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        _tone(p, f, seconds)
        store.update_line(pid, line["id"], {"audio_path": rel})
    return pid, speech


def _render(client, pid) -> tuple:
    r = client.post("/api/v1/projects/%s/mixes/render" % pid)
    assert r.status_code == 200, r.text
    tmp = Path(client.app.state.__dict__.get("_tmp", "/tmp")) if False else None
    import tempfile
    fd = Path(tempfile.mkdtemp()) / "mix.wav"
    fd.write_bytes(r.content)
    left, right, rate = read_pcm16_stereo(fd)
    return left, rate


def _mix_duration_and_peaks(client, pid, seg_starts):
    left, rate = _render(client, pid)
    return len(left) / rate, [fft_peak_hz(left, rate, start_s=s) for s in seg_starts]


def test_project_tempo_mix_is_shorter_and_keeps_pitch(client, data_dir):
    pid, speech = _project_with_lines(client, data_dir)
    d1, peaks1 = _mix_duration_and_peaks(client, pid, [0.3, 2.3, 4.3])
    assert abs(d1 - 6.0) < 0.15
    st = client.put("/api/v1/projects/%s/tempo" % pid, json={"level": "project", "tempo": 1.5}).json()
    assert st["project"] == 1.5 and st["timing"]["duration_tempo"] == pytest.approx(4.0, abs=0.05)
    d15, peaks15 = _mix_duration_and_peaks(client, pid, [0.15, 1.5, 2.85])
    assert abs(d15 - d1 / 1.5) / (d1 / 1.5) < 0.04, (d1, d15)
    for a, b, f in zip(peaks1, peaks15, (300.0, 440.0, 600.0)):
        assert abs(a - f) < f * 0.01 and abs(b - f) < f * 0.01, (a, b, f)
    # timecodes follow the tempo (start/duration / 1.5)
    rows = list(csv.DictReader(io.StringIO(client.get("/api/v1/projects/%s/export/timecodes" % pid).text)))
    speech_rows = [r for r in rows if r["line_id"] in {l["id"] for l in speech}]
    assert [int(r["duration_ms"]) for r in speech_rows] == [1333, 1333, 1333]
    assert int(speech_rows[2]["start_ms"]) == pytest.approx(2667, abs=2)


def test_line_beats_scene_beats_project(client, data_dir):
    pid, speech = _project_with_lines(client, data_dir)
    scene_id = speech[0]["scene_id"]
    client.put("/api/v1/projects/%s/tempo" % pid, json={"level": "project", "tempo": 1.5})
    client.put("/api/v1/projects/%s/tempo" % pid, json={"level": "scene", "id": scene_id, "tempo": 1.25})
    st = client.put("/api/v1/projects/%s/tempo" % pid, json={"level": "line", "id": speech[1]["id"], "tempo": 2.0}).json()
    eff = st["effective"]
    assert eff[speech[0]["id"]] == 1.25 and eff[speech[1]["id"]] == 2.0 and eff[speech[2]["id"]] == 1.25
    # the line's status / audio are untouched by a tempo change
    line = client.get("/api/v1/projects/%s/lines/%s" % (pid, speech[1]["id"])).json()
    assert line["tempo"] == 2.0 and line["audio_path"]
    d, _ = _mix_duration_and_peaks(client, pid, [0.3])
    assert abs(d - (2 / 1.25 + 2 / 2.0 + 2 / 1.25)) < 0.12, d
    # inherit again
    client.put("/api/v1/projects/%s/tempo" % pid, json={"level": "line", "id": speech[1]["id"], "tempo": None})
    client.put("/api/v1/projects/%s/tempo" % pid, json={"level": "scene", "id": scene_id, "tempo": None})
    st = client.get("/api/v1/projects/%s/tempo" % pid).json()
    assert set(st["effective"].values()) == {1.5}
    assert client.put("/api/v1/projects/%s/tempo" % pid, json={"level": "project", "tempo": 9}).status_code == 422


def test_timeline_clips_with_gaps_follow_the_warp(client, data_dir):
    pid, speech = _project_with_lines(client, data_dir, seconds=1.0)
    tr = client.post("/api/v1/projects/%s/tracks" % pid, json={"type": "voice", "name": "Голоса"}).json()
    for i, line in enumerate(speech):
        body = {"name": "c%d" % i, "start_time": i * 1.5, "duration": 1.0, "line_id": line["id"],
                "audio_path": "audio/clips/%s.wav" % line["id"]}
        r = client.post("/api/v1/projects/%s/tracks/%s/clips" % (pid, tr["id"]), json=body)
        assert r.status_code < 300, r.text
    d1, _ = _mix_duration_and_peaks(client, pid, [])
    assert abs(d1 - 4.0) < 0.1
    st = client.put("/api/v1/projects/%s/tempo" % pid, json={"level": "project", "tempo": 2.0}).json()
    assert st["timing"]["duration_1x"] == pytest.approx(4.0, abs=0.01)
    assert st["timing"]["duration_tempo"] == pytest.approx(2.0, abs=0.01)
    left, rate = _render(client, pid)
    assert abs(len(left) / rate - 2.0) < 0.08
    # the third clip starts at 3.0/2 = 1.5 s: silence right before it, tone after
    def rms(a, b):
        seg = left[int(a * rate):int(b * rate)]
        return math.sqrt(sum(s * s for s in seg) / max(1, len(seg)))
    prof = [round(rms(i / 20, (i + 1) / 20), 3) for i in range(40)]
    assert rms(1.30, 1.45) < 0.005 and rms(1.55, 1.9) > 0.05, prof


def test_per_line_export_and_zip_carry_the_tempo(client, data_dir):
    pid, speech = _project_with_lines(client, data_dir)
    client.put("/api/v1/projects/%s/tempo" % pid, json={"level": "line", "id": speech[0]["id"], "tempo": 1.5})
    files = client.post("/api/v1/projects/%s/export/audio?mode=per-line" % pid).json()["files"]
    stretched = [f for f in files if "lines_tempo" in f]
    assert len(stretched) == 1
    s, rate = read_pcm16_mono(data_dir / "projects" / pid / stretched[0])
    assert abs(len(s) / rate - 2.0 / 1.5) < 0.06
    # the original take is unchanged
    o, _ = read_pcm16_mono(data_dir / "projects" / pid / ("audio/clips/%s.wav" % speech[0]["id"]))
    assert abs(len(o) / SR - 2.0) < 0.01
    client.put("/api/v1/projects/%s/tempo" % pid, json={"level": "project", "tempo": 1.5})
    r = client.get("/api/v1/projects/%s/export?include_audio=true&include_xai_log=false" % pid)
    assert r.status_code == 200
    zf = zipfile.ZipFile(io.BytesIO(r.content))
    names = zf.namelist()
    mix = [n for n in names if n.startswith("exports/tempo/mix_x1_5.")]
    assert mix and "exports/tempo/timecodes.csv" in names, names
    import json as _json
    man = _json.loads(zf.read("localplaytts-project.json"))
    assert man["tempo"]["project"] == 1.5
    import tempfile
    p = Path(tempfile.mkdtemp()) / "m.wav"
    p.write_bytes(zf.read(mix[0]))
    left, right, rate = read_pcm16_stereo(p)
    # line 1 ×1.5 (own), lines 2–3 ×1.5 (project) → 6.0 / 1.5
    assert abs(len(left) / rate - 4.0) < 0.15
    assert abs(fft_peak_hz(left, rate, start_s=1.5) - 440.0) < 4.4


def test_identity_tempo_leaves_the_mix_untouched(client, data_dir):
    pid, _ = _project_with_lines(client, data_dir)
    a, _r = _render(client, pid)
    client.put("/api/v1/projects/%s/tempo" % pid, json={"level": "project", "tempo": 1.0})
    b, _r = _render(client, pid)
    assert a == b


def test_playback_copy_endpoint_keeps_pitch_and_is_cached(client, data_dir, tmp_path):
    """D3 UI: the timeline / mini-player fetch ``?tempo=`` copies — duration /1.5, same FFT peak."""
    from localplaytts.audio.wavutil import read_pcm16_mono

    pid, speech = _project_with_lines(client, data_dir, freqs=(440.0,) * 3)
    lid = speech[0]["id"]
    r1 = client.get("/api/v1/projects/%s/lines/%s/audio" % (pid, lid))
    r = client.get("/api/v1/projects/%s/lines/%s/audio?tempo=1.5" % (pid, lid))
    assert r1.status_code == 200 and r.status_code == 200
    a, b = tmp_path / "a.wav", tmp_path / "b.wav"
    a.write_bytes(r1.content)
    b.write_bytes(r.content)
    sa, sr = read_pcm16_mono(a)
    sb, sr2 = read_pcm16_mono(b)
    assert abs(len(sb) / sr2 - len(sa) / sr / 1.5) < 0.04 * len(sa) / sr
    assert abs(fft_peak_hz(sb, sr2) - fft_peak_hz(sa, sr)) < 1.0
    assert client.get("/api/v1/projects/%s/lines/%s/audio?tempo=1.5" % (pid, lid)).content == r.content
    assert client.get("/api/v1/projects/%s/lines/%s/audio?tempo=9" % (pid, lid)).status_code == 422


def test_tempo_state_has_the_warped_timeline_layout(client, data_dir):
    pid, speech = _project_with_lines(client, data_dir, seconds=1.0)
    tr = client.post("/api/v1/projects/%s/tracks" % pid, json={"type": "voice", "name": "Голоса"}).json()
    for i, line in enumerate(speech):
        client.post("/api/v1/projects/%s/tracks/%s/clips" % (pid, tr["id"]),
                    json={"name": "c%d" % i, "start_time": i * 1.5, "duration": 1.0, "line_id": line["id"],
                          "audio_path": "audio/clips/%s.wav" % line["id"]})
    st0 = client.get("/api/v1/projects/%s/tempo" % pid).json()
    clips = st0["layout"]
    assert clips and all(abs(v["tempo"] - 1.0) < 1e-6 for v in clips.values())
    st = client.put("/api/v1/projects/%s/tempo" % pid, json={"level": "project", "tempo": 1.5}).json()
    for cid, v in st["layout"].items():
        v0 = clips[cid]
        assert abs(v["start"] - v0["start"] / 1.5) < 0.01 and abs(v["duration"] - v0["duration"] / 1.5) < 0.01
        assert abs(v["tempo"] - 1.5) < 1e-6
