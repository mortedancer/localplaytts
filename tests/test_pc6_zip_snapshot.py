"""§13.6 #7: a project ZIP packs a consistent SQLite snapshot, never raw -wal/-shm files or keys."""
import sqlite3
import zipfile
from pathlib import Path

from localplaytts.storage.zipio import export_project_zip, import_project_zip


def _live_wal_db(path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(str(path))
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA wal_autocheckpoint=0")
    conn.execute("CREATE TABLE lines (id TEXT, text TEXT)")
    conn.execute("CREATE TABLE xai_request_logs (id INTEGER)")
    conn.executemany("INSERT INTO lines VALUES (?, ?)", [("l%d" % i, "реплика %d" % i) for i in range(50)])
    conn.execute("INSERT INTO xai_request_logs VALUES (1)")
    conn.commit()
    return conn  # kept open: the rows live in meta.sqlite-wal, not checkpointed


def test_zip_has_snapshot_not_wal_shm_or_keys(tmp_path):
    proj = tmp_path / "p"
    proj.mkdir()
    conn = _live_wal_db(proj / "meta.sqlite")
    try:
        assert (proj / "meta.sqlite-wal").exists()
        (proj / "runpod_key").write_text("x")
        (proj / "xai_key").write_text("x")
        (proj / ".env.local").write_text("RUNPOD_API_KEY=x")
        (proj / "secrets").mkdir()
        (proj / "secrets" / "runpod_key").write_text("x")
        (proj / "voices").mkdir()
        (proj / "voices" / "a.wav").write_bytes(b"RIFF0000")
        out = export_project_zip(proj, tmp_path / "out.zip", {"name": "p"})
        names = zipfile.ZipFile(out).namelist()
        assert "meta.sqlite" in names and "voices/a.wav" in names
        bad = [n for n in names if n.endswith(("-wal", "-shm", "-journal")) or "key" in n or "secret" in n or ".env" in n]
        assert bad == []
        dest = tmp_path / "imp"
        import_project_zip(out, dest)
        c2 = sqlite3.connect(str(dest / "meta.sqlite"))
        assert c2.execute("SELECT count(*) FROM lines").fetchone()[0] == 50  # WAL content included
        assert c2.execute("PRAGMA journal_mode").fetchone()[0] == "delete"
        c2.close()
        # without the xai log
        out2 = export_project_zip(proj, tmp_path / "out2.zip", {"name": "p"}, include_xai_log=False)
        dest2 = tmp_path / "imp2"
        import_project_zip(out2, dest2)
        c3 = sqlite3.connect(str(dest2 / "meta.sqlite"))
        assert c3.execute("SELECT count(*) FROM xai_request_logs").fetchone()[0] == 0
        assert c3.execute("SELECT count(*) FROM lines").fetchone()[0] == 50
        c3.close()
        # the live db is untouched
        assert conn.execute("SELECT count(*) FROM xai_request_logs").fetchone()[0] == 1
    finally:
        conn.close()


def test_import_skips_side_files_and_keys_from_old_archives(tmp_path):
    z = tmp_path / "old.zip"
    with zipfile.ZipFile(z, "w") as zf:
        zf.writestr("meta.sqlite", b"")
        zf.writestr("meta.sqlite-wal", b"junk")
        zf.writestr("meta.sqlite-shm", b"junk")
        zf.writestr("runpod_key", b"x")
        zf.writestr("data/secrets/xai_key", b"x")
    dest = tmp_path / "d"
    import_project_zip(z, dest)
    got = sorted(str(p.relative_to(dest)) for p in dest.rglob("*") if p.is_file())
    assert got == ["meta.sqlite"]
