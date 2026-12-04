"""Fernet helpers for secrets stored in the database.

Used for per-user Fireflies API keys and per-org Anthropic API keys.
The Fernet key comes from ENCRYPTION_KEY in .env (generate one with
`python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`).
"""

from cryptography.fernet import Fernet, InvalidToken

from app.core.config import get_settings


class EncryptionError(Exception):
    """Raised when a value cannot be encrypted or decrypted."""


def _fernet() -> Fernet:
    key = get_settings().encryption_key
    if not key:
        raise EncryptionError("ENCRYPTION_KEY is not set in .env")
    return Fernet(key.encode())


def encrypt(plaintext: str) -> str:
    """Return the Fernet-encrypted form of a secret, safe to store in the DB."""
    return _fernet().encrypt(plaintext.encode()).decode()


def decrypt(ciphertext: str) -> str:
    """Decrypt a stored secret. Raises EncryptionError on bad key or token."""
    try:
        return _fernet().decrypt(ciphertext.encode()).decode()
    except InvalidToken as exc:
        raise EncryptionError("Could not decrypt value — wrong ENCRYPTION_KEY?") from exc
