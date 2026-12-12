"""Locking a tool's key so that only the checks container can open it.

The web app has the public key only. The text is encrypted with a fresh Fernet
key, and that key with RSA, so it can have any length.
"""

import base64
import json

from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa

_OAEP = padding.OAEP(mgf=padding.MGF1(hashes.SHA256()), algorithm=hashes.SHA256(), label=None)


class CannotOpen(Exception):
    """Sealed for another key, or damaged."""


def new_private_key() -> bytes:
    return rsa.generate_private_key(public_exponent=65537, key_size=3072).private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())


def public_key(private_pem: bytes) -> bytes:
    return serialization.load_pem_private_key(private_pem, None).public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)


def seal(public_pem: bytes, data: dict) -> str:
    key = Fernet.generate_key()
    locked = serialization.load_pem_public_key(public_pem).encrypt(key, _OAEP)
    return base64.b64encode(locked).decode() + "." + Fernet(key).encrypt(json.dumps(data).encode()).decode()


def unseal(private_pem: bytes, text: str) -> dict:
    try:
        locked, body = text.split(".")
        key = serialization.load_pem_private_key(private_pem, None).decrypt(base64.b64decode(locked), _OAEP)
        return json.loads(Fernet(key).decrypt(body.encode()))
    except (ValueError, InvalidToken, AttributeError) as exc:
        raise CannotOpen from exc
