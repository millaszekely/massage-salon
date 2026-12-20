"""A Masszázs Szalon helyi komponenseinek indítása."""

from __future__ import annotations

import os
import signal
import subprocess
import sys
from pathlib import Path


BASE_DIR = Path(__file__).resolve().parent
processes: list[subprocess.Popen] = []


def start_process(command: list[str]) -> subprocess.Popen:
    """Elindít egy alkomponenst a projekt gyökérkönyvtárában."""

    process = subprocess.Popen(command, cwd=BASE_DIR)
    processes.append(process)
    return process


def stop_processes() -> None:
    """Szabályosan leállítja az indított alfolyamatokat."""

    for process in processes:
        if process.poll() is None:
            process.terminate()

    for process in processes:
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()


def signal_handler(signum: int, frame: object) -> None:
    del signum, frame
    stop_processes()
    raise SystemExit(0)


def main() -> int:
    signal.signal(signal.SIGINT, signal_handler)
    signal.signal(signal.SIGTERM, signal_handler)

    python = sys.executable

    start_process([
        python,
        "-m",
        "uvicorn",
        "backend.main:app",
        "--host",
        "127.0.0.1",
        "--port",
        "8000",
        "--reload",
    ])
    start_process([
        python,
        "-m",
        "streamlit",
        "run",
        "frontend/app.py",
        "--server.address",
        "127.0.0.1",
        "--server.port",
        "8501",
    ])

    if os.getenv("NEON_API_KEY") and os.getenv("NEON_PROJECT_ID"):
        start_process([python, "-m", "maintenance"])
        maintenance_status = "elindítva"
    else:
        maintenance_status = "kihagyva (a Neon környezetváltozók nincsenek beállítva)"

    print("Backend: http://127.0.0.1:8000")
    print("Frontend: http://127.0.0.1:8501")
    print(f"Karbantartó ellenőrzés: {maintenance_status}")
    print("Leállítás: Ctrl+C")

    try:
        while True:
            failed = [process for process in processes if process.poll() is not None]
            if failed:
                exit_code = min(
                    process.returncode if process.returncode is not None else 1
                    for process in failed
                )
                print("A rendszer egyik folyamata leállt.")
                return exit_code

            signal.pause()
    finally:
        stop_processes()


if __name__ == "__main__":
    raise SystemExit(main())