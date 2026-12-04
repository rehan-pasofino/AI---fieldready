"""Schedule ingestion — subprocess wrapper around ingest_cli.py (MPXJ).

MPXJ needs a JVM; running it in-process would put a JVM inside every uvicorn
worker. Instead the proven CLI runs in its own short-lived process (the
ocrmypdf pattern in doc_parser) and we read back its --json output. Callers
offload via asyncio.to_thread — this module is synchronous.

System dep: a Java runtime (prod: `apt install default-jre-headless`;
dev mac: `brew install openjdk`, keg-only → JAVA_HOME injected below).
"""

import json
import logging
import os
import subprocess
import sys
import tempfile
from pathlib import Path

logger = logging.getLogger(__name__)

INGEST_CLI = Path(__file__).resolve().parent / "ingest_cli.py"
ALLOWED_SCHEDULE_EXTENSIONS = {".mpp", ".xml", ".mpx"}
MAX_SCHEDULE_BYTES = 25 * 1024 * 1024  # .mpp files run 100s of KB; generous cap
INGEST_TIMEOUT_SECONDS = 120  # JVM cold start + parse; real client files take ~5s

# Homebrew's openjdk is keg-only (not on PATH); prod apt java needs no help.
_JAVA_HOME_FALLBACKS = [
    "/opt/homebrew/opt/openjdk/libexec/openjdk.jdk/Contents/Home",
    "/usr/local/opt/openjdk/libexec/openjdk.jdk/Contents/Home",
]


class IngestError(Exception):
    """Schedule file could not be ingested — message is user-facing."""


def _env_with_java() -> dict:
    env = dict(os.environ)
    if not env.get("JAVA_HOME"):
        for home in _JAVA_HOME_FALLBACKS:
            if Path(home).exists():
                env["JAVA_HOME"] = home
                break
    return env


def validate_schedule_upload(filename: str, size: int) -> str:
    """Extension + size gate for uploads. Returns the normalized extension."""
    ext = Path(filename or "").suffix.lower()
    if ext not in ALLOWED_SCHEDULE_EXTENSIONS:
        raise IngestError(
            "Unsupported schedule type. Upload an MS Project file "
            "(.mpp, MSPDI .xml, or .mpx)."
        )
    if size > MAX_SCHEDULE_BYTES:
        raise IngestError("Schedule file is too large (max 25 MB).")
    return ext


def ingest_schedule(
    file_path: str | Path,
    week_ending: str,
    milestone_ids: list[int] | None = None,
    lookahead_days: int = 7,
    week_start: str | None = None,
) -> dict:
    """Run the CLI on a schedule file → the ingest JSON dict.

    Blocking (subprocess + JVM start) — call via asyncio.to_thread.
    Raises IngestError with a user-facing message on any failure.
    """
    file_path = Path(file_path)
    if not file_path.exists():
        raise IngestError("Schedule file not found on the server.")

    fd, out_path = tempfile.mkstemp(suffix=".json")
    os.close(fd)
    cmd = [
        sys.executable, str(INGEST_CLI), str(file_path),
        "--week-ending", week_ending,
        "--lookahead", str(lookahead_days),
        "--json", out_path,
    ]
    if milestone_ids:
        cmd += ["--milestones", ",".join(str(i) for i in milestone_ids)]
    if week_start:
        # Custom report window — otherwise the CLI assumes end − 6 days
        cmd += ["--week-start", week_start]

    try:
        proc = subprocess.run(
            cmd, capture_output=True, text=True,
            timeout=INGEST_TIMEOUT_SECONDS, env=_env_with_java(),
        )
        if proc.returncode != 0:
            tail = (proc.stderr or proc.stdout or "").strip().splitlines()[-3:]
            logger.error("WCR ingest failed for %s: %s", file_path.name, tail)
            if "Unable to locate a Java Runtime" in (proc.stderr or ""):
                raise IngestError(
                    "Schedule parsing is unavailable — no Java runtime installed "
                    "on the server. Ask your administrator to install it."
                )
            raise IngestError(
                "Could not read that file as a Microsoft Project schedule. "
                "Export it as .mpp or MSPDI .xml and try again."
            )
        with open(out_path) as f:
            return json.load(f)
    except subprocess.TimeoutExpired:
        raise IngestError("Schedule parsing timed out — the file may be corrupt.")
    finally:
        Path(out_path).unlink(missing_ok=True)
