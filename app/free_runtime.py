from __future__ import annotations

import os
import signal
import subprocess
import sys
import time


def main() -> int:
    port = os.environ.get("PORT", "8000")
    commands = (
        ("worker", [sys.executable, "-m", "app.worker"]),
        ("cleanup", [sys.executable, "-m", "app.cleanup"]),
        (
            "api",
            [
                sys.executable,
                "-m",
                "uvicorn",
                "app.main:app",
                "--host",
                "0.0.0.0",
                "--port",
                port,
            ],
        ),
    )

    processes: list[tuple[str, subprocess.Popen]] = []
    stopping = False
    exit_code = 0

    def request_shutdown(_signum: int, _frame: object) -> None:
        nonlocal stopping
        stopping = True

    signal.signal(signal.SIGTERM, request_shutdown)
    signal.signal(signal.SIGINT, request_shutdown)

    try:
        for name, command in commands:
            process = subprocess.Popen(command)
            processes.append((name, process))
            print(f"Started {name} process (pid={process.pid})", flush=True)

        while not stopping:
            for name, process in processes:
                status = process.poll()
                if status is not None:
                    print(
                        f"{name} process exited with status {status}; stopping the service",
                        flush=True,
                    )
                    exit_code = status or 1
                    stopping = True
                    break
            time.sleep(0.5)
    finally:
        for _name, process in processes:
            if process.poll() is None:
                process.terminate()

        deadline = time.monotonic() + 10
        for _name, process in processes:
            try:
                process.wait(timeout=max(0.1, deadline - time.monotonic()))
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()

    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
