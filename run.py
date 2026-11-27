"""Build the optional frontend and serve the API plus static pages."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import uvicorn
from fastapi.staticfiles import StaticFiles

from src.api import app

ROOT = Path(__file__).resolve().parent
FRONTEND = ROOT / "frontend"


def npm_command() -> str:
    """Resolve npm through PATH, including platform-specific executables."""
    executable = shutil.which("npm")
    if executable is None:
        raise RuntimeError("npm is required to build the frontend")
    return executable


def build_frontend() -> Path | None:
    """Install dependencies, build the frontend, and return the dist path."""
    if not FRONTEND.is_dir():
        return None
    npm = npm_command()
    if not (FRONTEND / "node_modules").is_dir():
        subprocess.run([npm, "install", "--no-audit", "--no-fund"], cwd=str(FRONTEND), check=True)
    subprocess.run([npm, "run", "build"], cwd=str(FRONTEND), check=True)
    dist = FRONTEND / "dist"
    return dist if dist.is_dir() else None


def main() -> None:
    dist = build_frontend()
    if dist is not None:
        app.mount("/", StaticFiles(directory=str(dist), html=True), name="static")
    uvicorn.run(app, host="127.0.0.1", port=8000, log_level="info")


if __name__ == "__main__":
    main()
