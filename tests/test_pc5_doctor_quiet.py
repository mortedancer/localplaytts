"""pc-run-fixes-5 #5: `manage doctor` must not print the ASR worker's stderr when all is OK.

On the PC doctor printed a harmless pynvml FutureWarning from the worker (pc_run_2711c §11.3).
Now the worker's lines are captured during the probe; they are shown only if the probe fails.
"""
from __future__ import annotations

import logging
import stat
import sys
import textwrap

import pytest

from localplaytts.config import Settings
from localplaytts.ops import doctor
from localplaytts.ops.context import ManageContext
from localplaytts.tts import garble

NOISE = "FutureWarning: The pynvml package is deprecated. Please install nvidia-ml-py instead."

FAKE_FW = textwrap.dedent('''
    import os, sys, types
    sys.stderr.write("%s\\n"); sys.stderr.flush()
    class WhisperModel:
        def __init__(self, *a, **k):
            pass
        def transcribe(self, path, language="ru", beam_size=1):
            if os.environ.get("FAKE_FAIL") == "1":
                raise RuntimeError("модель medium не найдена в кэше")
            return [types.SimpleNamespace(text="")], None
''' % NOISE)


@pytest.fixture(autouse=True)
def _clean():
    garble.reset_state()
    yield
    garble.reset_state()


@pytest.fixture
def ctx(tmp_path, monkeypatch):
    pkgs = tmp_path / "fakepkgs"
    pkgs.mkdir()
    (pkgs / "faster_whisper.py").write_text(FAKE_FW, encoding="utf-8")
    py = tmp_path / "pc-python"
    py.write_text("#!/bin/sh\nexec %s -S \"$@\"\n" % sys.executable, encoding="utf-8")
    py.chmod(py.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    monkeypatch.setenv("PYTHONPATH", str(pkgs))
    data = tmp_path / "data"
    data.mkdir()
    var = tmp_path / "var"
    var.mkdir()
    Settings(data).update({"tts_garble_check_enabled": True, "tts_garble_asr_model": "medium",
                           "tts_garble_asr_python": str(py)})
    c = ManageContext(tmp_path, var_dir=var)
    c.data_dir = data
    return c


def test_ok_probe_prints_nothing_from_the_worker(ctx, capsys, caplog):
    caplog.set_level(logging.DEBUG)
    st, detail = doctor.garble_asr_line(ctx)
    assert st == doctor.OK, detail
    out = capsys.readouterr()
    assert "pynvml" not in out.out and "pynvml" not in out.err
    assert not [r for r in caplog.records if "pynvml" in r.getMessage()]
    assert "pynvml" not in detail
    assert garble._EXTERNAL == {}  # doctor closed its worker


def test_failed_probe_shows_the_worker_stderr_in_the_detail(ctx, capsys, monkeypatch):
    monkeypatch.setenv("FAKE_FAIL", "1")
    st, detail = doctor.garble_asr_line(ctx)
    assert st == doctor.WARN
    assert "модель medium не найдена" in detail and "stderr воркера" in detail
    assert "Traceback" in detail or "RuntimeError" in detail
    assert "pynvml" not in capsys.readouterr().err  # still not dumped raw to the console


def test_logger_is_restored(ctx):
    log = logging.getLogger("localplaytts.garble_asr")
    before = (list(log.handlers), log.propagate)
    doctor.garble_asr_line(ctx)
    assert (list(log.handlers), log.propagate) == before
