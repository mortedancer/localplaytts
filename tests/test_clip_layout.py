"""Voice clips are laid out in play order, not per-track append."""
from __future__ import annotations

import time
import wave
from pathlib import Path
from typing import Optional

import pytest
from fastapi.testclient import TestClient


def _wait(client: TestClient, job_id: str) -> dict:
    body: dict = {}
    for _ in range(80):
        body = client.get("/api/v1/jobs/%s" % job_id).json()
        if body.get("status") in {"done", "error", "cancelled"}:
            return body
        time.sleep(0.05)
    return body


def _speech_clips(client: TestClient, pid: str):
    tracks = client.get("/api/v1/projects/%s/tracks" % pid).json()
    clips = []
    for tr in tracks:
        if tr.get("type") != "voice":
            continue
        for c in tr.get("clips") or []:
            clips.append({**c, "track_name": tr.get("name"), "character_id": tr.get("character_id")})
    clips.sort(key=lambda c: float(c["start_time"]))
    return clips, tracks


def test_clips_follow_line_order_not_track_append(client):
    pid = client.post("/api/v1/projects", json={"name": "Раскладка АБА"}).json()["id"]
    # Two characters alternating: A, B, A — used to overlap near t=0 when
    # each clip was appended only on its own track.
    res = client.post(
        "/api/v1/projects/%s/import" % pid,
        data={"text": "Анна: Первый абзац речи.\nБорис: Ответ Бориса здесь.\nАнна: Финал Анны, третий.\n", "fmt": "txt"},
    )
    assert res.status_code == 200, res.text
    lines = client.get("/api/v1/projects/%s/lines" % pid).json()
    speech = [ln for ln in lines if ln.get("character_id")]
    assert len(speech) == 3
    job = client.post(
        "/api/v1/projects/%s/generate" % pid,
        json={"scope": "project", "target_ids": [], "force": True},
    ).json()
    assert _wait(client, job["id"])["status"] == "done", job

    clips, tracks = _speech_clips(client, pid)
    assert len(clips) == 3
    # Two voice tracks (Анна, Борис)
    voice = [t for t in tracks if t.get("type") == "voice"]
    assert len(voice) == 2
    ends = []
    prev_end = 0.0
    for i, c in enumerate(clips):
        start = float(c["start_time"])
        dur = float(c["duration"])
        assert dur > 0
        if i:
            assert start + 1e-6 >= prev_end, "clip %s overlaps previous (start=%s prev_end=%s)" % (i, start, prev_end)
            # default gap 0.3 s unless a pause tag was present
            assert start - prev_end >= 0.29
        ends.append(start + dur)
        prev_end = start + dur
    # Line order: Anna, Boris, Anna — first and third clips share a track
    chars = [c["character_id"] for c in clips]
    assert chars[0] == chars[2] and chars[0] != chars[1]


def test_pause_tag_is_used_as_gap(client):
    pid = client.post("/api/v1/projects", json={"name": "Пауза"}).json()["id"]
    text = "Анна: Раз два три [пауза:1.2]\nБорис: Четыре пять шесть\n"
    assert client.post("/api/v1/projects/%s/import" % pid, data={"text": text, "fmt": "txt"}).status_code == 200
    # Keep the pause tag on the first line after import (parser may strip).
    lines = [ln for ln in client.get("/api/v1/projects/%s/lines" % pid).json() if ln.get("character_id")]
    first = lines[0]
    client.patch(
        "/api/v1/projects/%s/lines/%s" % (pid, first["id"]),
        json={"marked_text": (first.get("marked_text") or first["original_text"]) + " [пауза:1.2]"},
    )
    job = client.post(
        "/api/v1/projects/%s/generate" % pid,
        json={"scope": "project", "target_ids": [], "force": True},
    ).json()
    assert _wait(client, job["id"])["status"] == "done"
    clips, _ = _speech_clips(client, pid)
    assert len(clips) == 2
    gap = float(clips[1]["start_time"]) - (float(clips[0]["start_time"]) + float(clips[0]["duration"]))
    assert abs(gap - 1.2) < 0.05, gap


def test_manual_position_survives_regeneration(client):
    pid = client.post("/api/v1/projects", json={"name": "Ручная позиция"}).json()["id"]
    client.post(
        "/api/v1/projects/%s/import" % pid,
        data={"text": "Анна: Альфа текст.\nБорис: Бета текст.\nАнна: Гамма текст.\n", "fmt": "txt"},
    )
    job = client.post(
        "/api/v1/projects/%s/generate" % pid,
        json={"scope": "project", "target_ids": [], "force": True},
    ).json()
    assert _wait(client, job["id"])["status"] == "done"
    clips, _ = _speech_clips(client, pid)
    target = clips[1]
    patched = client.patch(
        "/api/v1/projects/%s/clips/%s" % (pid, target["id"]),
        json={"start_time": 99.0},
    )
    assert patched.status_code == 200, patched.text
    line_id = target["line_id"]
    job2 = client.post(
        "/api/v1/projects/%s/generate" % pid,
        json={"scope": "line", "target_ids": [line_id], "force": True},
    ).json()
    assert _wait(client, job2["id"])["status"] == "done"
    again = client.get("/api/v1/projects/%s/clips/%s" % (pid, target["id"]))
    # There is no GET-by-id for a single clip; read from the list.
    clips2, _ = _speech_clips(client, pid)
    moved = next(c for c in clips2 if c["id"] == target["id"])
    assert abs(float(moved["start_time"]) - 99.0) < 1e-6
    assert float(moved["duration"]) > 0


def test_relayout_restores_play_order(client):
    pid = client.post("/api/v1/projects", json={"name": "Перераскладка"}).json()["id"]
    client.post(
        "/api/v1/projects/%s/import" % pid,
        data={"text": "Анна: Один текст.\nБорис: Два текст.\nАнна: Три текст.\n", "fmt": "txt"},
    )
    job = client.post(
        "/api/v1/projects/%s/generate" % pid,
        json={"scope": "project", "target_ids": [], "force": True},
    ).json()
    assert _wait(client, job["id"])["status"] == "done"
    clips, _ = _speech_clips(client, pid)
    # Scramble
    client.patch("/api/v1/projects/%s/clips/%s" % (pid, clips[0]["id"]), json={"start_time": 10})
    client.patch("/api/v1/projects/%s/clips/%s" % (pid, clips[1]["id"]), json={"start_time": 0})
    client.patch("/api/v1/projects/%s/clips/%s" % (pid, clips[2]["id"]), json={"start_time": 1})
    res = client.post("/api/v1/projects/%s/tracks/relayout" % pid, json={"gap_sec": 0.3})
    assert res.status_code == 200, res.text
    clips2, _ = _speech_clips(client, pid)
    assert [c["line_id"] for c in clips2] == [c["line_id"] for c in clips]
    prev_end = 0.0
    for i, c in enumerate(clips2):
        start = float(c["start_time"])
        if i:
            assert start + 1e-6 >= prev_end
            assert abs((start - prev_end) - 0.3) < 0.05
        else:
            assert abs(start) < 1e-6
        prev_end = start + float(c["duration"])


def test_duration_change_ripples_following_clips(client):
    pid = client.post("/api/v1/projects", json={"name": "Рябь длительности"}).json()["id"]
    client.post(
        "/api/v1/projects/%s/import" % pid,
        data={"text": "Анна: Один текст.\nБорис: Два текст.\nАнна: Три текст.\n", "fmt": "txt"},
    )
    job = client.post(
        "/api/v1/projects/%s/generate" % pid,
        json={"scope": "project", "target_ids": [], "force": True},
    ).json()
    assert _wait(client, job["id"])["status"] == "done"
    clips, _ = _speech_clips(client, pid)
    assert len(clips) == 3
    first = clips[0]
    store = client.app.state.store
    line = store.get_line(pid, first["line_id"])
    # Stretch the first clip well past the old neighbours.
    store.upsert_line_clip(pid, line, duration_sec=20.0)
    clips2, _ = _speech_clips(client, pid)
    assert abs(float(clips2[0]["duration"]) - 20.0) < 1e-6
    assert abs(float(clips2[0]["start_time"]) - float(first["start_time"])) < 1e-6
    prev_end = 0.0
    chars = []
    for i, c in enumerate(clips2):
        start = float(c["start_time"])
        end = start + float(c["duration"])
        if i:
            assert start + 1e-6 >= prev_end, "overlap after duration change: %s vs %s" % (start, prev_end)
        prev_end = end
        chars.append(c["character_id"])
    assert chars[0] == chars[2] and chars[0] != chars[1]
    assert prev_end >= 20.0 + float(clips2[1]["duration"]) + float(clips2[2]["duration"])


# ----- live xAI fixture (Вишнёвый сад, 20 lines, 264 s of CustomVoice audio) -----

FIXTURE_DIR = Path(__file__).parent / "fixtures"  # the WAVs from the live run are not published
FIXTURE_JSON = FIXTURE_DIR / "xai_full_vishnevy_sad_fixture.json"
SOURCE_TXT = FIXTURE_DIR / "source_vishnevy_sad_fragment.txt"
CUSTOMVOICE_WAVS = FIXTURE_DIR / "lines_customvoice"


def _norm_text(value: str) -> str:
    return " ".join((value or "").replace("\u0301", "").split())


def _speaker_from_fixture_line(item: dict) -> Optional[str]:
    marked = (item.get("marked_text") or "").lstrip()
    original = (item.get("original_text") or "").lstrip()
    if marked.startswith("[stage_direction") or original[:1].islower() is False and marked.startswith("["):
        if "stage_direction" in marked[:40]:
            return None
    head = marked.split(".", 1)[0].replace("\u0301", "").strip()
    # Drop a leading stage-like remnant; known characters in this fixture:
    for name in ("Лопахин", "Дуняша", "Епиходов"):
        if head.startswith(name):
            return name
    if "stage_direction" in marked:
        return None
    return None


def _wav_duration(path: Path) -> float:
    with wave.open(str(path), "rb") as wf:
        rate = wf.getframerate()
        return wf.getnframes() / float(rate) if rate else 0.0


def _load_fixture_rows() -> list:
    import json
    raw = json.loads(FIXTURE_JSON.read_text(encoding="utf-8"))
    content = json.loads(raw["response"]["choices"][0]["message"]["content"])
    rows = []
    for item in content["lines"]:
        wav = CUSTOMVOICE_WAVS / ("%s.wav" % item["id"])
        dur = _wav_duration(wav) if wav.is_file() else None
        rows.append({
            "id": item["id"],
            "original_text": item.get("original_text") or "",
            "marked_text": item.get("marked_text") or "",
            "speaker": _speaker_from_fixture_line(item),
            "duration": dur,
        })
    return rows


def _assert_packed(clips: list, *, min_total: float, expected_order: list):
    assert [c["line_id"] for c in clips] == expected_order
    prev_end = 0.0
    overlaps = 0
    by_char = {}
    for i, c in enumerate(clips):
        start = float(c["start_time"])
        end = start + float(c["duration"])
        if i:
            if start + 1e-6 < prev_end:
                overlaps += 1
        cid = c.get("character_id")
        if cid in by_char and start + 1e-6 < by_char[cid]:
            overlaps += 1
        # cross-character: already covered by the global prev_end check
        by_char[cid] = end
        prev_end = end
    assert overlaps == 0, "expected 0 overlaps, got %s (old bug was 40)" % overlaps
    total = prev_end
    assert total >= min_total, "timeline too short: %.2fs (old bug ~115s, expected >= %.2fs)" % (total, min_total)
    return total


def test_fixture_vishnevy_sad_zero_overlaps_and_length(client):
    pytest.importorskip("wave")
    if not FIXTURE_JSON.is_file() or not SOURCE_TXT.is_file() or not CUSTOMVOICE_WAVS.is_dir():
        pytest.skip("live-run CustomVoice WAVs are not in the repo (tests/fixtures/lines_customvoice)")
    rows = _load_fixture_rows()
    assert len(rows) == 20
    assert all(r["duration"] and r["duration"] > 0 for r in rows)
    sum_dur = sum(r["duration"] for r in rows)
    assert abs(sum_dur - 264.32) < 0.2  # CustomVoice wavs from the live run

    pid = client.post("/api/v1/projects", json={"name": "Вишнёвый сад (фикстура раскладки)"}).json()["id"]
    imported = client.post(
        "/api/v1/projects/%s/import" % pid,
        data={"text": SOURCE_TXT.read_text(encoding="utf-8"), "fmt": "txt"},
    )
    assert imported.status_code == 200, imported.text
    lines = client.get("/api/v1/projects/%s/lines" % pid).json()
    assert len(lines) == 20

    # Local txt import often leaves "Имя. текст" without a character; assign from the fixture.
    # Since ui-markup the local parser understands "Имя. текст" and may already have created
    # the speakers (and stripped the name from original_text) — reuse them, match both forms.
    existing = {c["name"]: c["id"] for c in client.get("/api/v1/projects/%s/characters" % pid).json()}
    names = {}
    for speaker in ("Дуняша", "Лопахин", "Епиходов"):
        if speaker in existing:
            names[speaker] = existing[speaker]
            continue
        ch = client.post("/api/v1/projects/%s/characters" % pid, json={"name": speaker})
        assert ch.status_code == 201, ch.text
        names[speaker] = ch.json()["id"]

    import re as _re
    by_norm = {}
    for r in rows:
        by_norm[_norm_text(r["original_text"])] = r
        by_norm.setdefault(_norm_text(_re.sub(r"^[А-ЯЁ][а-яё]+(?: \([^)]*\))?\.\s+", "", r["original_text"])), r)
    store = client.app.state.store
    matched = []
    for ln in store.iter_lines_in_play_order(pid):
        row = by_norm.get(_norm_text(ln.get("original_text") or ""))
        assert row is not None, "imported line not in fixture: %r" % (ln.get("original_text"),)
        cid = names.get(row["speaker"]) if row["speaker"] else None
        patched = store.update_line(pid, ln["id"], {
            "character_id": cid,
            "marked_text": row["marked_text"],
        })
        matched.append((patched, row))

    # Out-of-order upsert (last line first) used to leave later clips at t=0.
    for patched, row in reversed(matched):
        store.upsert_line_clip(pid, patched, duration_sec=row["duration"])

    clips, tracks = _speech_clips(client, pid)
    # Include clips on character-less "Ремарка" tracks too — _speech_clips already takes all voice tracks.
    all_clips = []
    for tr in tracks:
        if tr.get("type") != "voice":
            continue
        for c in tr.get("clips") or []:
            all_clips.append({**c, "character_id": tr.get("character_id")})
    all_clips.sort(key=lambda c: (float(c["start_time"]), int(c.get("order") or 0)))
    assert len(all_clips) == 20

    # Distinct characters must sit on distinct tracks.
    voice = [t for t in tracks if t.get("type") == "voice" and t.get("character_id")]
    assert {t["name"] for t in voice} >= {"Дуняша", "Лопахин", "Епиходов"}

    expected_order = [ln["id"] for ln, _ in matched]
    gaps = 0.3 * 19
    total = _assert_packed(all_clips, min_total=sum_dur, expected_order=expected_order)
    assert abs(total - (sum_dur + gaps)) < 0.15
    # The live bug ended at ~115 s while 264 s of audio overlapped.
    assert total > 200

    # Changing duration of an early line must ripple without creating overlaps.
    early, early_row = matched[1]
    store.upsert_line_clip(pid, early, duration_sec=early_row["duration"] + 12.0)
    clips2 = []
    for tr in store.list_tracks(pid):
        if tr.get("type") != "voice":
            continue
        for c in tr.get("clips") or []:
            clips2.append({**c, "character_id": tr.get("character_id")})
    clips2.sort(key=lambda c: float(c["start_time"]))
    _assert_packed(clips2, min_total=sum_dur + 12.0, expected_order=expected_order)
