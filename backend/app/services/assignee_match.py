"""Suggest a real org member for an action item's Claude-extracted `owner` name.

Advisory only: the transcript `owner` is free text; this maps it to a User for a
*pre-filled* assignment a human still confirms. Deliberately conservative — it
only suggests on an unambiguous match, and never guesses when unsure, so a wrong
AI guess can't drive a bad assignment.
"""

import re

from app.models import User

# Owner strings that name no real person — never suggest for these.
_PLACEHOLDERS = {
    "",
    "tbd",
    "n/a",
    "na",
    "not specified",
    "unspecified",
    "team",
    "all",
    "everyone",
    "unassigned",
    "none",
}


def _norm(s: str) -> str:
    """Lowercase, trim, collapse internal whitespace."""
    return re.sub(r"\s+", " ", (s or "").strip().lower())


def suggest_assignee(owner: str, members: list[User]) -> User | None:
    """Return the single org member the `owner` clearly refers to, else None.

    Match precedence (each requires a UNIQUE hit — ambiguity yields None):
      1. exact full name  (owner == member.name)
      2. email local-part (owner == the part before '@')
      3. first name       (owner is one token == exactly one member's first name)

    A single-token owner that matches multiple members' first names is treated as
    ambiguous (→ None) even if one of them has a coincidentally matching email —
    a bare shared first name is not enough to pick a person.
    """
    target = _norm(owner)
    if target in _PLACEHOLDERS:
        return None

    def _unique(matches: list[User]) -> User | None:
        return matches[0] if len(matches) == 1 else None

    # 1. Exact full-name match.
    exact = _unique([m for m in members if _norm(m.name) == target])
    if exact is not None:
        return exact

    single_token = " " not in target
    first_matches = (
        [m for m in members if _norm(m.name).split(" ", 1)[0] == target]
        if single_token
        else []
    )
    # A shared first name is ambiguous — don't let a coincidental email break the tie.
    if len(first_matches) > 1:
        return None

    # 2. Email local-part match (e.g. owner "jsmith" → user@example.com).
    by_email = _unique(
        [m for m in members if m.email and _norm(m.email.split("@", 1)[0]) == target]
    )
    if by_email is not None:
        return by_email

    # 3. Unique first-name match.
    if single_token and len(first_matches) == 1:
        return first_matches[0]

    return None
