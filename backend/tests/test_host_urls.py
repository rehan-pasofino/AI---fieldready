"""Prod host-URL format for invite links + Fireflies webhooks (nested layout).

`app_domain` is the main app host itself (e.g. app.aicgbuilds.com); org
subdomains are one level deeper. Neither the invite URL nor the webhook URL may
re-prefix `app.` — doing so would produce app.app.aicgbuilds.com. These tests
exercise the production branch (`dev_mode=False`), which the DEV_MODE=true test
suite otherwise never hits.
"""

import uuid
from types import SimpleNamespace

import pytest

from app.api.settings import _webhook_url
from app.services.invites import build_invite_url

pytestmark = [pytest.mark.unit]

APP_DOMAIN = "app.aicgbuilds.com"


def _patch_prod(monkeypatch, module: str) -> None:
    fake = SimpleNamespace(dev_mode=False, app_domain=APP_DOMAIN)
    monkeypatch.setattr(f"{module}.get_settings", lambda: fake)


def test_invite_url_lands_on_org_subdomain(monkeypatch):
    _patch_prod(monkeypatch, "app.services.invites")

    url = build_invite_url("tok123", "acme")

    assert url == f"https://acme.{APP_DOMAIN}/invite/tok123"
    assert "app.app." not in url


def test_invite_url_dev_mode_stays_relative(monkeypatch):
    fake = SimpleNamespace(dev_mode=True, app_domain=APP_DOMAIN)
    monkeypatch.setattr("app.services.invites.get_settings", lambda: fake)

    assert build_invite_url("tok123", "acme") == "/invite/tok123"


def test_webhook_url_uses_app_domain_directly_without_app_prefix(monkeypatch):
    _patch_prod(monkeypatch, "app.api.settings")
    user = SimpleNamespace(id=uuid.uuid4())

    url = _webhook_url(user)

    assert url == f"https://{APP_DOMAIN}/webhook/fireflies/{user.id}"
    assert "app.app." not in url
