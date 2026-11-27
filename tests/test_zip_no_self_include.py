"""Project ZIP must not pack <project>/exports/ (older archives, renders) or the archive being written."""
from __future__ import annotations

import zipfile

from localplaytts.storage.zipio import export_project_zip


def _project(tmp_path):
    proj = tmp_path / "proj"
    (proj / "audio").mkdir(parents=True)
    (proj / "audio" / "l1.wav").write_bytes(b"RIFF....WAVE")
    (proj / "meta.json").write_text("{}", encoding="utf-8")
    (proj / "exports").mkdir()
    (proj / "exports" / "project-old.zip").write_bytes(b"x" * 4096)
    (proj / "exports" / "mix.wav").write_bytes(b"RIFF....WAVE")
    return proj


def test_zip_inside_exports_does_not_contain_itself_or_exports(tmp_path):
    proj = _project(tmp_path)
    dest = proj / "exports" / "project-p1.zip"
    for _ in range(3):  # repeated exports must not grow
        export_project_zip(proj, dest, {"format": "localplaytts-project"})
        names = zipfile.ZipFile(dest).namelist()
        assert not any(n.startswith("exports/") for n in names), names
        assert "audio/l1.wav" in names and "meta.json" in names
    size = dest.stat().st_size
    export_project_zip(proj, dest, {"format": "localplaytts-project"})
    assert dest.stat().st_size == size


def test_zip_dest_elsewhere_in_project_is_skipped(tmp_path):
    proj = _project(tmp_path)
    dest = proj / "backup.zip"
    export_project_zip(proj, dest, {"format": "localplaytts-project"})
    export_project_zip(proj, dest, {"format": "localplaytts-project"})
    assert "backup.zip" not in zipfile.ZipFile(dest).namelist()
