"""Per-IP rate limiting (slowapi) for abuse-prone endpoints. Spec §13 hardening.

Targeted decorators, not a blanket default: polling endpoints (notifications,
dashboard) must stay unthrottled. The client IP comes from request.client —
correct behind nginx because uvicorn runs with --proxy-headers and nginx
forwards X-Forwarded-For (deploy/nginx-aicg.conf).

Tests: the module-level limiter is mutable — conftest disables it globally
(`limiter.enabled = False`) so suites aren't order-dependent; the dedicated
rate-limit tests re-enable it and reset the in-memory storage.
"""

from fastapi import Request
from fastapi.responses import JSONResponse
from slowapi import Limiter
from slowapi.errors import RateLimitExceeded
from slowapi.util import get_remote_address

from app.core.config import get_settings

# Counters must be shared across uvicorn workers or every limit is ~N× weaker
# (each worker process would keep its own tally). Prod points this at a local
# Redis (RATE_LIMIT_STORAGE_URI=redis://127.0.0.1:6379); dev/tests use
# in-process memory. swallow_errors: a Redis outage degrades to unthrottled
# rather than 500ing every login.
limiter = Limiter(
    key_func=get_remote_address,
    storage_uri=get_settings().rate_limit_storage_uri,
    swallow_errors=True,
    # Scope counters by ENDPOINT, not raw URL path (the default). With the
    # default, every distinct path parameter gets its own counter — e.g.
    # /api/invites/{token} would give each guessed token a fresh allowance,
    # making the token-guessing limit useless. Live-probe verified.
    key_style="function",
)

# One knob per surface, named so the decorators read as policy
AUTH_LIMIT = "20/minute"          # OAuth login/callback — brute-force floor
INVITE_LOOKUP_LIMIT = "30/minute"  # public token lookup — token guessing
INVITE_CREATE_LIMIT = "60/hour"    # member invites — email spam
ORG_CREATE_LIMIT = "20/hour"       # superadmin org creation — runaway automation
SOP_ASK_LIMIT = "20/minute"        # Claude-backed answers — per-org API spend
SOP_GENERATE_LIMIT = "5/minute"    # SOP generation — each call can burn 20k output tokens
CONTACT_CREATE_LIMIT = "60/hour"   # external-contact creation — junk-entry floor
TASK_LOOKUP_LIMIT = "30/minute"    # public task-token lookup — token guessing
TASK_COMPLETE_LIMIT = "10/minute"  # public mark-done POST — abuse floor
BULK_ASSIGN_LIMIT = "30/hour"      # bulk assign — email fan-out floor (≤50 items × ≤10 externals)


def rate_limit_handler(request: Request, exc: RateLimitExceeded) -> JSONResponse:
    """429 in FastAPI's {detail} shape so the frontend error normalizer shows it."""
    return JSONResponse(
        status_code=429,
        content={"detail": f"Too many requests — try again shortly ({exc.detail})."},
    )
