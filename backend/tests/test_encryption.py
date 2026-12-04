import os
"""Unit tests for the Fernet helpers that protect Fireflies + Anthropic org keys."""

import pytest
from cryptography.fernet import Fernet

from app.core.config import get_settings
from app.core.encryption import EncryptionError, decrypt, encrypt


@pytest.mark.unit
def test_encrypt_decrypt_round_trip():
    # Arrange
    secret = os.getenv("ANTHROPIC_API_KEY")

    # Act
    ciphertext = encrypt(secret)
    recovered = decrypt(ciphertext)

    # Assert
    assert recovered == secret
    assert ciphertext != secret


@pytest.mark.unit
def test_ciphertext_is_not_reversible_without_the_key():
    ciphertext = encrypt("fireflies-key-123")
    assert "fireflies-key-123" not in ciphertext


@pytest.mark.unit
def test_decrypt_raises_encryption_error_on_wrong_key(monkeypatch):
    # Arrange: encrypt under the test key, then swap in a different key
    ciphertext = encrypt("secret-value")
    monkeypatch.setenv("ENCRYPTION_KEY", Fernet.generate_key().decode())
    get_settings.cache_clear()

    # Act / Assert
    with pytest.raises(EncryptionError):
        decrypt(ciphertext)

    get_settings.cache_clear()


@pytest.mark.unit
def test_encrypt_raises_when_key_missing(monkeypatch):
    monkeypatch.setenv("ENCRYPTION_KEY", "")
    get_settings.cache_clear()

    with pytest.raises(EncryptionError, match="ENCRYPTION_KEY"):
        encrypt("anything")

    get_settings.cache_clear()
