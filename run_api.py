"""Start the API server.

    python run_api.py                       # http://127.0.0.1:8000, docs at /docs
    python run_api.py --host 0.0.0.0 --port 8080

Settings come from the environment / .env: API_KEYS (required unless API_AUTH_DISABLED=true),
API_DATA_DIR, API_MAX_UPLOAD_MB, API_MAX_FILES, API_WORKERS, API_CORS_ORIGINS, API_DOCS_ENABLED,
and GEMINI_API_KEY for the extraction.
"""

from __future__ import annotations

import argparse
import logging

import uvicorn


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Run the credit-spreading API.")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--reload", action="store_true", help="Restart on code changes (development).")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(name)s: %(message)s")
    # One process: extraction jobs run in its thread pool and their state lives in API_DATA_DIR.
    uvicorn.run("api.main:create_app", factory=True, host=args.host, port=args.port, reload=args.reload,
                workers=1, proxy_headers=True)


if __name__ == "__main__":
    main()
