"""python -m localplaytts reads ./.env without overriding variables already set."""
from __future__ import annotations

from localplaytts.__main__ import load_dotenv


def test_load_dotenv(tmp_path, monkeypatch):
    env = tmp_path / ".env"
    env.write_text("# c\nLPT_A=1\nexport LPT_B='two'\nLPT_C=\nLPT_SET=file\n", encoding="utf-8")
    for k in ("LPT_A", "LPT_B", "LPT_C"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("LPT_SET", "env")
    load_dotenv(str(env))
    import os
    assert os.environ["LPT_A"] == "1" and os.environ["LPT_B"] == "two"
    assert "LPT_C" not in os.environ and os.environ["LPT_SET"] == "env"
    load_dotenv(str(tmp_path / "missing.env"))  # no file: no error
