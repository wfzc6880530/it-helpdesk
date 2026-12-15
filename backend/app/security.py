import os
import base64
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from app.config import settings

def _key() -> bytes:
    raw = settings.remote_credential_key.strip()
    try:
        key = bytes.fromhex(raw)
    except ValueError as exc:
        raise RuntimeError("REMOTE_CREDENTIAL_KEY 必须是 64 位十六进制字符串") from exc
    if len(key) != 32:
        raise RuntimeError("REMOTE_CREDENTIAL_KEY 必须解码为 32 字节")
    return key

def encrypt_secret(value: str) -> str:
    nonce = os.urandom(12)
    ciphertext = AESGCM(_key()).encrypt(nonce, value.encode("utf-8"), b"it-helpdesk-windows-credential-v1")
    return base64.urlsafe_b64encode(nonce + ciphertext).decode("ascii")

def decrypt_secret(value: str) -> str:
    raw = base64.urlsafe_b64decode(value.encode("ascii"))
    nonce, ciphertext = raw[:12], raw[12:]
    return AESGCM(_key()).decrypt(nonce, ciphertext, b"it-helpdesk-windows-credential-v1").decode("utf-8")
