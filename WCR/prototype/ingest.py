"""Subprocess wrapper around ../wcr_ingest.py — keeps MPXJ's JVM out of the app process.

Mirrors the main app's ocrmypdf pattern: the proven CLI runs in its own process
with a timeout, we read back the --json output. JAVA_HOME is injected for the
Homebrew keg-only openjdk so the demo works without shell profile changes.
"""

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

PROTO_DIR = Path(__file__).resolve().parent
INGEST_CLI = PROTO_DIR.parent / "wcr_ingest.py"
PYTHON = PROTO_DIR / ".venv" / "bin" / "python"

_JAVA_HOMES = [
    "/opt/homebrew/opt/openjdk/libexec/openjdk.jdk/Contents/Home",  # brew (Apple Silicon)
    "/usr/local/opt/openjdk/libexec/openjdk.jdk/Contents/Home",     # brew (Intel)
]
INGEST_TIMEOUT_SECONDS = 120  # JVM cold start + parse; real files run in ~5s


class IngestError(Exception):
    """Schedule file could not be ingested."""


def _env_with_java() -> dict:
    env = dict(os.environ)
    if not env.get("JAVA_HOME"):
        for home in _JAVA_HOMES:
            if Path(home).exists():
                env["JAVA_HOME"] = home
                break
    return env


def ingest_schedule(
    file_path: str | Path,
    week_ending: str,
    milestone_ids: list[int] | None = None,
    lookahead_days: int = 7,
) -> dict:
    """Run the proven CLI on a .mpp/.xml/.mpx file → the ingest JSON dict.

    Raises IngestError with a user-facing message on any failure.
    """
    file_path = Path(file_path)
    if not file_path.exists():
        raise IngestError(f"Schedule file not found: {file_path.name}")

    fd, out_path = tempfile.mkstemp(suffix=".json")
    os.close(fd)
    cmd = [
        str(PYTHON if PYTHON.exists() else sys.executable),
        str(INGEST_CLI),
        str(file_path),
        "--week-ending", week_ending,
        "--lookahead", str(lookahead_days),
        "--json", out_path,
    ]
    if milestone_ids:
        cmd += ["--milestones", ",".join(str(i) for i in milestone_ids)]

    try:
        proc = subprocess.run(
            cmd, capture_output=True, text=True,
            timeout=INGEST_TIMEOUT_SECONDS, env=_env_with_java(),
        )
        if proc.returncode != 0:
            tail = (proc.stderr or proc.stdout or "").strip().splitlines()[-3:]
            raise IngestError(
                "Could not read the schedule file. "
                "Is it a Microsoft Project file (.mpp / MSPDI .xml)? "
                f"Details: {' | '.join(tail) or 'no output'}"
            )
        with open(out_path) as f:
            return json.load(f)
    except subprocess.TimeoutExpired:
        raise IngestError("Schedule parsing timed out — the file may be corrupt.")
    finally:
        Path(out_path).unlink(missing_ok=True)
