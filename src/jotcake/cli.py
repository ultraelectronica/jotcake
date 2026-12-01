"""Local launcher for Jotcake."""

from __future__ import annotations

import argparse
import os
import sys

from waitress import serve

from . import create_app

DEFAULT_PORT = 8765


def _default_port() -> int:
    raw = os.environ.get("JOTCAKE_PORT", "").strip()
    if not raw:
        return DEFAULT_PORT
    try:
        port = int(raw)
    except ValueError:
        return DEFAULT_PORT
    return port if 1 <= port <= 65535 else DEFAULT_PORT


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="jotcake",
        description="Run the Jotcake local notebook.",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=_default_port(),
        help=f"Port to listen on (default: {DEFAULT_PORT}).",
    )
    args = parser.parse_args(argv)
    if not 1 <= args.port <= 65535:
        parser.error("--port must be between 1 and 65535")

    app = create_app()
    url = f"http://127.0.0.1:{args.port}"
    print(f"Jotcake is running at {url}")
    print(f"Data file: {app.config['DATABASE']}")
    print("Press Ctrl+C to stop.")

    try:
        serve(app, host="127.0.0.1", port=args.port, threads=4)
    except OSError as exc:
        print(f"Could not start Jotcake on {url}: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nStopped.")
    return 0
