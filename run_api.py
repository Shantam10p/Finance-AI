"""Start the API server.

    python run_api.py                       # http://127.0.0.1:8100, docs at /docs
    python run_api.py --host 0.0.0.0 --port 8080

On this machine only (the default host) and with no API_KEYS set, it runs without
authentication, for local testing. On any other host, API_KEYS is required.

Settings come from the environment / .env: API_KEYS,
API_DATA_DIR, API_MAX_UPLOAD_MB, API_MAX_FILES, API_WORKERS, API_CORS_ORIGINS, API_DOCS_ENABLED,
and GEMINI_API_KEY for the extraction.
"""

from __future__ import annotations

import argparse
import logging
import os
import socket
import sys

import uvicorn
from dotenv import load_dotenv

from api.settings import PROJECT_ROOT

LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1"}
DEFAULT_PORT = 8100          # not 8000: often taken by Docker or other dev servers


def port_in_use(host: str, port: int) -> bool:
    """True when something already answers on this port (on any local address)."""
    for address in {host if host not in LOCAL_HOSTS else "127.0.0.1", "::1"}:
        family = socket.AF_INET6 if ":" in address else socket.AF_INET
        with socket.socket(family, socket.SOCK_STREAM) as s:
            s.settimeout(0.3)
            try:
                if s.connect_ex((address, port)) == 0:
                    return True
            except OSError:
                pass
    return False


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Run the credit-spreading API.")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--reload", action="store_true", help="Restart on code changes (development).")
    args = parser.parse_args(argv)
    if port_in_use(args.host, args.port):
        sys.exit(f"Port {args.port} is already used by another program. "
                 f"Start on a free port instead, e.g.: python run_api.py --port {args.port + 1}")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(name)s: %(message)s")
    load_dotenv(PROJECT_ROOT / ".env", override=False)
    if not os.getenv("API_KEYS", "").strip() and args.host in LOCAL_HOSTS:
        os.environ["API_AUTH_DISABLED"] = "true"     # reachable from this machine only
    print(f"Open http://{'127.0.0.1' if args.host in LOCAL_HOSTS else args.host}:{args.port}/ in your browser")
    # One process: extraction jobs run in its thread pool and their state lives in API_DATA_DIR.
    uvicorn.run("api.main:create_app", factory=True, host=args.host, port=args.port, reload=args.reload,
                workers=1, proxy_headers=True)


if __name__ == "__main__":
    main()
