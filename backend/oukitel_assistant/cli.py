"""``oukitel-assistant``: build the frontend if needed and serve everything on one port.

    uv run --project backend oukitel-assistant --demo

``--demo`` wires the app with the Simulated Station. The first run walks the onboarding wizard
against its fake Cloud Account (any email and password work); after that the demo Station is
remembered in ``data/demo.sqlite``. The Simulated Station's situations (charging, outage, ...)
can be picked on the main screen. Without ``--demo`` the app would talk to a real Station over
the LAN, which arrives with the LAN gateway ticket.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

import uvicorn

from .app import create_app
from .clock import SystemClock
from .simulated import SimulatedStation

REPO_ROOT = Path(__file__).resolve().parents[2]
FRONTEND_DIR = REPO_ROOT / "frontend"
FRONTEND_INPUTS = ("index.html", "package.json", "package-lock.json", "tsconfig.json", "vite.config.ts", "src", "public")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="oukitel-assistant", description=__doc__.splitlines()[0])
    parser.add_argument("--demo", action="store_true", help="run against a Simulated Station")
    parser.add_argument("--host", default="0.0.0.0", help="address to bind (default: 0.0.0.0)")
    parser.add_argument("--port", type=int, default=8000, help="port to bind (default: 8000)")
    parser.add_argument("--data-dir", type=Path, default=REPO_ROOT / "data", help="where the SQLite database lives")
    parser.add_argument("--no-build", action="store_true", help="serve frontend/dist as is, never run npm")
    args = parser.parse_args(argv)

    if not args.demo:
        print("Only demo mode is available so far. Run with --demo.", file=sys.stderr)
        return 2

    dist = FRONTEND_DIR / "dist"
    if not args.no_build:
        build_frontend_if_stale(FRONTEND_DIR)
    if not (dist / "index.html").is_file():
        print(f"No built frontend in {dist}; the API runs without the UI.", file=sys.stderr)

    clock = SystemClock()
    station = SimulatedStation(clock, load_jitter_w=8)
    station.set_situation("charging")
    app = create_app(
        gateway=station,
        clock=clock,
        db_path=args.data_dir / "demo.sqlite",
        frontend_dist=dist,
        demo=True,
    )
    print(f"Oukitel Assistant (demo) on http://localhost:{args.port}  (other devices: http://<this-pc-ip>:{args.port})")
    uvicorn.run(app, host=args.host, port=args.port, log_level="info")
    return 0


def build_frontend_if_stale(frontend: Path) -> None:
    """Run ``npm ci`` / ``npm run build`` only when the inputs changed since the last build."""
    npm = shutil.which("npm")  # resolves npm.cmd on Windows
    if npm is None:
        print("npm not found; serving the existing frontend build, if any.", file=sys.stderr)
        return
    lock = frontend / "package-lock.json"
    modules = frontend / "node_modules"
    if not modules.is_dir() or (lock.is_file() and _mtime(lock) > _mtime(modules)):
        subprocess.run([npm, "ci"], cwd=frontend, check=True)
        os.utime(modules)  # remember that node_modules now matches the lock file
    built = frontend / "dist" / "index.html"
    newest_input = max(_newest(frontend / name) for name in FRONTEND_INPUTS)
    if not built.is_file() or newest_input > _mtime(built):
        subprocess.run([npm, "run", "build"], cwd=frontend, check=True)


def _mtime(path: Path) -> float:
    return path.stat().st_mtime


def _newest(path: Path) -> float:
    if not path.exists():
        return 0.0
    if path.is_file():
        return _mtime(path)
    return max((_mtime(p) for p in path.rglob("*") if p.is_file()), default=0.0)


if __name__ == "__main__":
    raise SystemExit(main())
