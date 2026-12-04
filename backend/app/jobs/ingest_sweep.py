"""Ingest sweep — cron entrypoint (see deploy/ingest-sweep.sh).

Every 15 min: retry due/stuck ingest jobs (failures heal without a human).
Daily (--reconcile): also list each connected user's recent Fireflies
transcripts and enqueue any meeting the webhook never delivered — closing the
notify-once hole (stale URLs, outages) within a day.
"""

import asyncio
import logging
import sys

from app.services.ingest_jobs import reconcile_recent, run_due_jobs


async def main() -> None:
    ran = await run_due_jobs()
    enqueued = 0
    if "--reconcile" in sys.argv:
        enqueued = await reconcile_recent()
        # Newly reconciled jobs are due immediately — run them this pass
        if enqueued:
            ran += await run_due_jobs()
    print(f"ingest-sweep: {ran} job(s) run, {enqueued} reconciled")


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    asyncio.run(main())
