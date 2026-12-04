"""Org contact book — external people (no app account) that tasks can go to.

Any member may list and add contacts (anyone can own a meeting and assign);
deletion is admin-only and blocked while a contact still holds task grants.
"""

import logging
import uuid

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, require_admin
from app.api.schemas import (
    CreateExternalContactRequest,
    ExternalContactOut,
    UpdateExternalContactRequest,
)
from app.core.ratelimit import CONTACT_CREATE_LIMIT, limiter
from app.core.responses import ApiResponse, ok
from app.db.base import get_db
from app.models import ExternalContact, User
from app.services import external_contacts as svc
from app.services.external_contacts import ContactError

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/org/contacts", tags=["contacts"])


def _out(contact: ExternalContact) -> dict:
    return ExternalContactOut(
        id=str(contact.id),
        name=contact.name,
        email=contact.email,
        created_at=contact.created_at.isoformat(),
    ).model_dump()


def _normalized_email(email: str) -> str:
    """Normalize + validate; raises HTTPException on bad input."""
    try:
        return svc.normalize_email(email)
    except ContactError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc))


@router.get("", response_model=ApiResponse)
async def list_contacts(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse:
    contacts = await svc.list_contacts(db, user.org_id)
    return ok([_out(c) for c in contacts])


@router.post("", response_model=ApiResponse, status_code=status.HTTP_201_CREATED)
@limiter.limit(CONTACT_CREATE_LIMIT)
async def create_contact(
    body: CreateExternalContactRequest,
    request: Request,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse:
    contact = ExternalContact(
        org_id=user.org_id,
        name=body.name.strip(),
        email=_normalized_email(body.email),
        created_by=user.id,
    )
    db.add(contact)
    try:
        await db.flush()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            "A contact with that email already exists",
        )
    await db.commit()
    return ok(_out(contact))


@router.patch("/{contact_id}", response_model=ApiResponse)
async def update_contact(
    contact_id: uuid.UUID,
    body: UpdateExternalContactRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse:
    contact = await svc.get_contact(db, user.org_id, contact_id)
    if contact is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Contact not found")
    fields = body.model_dump(exclude_unset=True)
    if "name" in fields and fields["name"]:
        contact.name = fields["name"].strip()
    if "email" in fields:
        # Email is the only notification channel — it can be changed, not cleared
        if not (fields["email"] or "").strip():
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST, "A contact needs an email"
            )
        contact.email = _normalized_email(fields["email"])
    try:
        await db.flush()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            "A contact with that email already exists",
        )
    await db.commit()
    return ok(_out(contact))


@router.delete("/{contact_id}", response_model=ApiResponse)
async def delete_contact(
    contact_id: uuid.UUID,
    user: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse:
    contact = await svc.get_contact(db, user.org_id, contact_id)
    if contact is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Contact not found")
    if await svc.has_assignments(db, contact.id):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "This contact still has assigned tasks — unassign them first",
        )
    await db.delete(contact)
    await db.commit()
    return ok({"deleted": str(contact_id)})
