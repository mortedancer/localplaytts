"""pc-run-fixes-5 #6: no module of ours may carry a stdlib name.

pc_run_2711c §9: the ASR worker ran as a script, its folder became sys.path[0] and our
tts/queue.py shadowed the stdlib ``queue`` («No module named 'localplaytts'»).  queue.py was
renamed in pc-run-fixes-4; secrets.py (stdlib ``secrets``) is renamed to secret_store.py here.
"""
from __future__ import annotations

import sys
from pathlib import Path

import localplaytts

PKG = Path(localplaytts.__file__).resolve().parent


def _modules():
    for path in PKG.rglob("*.py"):
        if "__pycache__" in path.parts:
            continue
        name = path.stem
        if name == "__init__":
            if path.parent != PKG:
                yield path.parent.name, path.parent
            continue
        yield name, path


def test_no_package_module_shadows_a_stdlib_module():
    std = set(sys.stdlib_module_names)
    bad = sorted(str(p.relative_to(PKG)) for name, p in _modules() if name in std)
    assert bad == [], "rename these, they shadow stdlib modules: %s" % bad


def test_the_scan_sees_the_whole_package():
    names = {n for n, _ in _modules()}
    assert {"secret_store", "generation_queue", "garble", "asrworker", "garble_asr_worker"} <= names
    assert "secrets" not in names and "queue" not in names


def test_secret_store_keeps_data_secrets_paths(tmp_path):
    from localplaytts.config import Settings
    from localplaytts.secret_store import SecretStore

    layout = Settings(tmp_path).layout
    store = SecretStore(layout)
    assert layout.secrets_dir == tmp_path / "secrets"
    assert store.layout.secrets_dir.name == "secrets"
