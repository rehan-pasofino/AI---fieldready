"""Unit tests for the provider-agnostic SMTP transport (services/email.py)."""

import pytest

from app.core.config import get_settings
from app.services import email as email_mod

pytestmark = pytest.mark.unit


@pytest.fixture
def smtp_env(monkeypatch):
    """Blank out email settings, letting each test set only what it needs."""
    settings = get_settings()
    for field, value in (
        ("smtp_host", ""),
        ("smtp_port", 465),
        ("smtp_user", ""),
        ("smtp_password", ""),
        ("smtp_from", ""),
        ("gmail_address", ""),
        ("gmail_app_password", ""),
    ):
        monkeypatch.setattr(settings, field, value)
    return settings


def test_unconfigured_resolves_none(smtp_env):
    assert email_mod.resolve_smtp_config() is None


def test_gmail_fallback_still_works(smtp_env, monkeypatch):
    monkeypatch.setattr(smtp_env, "gmail_address", "user@example.com")
    monkeypatch.setattr(smtp_env, "gmail_app_password", "abcdabcdabcdabcd")
    config = email_mod.resolve_smtp_config()
    assert config is not None
    assert config.host == "smtp.gmail.com"
    assert config.port == 465
    assert config.user == "user@example.com"
    assert config.from_addr == "user@example.com"


def test_smtp_vars_win_over_gmail(smtp_env, monkeypatch):
    monkeypatch.setattr(smtp_env, "gmail_address", "user@example.com")
    monkeypatch.setattr(smtp_env, "gmail_app_password", "legacy")
    monkeypatch.setattr(smtp_env, "smtp_host", "smtp.resend.com")
    monkeypatch.setattr(smtp_env, "smtp_user", "resend")
    monkeypatch.setattr(smtp_env, "smtp_password", "re_key")
    monkeypatch.setattr(smtp_env, "smtp_from", "user@example.com")
    config = email_mod.resolve_smtp_config()
    assert config.host == "smtp.resend.com"
    assert config.user == "resend"
    assert config.password == "re_key"
    assert config.from_addr == "user@example.com"


def test_non_address_user_requires_explicit_from(smtp_env, monkeypatch):
    # Resend's login user is the literal "resend" — without SMTP_FROM there is
    # no valid sender address, so the transport must count as unconfigured.
    monkeypatch.setattr(smtp_env, "smtp_host", "smtp.resend.com")
    monkeypatch.setattr(smtp_env, "smtp_user", "resend")
    monkeypatch.setattr(smtp_env, "smtp_password", "re_key")
    assert email_mod.resolve_smtp_config() is None


@pytest.mark.anyio
async def test_send_email_logs_only_when_unconfigured(smtp_env):
    assert await email_mod.send_email("user@example.com", "Hi", "<p>x</p>") is False


@pytest.mark.anyio
async def test_send_email_uses_starttls_on_587(smtp_env, monkeypatch):
    monkeypatch.setattr(smtp_env, "smtp_host", "smtp.postmarkapp.com")
    monkeypatch.setattr(smtp_env, "smtp_port", 587)
    monkeypatch.setattr(smtp_env, "smtp_user", "token")
    monkeypatch.setattr(smtp_env, "smtp_password", "token")
    monkeypatch.setattr(smtp_env, "smtp_from", "user@example.com")

    calls = []

    class FakeServer:
        def __init__(self, host, port):
            calls.append(("connect", host, port))

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def starttls(self, context=None):
            # A verified context is mandatory — smtplib's default doesn't verify
            assert context is not None, "starttls must get an explicit ssl context"
            calls.append(("starttls",))

        def login(self, user, password):
            calls.append(("login", user))

        def sendmail(self, from_addr, to, body):
            calls.append(("send", from_addr, to))

    monkeypatch.setattr(email_mod.smtplib, "SMTP", FakeServer)
    monkeypatch.setattr(
        email_mod.smtplib, "SMTP_SSL",
        lambda *a, **k: pytest.fail("587 must use STARTTLS, not implicit TLS"),
    )
    assert await email_mod.send_email("user@example.com", "Hi", "<p>x</p>") is True
    assert ("starttls",) in calls
    assert ("send", "user@example.com", "user@example.com") in calls
