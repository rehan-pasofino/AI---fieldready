"""Server-side session revocation (hardening backlog: JWT revocation).

Two mechanisms, checked on every authenticated request (deps.get_current_user):
- **Denylist** — logout inserts the token's `jti` into `revoked_sessions`, so a
  copied/stolen cookie dies with the session instead of living out its 7 days.
- **Cutoff** — `users.sessions_revoked_before` invalidates every token issued
  before it ("sign out everywhere", deprovisioning). Comes free with the user
  row the request already loads.
"""

from datetime import datetime, timezone

from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import SessionClaims
from app.models import RevokedSession, User


async def revoke_token(db: AsyncSession, claims: SessionClaims) -> None:
    """Denylist one token (logout). Idempotent; prunes expired rows as it goes."""
    now = datetime.now(timezone.utc)
    # Opportunistic prune: rows for tokens that have expired anyway are dead weight
    await db.execute(delete(RevokedSession).where(RevokedSession.expires_at < now))
    if await db.get(RevokedSession, claims.jti) is None:
        db.add(
            RevokedSession(
                jti=claims.jti,
                user_id=claims.user_id,
                org_id=claims.org_id,
                expires_at=claims.expires_at,
            )
        )
    await db.flush()


async def is_token_revoked(db: AsyncSession, claims: SessionClaims, user: User) -> bool:
    """True when the token was individually revoked or predates the user's cutoff."""
    cutoff = user.sessions_revoked_before
    if cutoff is not None and claims.issued_at < cutoff:
        return True
    return await db.get(RevokedSession, claims.jti) is not None


async def revoke_all_for_user(db: AsyncSession, user: User) -> None:
    """Invalidate every existing session for a user (deprovision / sign out everywhere)."""
    user.sessions_revoked_before = datetime.now(timezone.utc)
    await db.flush()
