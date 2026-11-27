"""Build the optional frontend and serve the API plus static pages."""

from __future__ import annotations

import subprocess
from pathlib import Path

import uvicorn

from src.api import app

ROOT = Path(__file__).resolve().parent
FRONTEND = ROOT / "frontend"


def build_frontend() -> None:
    """Run the frontend build only when the directory exists."""
    if not FRONTEND.is_dir():
        return
    subprocess.run(["npm", "run", "build"], cwd=str(FRONTEND), check=True)


def main() -> None:
    build_frontend()
    uvicorn.run(app, host="127.0.0.1", port=8000, log_level="info")


if __name__ == "__main__":
    main()
