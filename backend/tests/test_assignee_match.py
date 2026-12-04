"""Unit tests for the conservative action-item assignee matcher."""

import uuid

from app.models import AuthProvider, User, UserRole
from app.services.assignee_match import suggest_assignee


def _user(name: str, email: str) -> User:
    u = User(
        org_id=uuid.uuid4(),
        email=email,
        name=name,
        auth_provider=AuthProvider.microsoft,
        provider_id="x",
        role=UserRole.member,
    )
    u.id = uuid.uuid4()
    return u


PRIYA = _user("Priya Sharma", "user@example.com")
JOHN = _user("John Smith", "user@example.com")
PRIYA_K = _user("Priya Kapoor", "user@example.com")


def test_exact_full_name_matches():
    assert suggest_assignee("Priya Sharma", [PRIYA, JOHN]) is PRIYA
    assert suggest_assignee("  priya   sharma ", [PRIYA, JOHN]) is PRIYA  # normalized


def test_unique_first_name_matches():
    assert suggest_assignee("Priya", [PRIYA, JOHN]) is PRIYA
    assert suggest_assignee("john", [PRIYA, JOHN]) is JOHN


def test_email_local_part_matches():
    assert suggest_assignee("jsmith", [PRIYA, JOHN]) is JOHN


def test_ambiguous_first_name_yields_none():
    # Two Priyas → can't disambiguate a bare first name.
    assert suggest_assignee("Priya", [PRIYA, PRIYA_K, JOHN]) is None
    # ...but the full name still resolves.
    assert suggest_assignee("Priya Sharma", [PRIYA, PRIYA_K, JOHN]) is PRIYA


def test_placeholders_yield_none():
    for owner in ["", "TBD", "Not specified", "team", "All", "everyone", "n/a"]:
        assert suggest_assignee(owner, [PRIYA, JOHN]) is None


def test_no_members_or_no_match_yields_none():
    assert suggest_assignee("Priya", []) is None
    assert suggest_assignee("Zerus", [PRIYA, JOHN]) is None
