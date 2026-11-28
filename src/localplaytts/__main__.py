from __future__ import annotations

import argparse
import os

from localplaytts.i18n import parse_locale, set_current_locale

from localplaytts import DEFAULT_HOST, DEFAULT_PORT, __version__


def load_dotenv(path: str = ".env") -> None:
    """Read KEY=VALUE lines from ./.env into os.environ (never overrides variables already set)."""
    try:
        with open(path, encoding="utf-8") as fh:
            lines = fh.read().splitlines()
    except OSError:
        return
    from localplaytts.tts.runpod_guard import is_runpod_env_key, offline as _offline

    offline = _offline()
    for raw in lines:
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        if key.startswith("export "):
            key = key[7:].strip()
        value = value.strip().strip('"').strip("'")
        if offline and is_runpod_env_key(key):
            continue  # hard guard: tests/e2e never pick up a Runpod key/endpoint from .env
        if key and value and key not in os.environ:
            os.environ[key] = value


def main(argv: list | None = None) -> None:
    load_dotenv()
    parser = argparse.ArgumentParser(prog="localplaytts", description="LocalPlayTTS API")
    parser.add_argument("--host", default=os.environ.get("LOCALPLAYTTS_HOST", DEFAULT_HOST))
    parser.add_argument("--port", type=int, default=int(os.environ.get("LOCALPLAYTTS_PORT", DEFAULT_PORT)))
    parser.add_argument("--data-dir", default=os.environ.get("LOCALPLAYTTS_DATA_DIR"))
    parser.add_argument("--reload", action="store_true")
    parser.add_argument("--locale", choices=["en", "ru"], default=None,
                        help="UI locale (default: LOCALPLAYTTS_LOCALE or en)")
    args = parser.parse_args(argv)
    set_current_locale(parse_locale(args.locale or os.environ.get("LOCALPLAYTTS_LOCALE") or "en"))
    if args.data_dir:
        os.environ["LOCALPLAYTTS_DATA_DIR"] = args.data_dir
    if args.port in {8787, 5090, 3181, 3182, 3183}:
        raise SystemExit("port %s is reserved; use 41xx (default 4120)" % args.port)
    import uvicorn
    uvicorn.run(
        "localplaytts.api.app:create_app",
        factory=True,
        host=args.host,
        port=args.port,
        reload=args.reload,
    )


if __name__ == "__main__":
    main()
