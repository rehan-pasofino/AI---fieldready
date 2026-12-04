"""Request/response schemas for the API layer.

Response models never expose secrets (encrypted keys, tokens) — only whether
they are configured.
"""

from typing import Literal

from datetime import date

from pydantic import BaseModel, EmailStr, Field, UUID4, model_validator


class CreateOrgRequest(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    slug: str = Field(min_length=3, max_length=40)
    admin_email: EmailStr
    # Optional at creation — each feature runs AI-disabled until its key is set
    # (strict mode). Independent per feature.
    anthropic_api_key_sop: str | None = Field(default=None, max_length=500)
    anthropic_api_key_meetings: str | None = Field(default=None, max_length=500)
    # Optional white-label logo URL set at creation (upload is a separate step)
    logo_url: str | None = Field(default=None, max_length=600)


class OrgSummary(BaseModel):
    id: str
    name: str
    slug: str
    plan: str
    member_count: int
    # Whether each feature's Anthropic key is configured — never the key itself
    has_sop_key: bool
    has_meetings_key: bool
    is_active: bool
    # White-label logo: the effective URL (uploaded file > logo_url) + whether a
    # file was uploaded, so the superadmin can preview/manage it.
    logo: str | None = None
    has_logo_file: bool = False
    # Weekly Client Report generator — per-org opt-in (no AI key involved)
    wcr_enabled: bool = False
    sop_generator_enabled: bool = False
    sender_email: str | None = None


class SetLogoUrlRequest(BaseModel):
    # null/blank clears the external logo URL (an uploaded file is unaffected)
    logo_url: str | None = Field(default=None, max_length=600)


class SetAnthropicKeyRequest(BaseModel):
    # Which feature's key to set. null/blank api_key clears it → that feature
    # falls back to strict mode (AI disabled).
    feature: Literal["sop", "meetings"]
    anthropic_api_key: str | None = Field(default=None, max_length=500)


class CreateOrgResponse(BaseModel):
    org: OrgSummary
    # The admin's invite link, shown once for the superadmin to share
    invite_url: str
    invite_email: str


class PublicInviteResponse(BaseModel):
    email: str
    role: str
    org_name: str
    valid: bool
    logo: str | None = None  # org's white-label logo for the pre-login page


# ---- Meeting Intelligence ----


class ActionItemOut(BaseModel):
    id: str
    task: str
    owner: str
    deadline: str
    status: str
    assignees: list[dict] = []
    # External (no-account) assignees: [{id, name, completed_at}]
    external_assignees: list[dict] = []
    completed_at: str | None
    due_date: str | None = None  # ISO date when a real deadline is known
    # Advisory: an org member the extracted `owner` likely refers to (pre-fill,
    # human-confirmed). Only set for unassigned items with an unambiguous match.
    suggested_assignee_id: str | None = None
    suggested_assignee_name: str | None = None


class MeetingSummary(BaseModel):
    id: str
    title: str
    date: str
    duration: str
    participants: str
    has_summary: bool
    open_action_items: int
    created_at: str
    meeting_date: str | None = None    # ISO — when the meeting happened
    summary_preview: str | None = None  # first line(s) of the summary, plain text
    host: str | None = None            # host display: member name, else the raw email


class ActionItemStats(BaseModel):
    """Paging-independent task counts per scope (tasks tiles + sidebar badge)."""

    open: int
    overdue: int  # subset of open: due_date in the past
    done: int


class MeetingStats(BaseModel):
    """Dashboard aggregates over a user's visible meetings (independent of paging)."""

    open_items: int
    meetings_with_open: int
    total: int
    week_counts: list[int]  # meetings/day for the last 7 days, oldest → newest


class MeetingDetail(BaseModel):
    id: str
    title: str
    date: str
    duration: str
    participants: str
    summary: str | None
    key_decisions: list[str]
    is_owner: bool
    action_items: list[ActionItemOut]
    meeting_date: str | None = None
    provider: str = "fireflies"
    source_url: str | None = None
    host: str | None = None  # host display: member name, else the raw email


class OrgMember(BaseModel):
    id: str
    name: str
    email: str


class NotificationOut(BaseModel):
    id: str
    type: str
    message: str
    link: str | None
    is_read: bool
    created_at: str


# ---- Documents / SOP Assistant (spec §8.3) ----


class DocumentOut(BaseModel):
    id: str
    title: str
    source_filename: str
    token_count: int
    uploaded_by_name: str | None
    created_at: str


class SopAskRequest(BaseModel):
    question: str = Field(min_length=2, max_length=2000)


class ExternalContactOut(BaseModel):
    id: str
    name: str
    email: str | None  # nullable only for legacy phone-era rows
    created_at: str


class CreateExternalContactRequest(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    email: str = Field(min_length=3, max_length=320)


class UpdateExternalContactRequest(BaseModel):
    """PATCH semantics: omitted = unchanged."""

    name: str | None = Field(default=None, min_length=1, max_length=200)
    email: str | None = Field(default=None, max_length=320)


class SopGenMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=400_000)


class SopGenerateRequest(BaseModel):
    """Transcript + the client-held conversation (resent whole each call)."""

    transcript: str = Field(min_length=1, max_length=200_000)
    messages: list[SopGenMessage] = Field(default_factory=list, max_length=40)


class SopSource(BaseModel):
    document_id: str
    title: str
    source_filename: str
    section: str
    quote: str


class SopAskResponse(BaseModel):
    answer: str
    sources: list[SopSource]


class MeetingAskRequest(BaseModel):
    question: str = Field(min_length=2, max_length=2000)
    # Pin the chat to one meeting (detail-page chat); None = across meetings
    meeting_id: str | None = None


class MeetingSourceOut(BaseModel):
    meeting_id: str
    meeting_title: str
    meeting_date: str
    speaker: str
    quote: str


class MeetingAskResponse(BaseModel):
    answer: str
    sources: list[MeetingSourceOut]


class AssignRequest(BaseModel):
    # Replace-set: the full list of assignee user ids (empty = unassign)
    assigned_to: list[str] = Field(max_length=10)
    # Replace-set of external contact ids (org contact book) — same semantics
    external_contact_ids: list[str] = Field(default_factory=list, max_length=10)


class BulkAssignRequest(BaseModel):
    """ADD semantics: people are merged into each item's existing sets —
    bulk never removes an assignee (unlike the per-item replace-set)."""

    item_ids: list[str] = Field(min_length=1, max_length=50)
    assigned_to: list[str] = Field(default_factory=list, max_length=10)
    external_contact_ids: list[str] = Field(default_factory=list, max_length=10)

    @model_validator(mode="after")
    def _someone_to_add(self) -> "BulkAssignRequest":
        if not self.assigned_to and not self.external_contact_ids:
            raise ValueError("Pick at least one person to assign")
        return self


class UpdateMeetingRequest(BaseModel):
    """Rename a meeting — provider-supplied titles are often junk."""

    title: str = Field(min_length=1, max_length=300)


class CreateActionItemRequest(BaseModel):
    task: str = Field(min_length=1, max_length=500)
    # Free-text like the AI-extracted values; defaults mirror _apply_analysis
    owner: str = Field("TBD", max_length=200)
    deadline: str = Field("Not specified", max_length=200)
    due_date: date | None = None  # optional typed deadline


class UpdateActionItemRequest(BaseModel):
    """PATCH semantics — only provided fields change."""

    task: str | None = Field(None, min_length=1, max_length=500)
    owner: str | None = Field(None, max_length=200)
    deadline: str | None = Field(None, max_length=200)
    due_date: date | None = None  # explicit null clears it (PATCH semantics)


class SettingsResponse(BaseModel):
    has_fireflies_key: bool
    webhook_url: str
    # Plaud (Zapier relay): per-user webhook + shared secret
    has_plaud_secret: bool
    plaud_webhook_url: str


class FirefliesKeyRequest(BaseModel):
    api_key: str = Field(min_length=8, max_length=500)


class ReadAiIntegrationResponse(BaseModel):
    """Org-level Read.ai integration status (admin surface). The secret itself
    is never returned — only whether one is set + the webhook URL to configure,
    plus who connected it and when (audit shown to all admins)."""

    webhook_url: str
    has_secret: bool
    connected_by_name: str | None = None
    connected_at: str | None = None


class ReadAiSecretRequest(BaseModel):
    # Read.ai signing keys are base64 (the captured one was 44 chars)
    signing_secret: str = Field(min_length=8, max_length=500)


# ---- Org admin: team + branding (spec §5, §9) ----

# Roles an org admin may assign — superadmin is platform-only
AssignableRole = Literal["member", "project_manager", "admin"]


class MemberOut(BaseModel):
    id: str
    name: str
    email: str
    role: str
    created_at: str
    is_self: bool  # so the UI can prevent self-demotion footguns


class InviteMemberRequest(BaseModel):
    email: EmailStr
    role: AssignableRole = "member"


class PendingInviteOut(BaseModel):
    id: str
    email: str
    role: str
    invite_url: str
    expires_at: str
    is_expired: bool
    created_at: str


class InviteMemberResponse(BaseModel):
    invite: PendingInviteOut


class ChangeRoleRequest(BaseModel):
    role: AssignableRole


class BrandingRequest(BaseModel):
    company_name: str | None = Field(default=None, max_length=200)
    contact_email: str | None = Field(default=None, max_length=200)
    phone: str | None = Field(default=None, max_length=60)
    address: str | None = Field(default=None, max_length=400)
    website: str | None = Field(default=None, max_length=400)
    logo_url: str | None = Field(default=None, max_length=600)


class BrandingResponse(BaseModel):
    company_name: str | None = None
    contact_email: str | None = None
    phone: str | None = None
    address: str | None = None
    website: str | None = None
    logo_url: str | None = None
    # Effective logo the app should render (uploaded file > logo_url), and whether
    # an uploaded file is in use (so the admin UI can show precedence).
    logo: str | None = None
    has_logo_file: bool = False


# ---------------------------------------------------------------------------
# WCR — Weekly Client Report generator
# ---------------------------------------------------------------------------

class WcrContact(BaseModel):
    title: str = ""
    name: str = ""
    phone: str = ""
    email: str = ""


class WcrClient(BaseModel):
    """One client contact — name shows on the PDF header, email goes in the
    report email's To line. Bare strings (the pre-2026-11 shape) are accepted
    and coerce to name-only contacts."""

    name: str = Field(default="", max_length=200)
    email: str = Field(default="", max_length=200)

    @model_validator(mode="before")
    @classmethod
    def _coerce_legacy_string(cls, value: object) -> object:
        if isinstance(value, str):
            return {"name": value}
        return value


class WcrCreateProjectRequest(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    number: str = Field(min_length=1, max_length=60)
    initials: str = Field(min_length=1, max_length=60)
    clients: list[WcrClient] = Field(default_factory=list, max_length=4)
    # Extra report-email recipients (plain addresses; join client emails in To)
    distribution: list[str] = Field(default_factory=list, max_length=20)
    pe: WcrContact = Field(default_factory=WcrContact)
    pm: WcrContact = Field(default_factory=WcrContact)
    super_: WcrContact = Field(default_factory=WcrContact, alias="super")
    lookahead_days: int = Field(default=7, ge=1, le=30)

    model_config = {"populate_by_name": True}


class WcrUpdateProjectRequest(BaseModel):
    """Partial update — every creation field is editable; omitted = untouched."""

    name: str | None = Field(default=None, min_length=1, max_length=200)
    number: str | None = Field(default=None, min_length=1, max_length=60)
    initials: str | None = Field(default=None, min_length=1, max_length=60)
    clients: list[WcrClient] | None = Field(default=None, max_length=4)
    distribution: list[str] | None = Field(default=None, max_length=20)
    pe: WcrContact | None = None
    pm: WcrContact | None = None
    super_: WcrContact | None = Field(default=None, alias="super")
    lookahead_days: int | None = Field(default=None, ge=1, le=30)

    model_config = {"populate_by_name": True}


class WcrMilestoneTag(BaseModel):
    # task_id None = manual milestone (schedule carries no task for it);
    # then orig_date is its date and is required.
    task_id: int | None = None
    label: str = Field(min_length=1, max_length=200)
    orig_date: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")

    @model_validator(mode="after")
    def _manual_needs_date(self) -> "WcrMilestoneTag":
        if self.task_id is None and not self.orig_date:
            raise ValueError("A manual milestone needs a date")
        return self


class WcrSetMilestonesRequest(BaseModel):
    tags: list[WcrMilestoneTag] = Field(max_length=20)


class WcrDelayRequest(BaseModel):
    descr: str = Field(min_length=1, max_length=300)
    dates: str = Field(default="", max_length=100)
    days: int = Field(ge=1, le=365)
    kind: str = Field(default="other", pattern="^(weather|other)$")


class WcrDelayUpdateRequest(BaseModel):
    descr: str | None = Field(default=None, min_length=1, max_length=300)
    dates: str | None = Field(default=None, max_length=100)
    days: int | None = Field(default=None, ge=1, le=365)
    kind: str | None = Field(default=None, pattern="^(weather|other)$")


class WcrChangeOrderRequest(BaseModel):
    descr: str = Field(min_length=1, max_length=300)
    cost: str = Field(default="", max_length=40)
    approved: str = Field(default="", max_length=40)


class WcrChangeOrderUpdateRequest(BaseModel):
    descr: str | None = Field(default=None, min_length=1, max_length=300)
    cost: str | None = Field(default=None, max_length=40)
    approved: str | None = Field(default=None, max_length=40)


class WcrGrantAccessRequest(BaseModel):
    user_id: UUID4


class WcrActualRequest(BaseModel):
    task_id: int
    date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")


class WcrOverrideRequest(BaseModel):
    key: str = Field(min_length=1, max_length=120)
    reason: str = Field(min_length=1, max_length=500)


class WcrGenerateRequest(BaseModel):
    renderer: str = Field(default="v1", pattern="^(v1|v2)$")


class WcrStats(BaseModel):
    """Exec aggregates across the org's active projects (paging-independent)."""

    week_ending: str
    active_projects: int
    due_this_week: int
    generated_this_week: int
    needs_setup: int
    delay_days_weather: int
    delay_days_other: int
    reports_generated_total: int
