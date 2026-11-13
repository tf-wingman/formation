"""Exercise the actual curses workspace in a PTY for every palette/mode."""

import fcntl
import json
import os
from pathlib import Path
import pty
import select
import struct
import subprocess
import sys
import termios
import time

base = os.environ["WINGMAN_TEST_URL"]
results = []
artifacts = Path(os.environ["WINGMAN_TEST_ARTIFACTS"]).expanduser().resolve()
artifacts.mkdir(parents=True, exist_ok=True)
for theme in ["normal", "solarized", "monokai"]:
    for mode in ["light", "dark"]:
        master, slave = pty.openpty()
        fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 30, 120, 0, 0))
        environment = {
            **os.environ,
            "TERM": "xterm-256color",
            "WINGMAN_TASKS_CONFIG": str(artifacts / "terminal-config.json"),
        }
        process = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "wingman_tasks.cli",
                "--url",
                base,
                "--theme",
                theme,
                "--mode",
                mode,
                "ui",
            ],
            stdin=slave,
            stdout=slave,
            stderr=slave,
            env=environment,
        )
        os.close(slave)
        output = b""
        deadline = time.monotonic() + 15
        try:
            while (
                time.monotonic() < deadline
                and b"All writes recorded as human" not in output
            ):
                if select.select([master], [], [], 0.2)[0]:
                    try:
                        output += os.read(master, 65536)
                    except OSError:
                        break
            assert b"All writes recorded as human" in output, output.decode(
                errors="replace"
            )
            assert theme.title().encode() + b" / " + mode.encode() in output
            assert b"\x1b[" in output and b"Traceback" not in output
            os.write(master, b"2")
            time.sleep(0.15)
            os.write(master, b"3")
            time.sleep(0.15)
            os.write(master, b"1")
            time.sleep(0.15)
            os.write(master, b"q")
            deadline = time.monotonic() + 10
            while process.poll() is None and time.monotonic() < deadline:
                if select.select([master], [], [], 0.1)[0]:
                    try:
                        output += os.read(master, 65536)
                    except OSError:
                        break
            process.wait(timeout=2)
            assert process.returncode == 0, process.returncode
            results.append(
                {
                    "theme": theme,
                    "mode": mode,
                    "started": True,
                    "navigation": True,
                    "exit": 0,
                }
            )
            print("PASS terminal", theme, mode, flush=True)
        finally:
            if process.poll() is None:
                process.kill()
                process.wait(timeout=5)
            os.close(master)
(artifacts / "terminal-acceptance.json").write_text(json.dumps(results, indent=2))
