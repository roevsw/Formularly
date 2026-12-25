"""Signed, short-lived open tokens for Formularly equation links.

A token names one equation object (id, optional document, revision), where it
should open (``panel`` or ``window``), which host asked for it, and when it
expires. Tokens are URL-safe and HMAC-SHA256 signed with a per-user key stored
in the user's configuration directory, so the local service can mint links
that a browser, a Word/PowerPoint add-in, or the OS URL handler can hand back
without allowing forged requests.

Wire format::

    fq1.<base64url(canonical-json-payload)>.<base64url(hmac-sha256)>

``v`` is 1, ``id`` is the equation id, ``doc`` an optional document path or
id, ``rev`` an optional revision, ``mode`` is ``panel``/``window``/``auto``,
``host`` is ``word``/``powerpoint``/``web``/``cli``, ``act`` is ``open`` or
``edit``, and ``iat``/``exp`` are Unix seconds. Tokens are deterministic for
a given payload; one-time use is enforced by the broker's replay guard.
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import json
import os
import re
import secrets
import time
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Dict, Iterable, Mapping, Optional, Sequence

from .settings import config_dir

TOKEN_VERSION = "fq1"
MAX_TOKEN_LENGTH = 2048
MAX_PAYLOAD_BYTES = 1024
MAX_DOCUMENT_LENGTH = 1024
MAX_REV = 1_000_000_000
CLOCK_SKEW_SECONDS = 300
DEFAULT_TTL = 900
MODES = ("panel", "window", "auto")
ACTIONS = ("open", "edit")
HOSTS = ("word", "powerpoint", "web", "cli", "app", "other")
KEYFILE_NAME = "open-token.key"

_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,63}$")
_NONCE_RE = re.compile(r"^[A-Za-z0-9_-]{8,64}$")
_B64U_RE = re.compile(r"^[A-Za-z0-9_-]+$")
_HOST_RE = re.compile(r"^[a-z][a-z0-9_-]{0,31}$")


class TokenError(ValueError):
    """A token failed validation; ``code`` is stable for API responses."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def new_nonce() -> str:
    return secrets.token_urlsafe(12)


def validate_equation_id(value: Any) -> str:
    if not isinstance(value, str):
        raise TokenError("invalid_field", "Equation id must be a string")
    if not _ID_RE.match(value) or ".." in value:
        raise TokenError("invalid_field", "Equation id contains unsupported characters")
    return value


def _validate_document(value: Any) -> Optional[str]:
    if value is None:
        return None
    if not isinstance(value, str):
        raise TokenError("invalid_field", "Document reference must be a string")
    if len(value) > MAX_DOCUMENT_LENGTH:
        raise TokenError("invalid_field", "Document reference is too long")
    if any(ord(ch) < 32 or ch == "\x7f" for ch in value):
        raise TokenError("invalid_field", "Document reference contains control characters")
    return value


def _validate_rev(value: Any) -> Optional[int]:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value < 0 or value > MAX_REV:
        raise TokenError("invalid_field", "Revision must be a non-negative integer")
    return value


def _validate_mode(value: Any) -> str:
    if value is None:
        return "auto"
    if value not in MODES:
        raise TokenError("invalid_field", "Mode must be 'panel', 'window' or 'auto'")
    return value


def _validate_host(value: Any) -> str:
    if value is None:
        return "other"
    if not isinstance(value, str) or not _HOST_RE.match(value):
        raise TokenError("invalid_field", "Host tag is not valid")
    return value


def _validate_action(value: Any) -> str:
    if value is None:
        return "open"
    if value not in ACTIONS:
        raise TokenError("invalid_field", "Action must be 'open' or 'edit'")
    return value


@dataclass(frozen=True)
class OpenToken:
    equation_id: str
    issued_at: int
    nonce: str
    document: Optional[str] = None
    rev: Optional[int] = None
    mode: str = "auto"
    host: str = "other"
    action: str = "open"
    expires_at: Optional[int] = None
    version: int = 1

    def to_payload(self) -> Dict[str, Any]:
        payload: Dict[str, Any] = {
            "v": self.version,
            "id": self.equation_id,
            "mode": self.mode,
            "host": self.host,
            "act": self.action,
            "iat": self.issued_at,
            "nonce": self.nonce,
        }
        if self.document is not None:
            payload["doc"] = self.document
        if self.rev is not None:
            payload["rev"] = self.rev
        if self.expires_at is not None:
            payload["exp"] = self.expires_at
        return payload

    @classmethod
    def from_payload(cls, payload: Mapping[str, Any]) -> "OpenToken":
        if not isinstance(payload, Mapping):
            raise TokenError("malformed", "Token payload is not an object")
        allowed = {"v", "id", "doc", "rev", "mode", "host", "act", "iat", "nonce", "exp"}
        unknown = set(payload) - allowed
        if unknown:
            raise TokenError("invalid_field", "Token has unknown fields")
        version = payload.get("v")
        if version != 1:
            raise TokenError("unsupported_version", "Unsupported token version")
        equation_id = validate_equation_id(payload.get("id"))
        document = _validate_document(payload.get("doc"))
        rev = _validate_rev(payload.get("rev"))
        mode = _validate_mode(payload.get("mode"))
        host = payload.get("host", "other")
        if not isinstance(host, str) or not _HOST_RE.match(host):
            raise TokenError("invalid_field", "Host tag is not valid")
        action = _validate_action(payload.get("act"))
        iat = payload.get("iat")
        if isinstance(iat, bool) or not isinstance(iat, int) or iat < 0:
            raise TokenError("invalid_field", "Issued-at time is not valid")
        exp = payload.get("exp")
        if exp is not None:
            if isinstance(exp, bool) or not isinstance(exp, int) or exp < 0:
                raise TokenError("invalid_field", "Expiry time is not valid")
            if exp <= iat:
                raise TokenError("invalid_field", "Expiry must be after the issue time")
        nonce = payload.get("nonce")
        if not isinstance(nonce, str) or not _NONCE_RE.match(nonce):
            raise TokenError("invalid_field", "Nonce is not valid")
        return cls(equation_id=equation_id, issued_at=iat, nonce=nonce, document=document,
                   rev=rev, mode=mode, host=host, action=action, expires_at=exp, version=1)

    def is_expired(self, now: Optional[float] = None) -> bool:
        if self.expires_at is None:
            return False
        return (time.time() if now is None else now) > self.expires_at

    def to_dict(self) -> Dict[str, Any]:
        return {
            "equationId": self.equation_id,
            "document": self.document,
            "rev": self.rev,
            "mode": self.mode,
            "host": self.host,
            "action": self.action,
            "issuedAt": self.issued_at,
            "expiresAt": self.expires_at,
            "nonce": self.nonce,
            "version": self.version,
        }


def b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def b64url_decode(text: str) -> bytes:
    if not isinstance(text, str) or not text or not _B64U_RE.match(text):
        raise TokenError("malformed", "Token part is not base64url")
    padded = text + "=" * (-len(text) % 4)
    try:
        data = base64.urlsafe_b64decode(padded.encode("ascii"))
    except (binascii.Error, ValueError) as exc:
        raise TokenError("malformed", "Token part is not base64url") from exc
    if b64url_encode(data) != text:
        raise TokenError("malformed", "Token part is not canonical base64url")
    return data


def generate_key() -> bytes:
    return secrets.token_bytes(32)


def _read_key_bytes(raw: bytes) -> bytes:
    if len(raw) == 32:
        return raw
    stripped = raw.strip()
    if len(stripped) == 64:
        try:
            decoded = bytes.fromhex(stripped.decode("ascii"))
            if len(decoded) == 32:
                return decoded
        except (ValueError, UnicodeDecodeError):
            pass
    if len(stripped) in (43, 44):
        try:
            decoded = b64url_decode(stripped.decode("ascii").rstrip("="))
            if len(decoded) == 32:
                return decoded
        except (ValueError, UnicodeDecodeError, TokenError):
            pass
    raise TokenError("invalid_key", "Open-token key file is not a 32-byte key")


def key_path(config_path: "str | os.PathLike[str] | None" = None) -> Path:
    if config_path is not None:
        return Path(config_path)
    return config_dir(create=True) / KEYFILE_NAME


def load_or_create_key(path: "str | os.PathLike[str] | None" = None) -> bytes:
    """Return the per-user signing key, creating it with private permissions."""
    target = key_path(path)
    try:
        return _read_key_bytes(target.read_bytes())
    except FileNotFoundError:
        pass
    except OSError as exc:
        raise TokenError("invalid_key", f"Could not read signing key: {exc}") from exc
    target.parent.mkdir(parents=True, exist_ok=True)
    key = generate_key()
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    try:
        fd = os.open(str(target), flags, 0o600)
    except FileExistsError:
        return _read_key_bytes(target.read_bytes())
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(key)
            handle.flush()
            try:
                os.fsync(handle.fileno())
            except OSError:
                pass
        try:
            os.chmod(target, 0o600)
        except OSError:
            pass
    except BaseException:
        try:
            target.unlink()
        except OSError:
            pass
        raise
    return key


class TokenCodec:
    """Sign and verify open tokens with a current key and optional rotated keys."""

    def __init__(self, key: bytes, previous: Sequence[bytes] = ()):
        if not isinstance(key, (bytes, bytearray)) or len(key) != 32:
            raise TokenError("invalid_key", "Signing key must be 32 bytes")
        keys = [bytes(key)]
        for old in previous or ():
            if not isinstance(old, (bytes, bytearray)) or len(old) != 32:
                raise TokenError("invalid_key", "Previous signing key must be 32 bytes")
            keys.append(bytes(old))
        self._keys = tuple(keys)

    @classmethod
    def from_config(cls, path: "str | os.PathLike[str] | None" = None) -> "TokenCodec":
        return cls(load_or_create_key(path))

    @property
    def key_count(self) -> int:
        return len(self._keys)

    def _sign_bytes(self, key: bytes, message: bytes) -> str:
        return b64url_encode(hmac.new(key, message, hashlib.sha256).digest())

    def mint(self, token: OpenToken) -> str:
        if not isinstance(token, OpenToken):
            raise TokenError("invalid_field", "Expected an OpenToken")
        payload = token.to_payload()
        encoded = b64url_encode(json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8"))
        signing_input = f"{TOKEN_VERSION}.{encoded}"
        if len(signing_input) > MAX_TOKEN_LENGTH:
            raise TokenError("too_long", "Token payload is too long")
        signature = self._sign_bytes(self._keys[0], signing_input.encode("ascii"))
        compact = f"{signing_input}.{signature}"
        if len(compact) > MAX_TOKEN_LENGTH:
            raise TokenError("too_long", "Token is too long")
        return compact

    def mint_open(self, *, equation_id: str, document: Optional[str] = None, rev: Optional[int] = None,
                  mode: str = "auto", host: str = "word", action: str = "open",
                  ttl: Optional[int] = DEFAULT_TTL, now: Optional[float] = None,
                  nonce: Optional[str] = None) -> tuple[str, OpenToken]:
        now_i = int(time.time() if now is None else now)
        token = OpenToken(
            equation_id=validate_equation_id(equation_id),
            document=_validate_document(document),
            rev=_validate_rev(rev),
            mode=_validate_mode(mode),
            host=_validate_host(host),
            action=_validate_action(action),
            issued_at=now_i,
            expires_at=(now_i + int(ttl)) if ttl is not None else None,
            nonce=nonce or new_nonce(),
        )
        if token.expires_at is not None and token.expires_at <= token.issued_at:
            raise TokenError("invalid_field", "Token lifetime must be positive")
        return self.mint(token), token

    @staticmethod
    def _split(compact: str) -> tuple[str, str, str]:
        if not isinstance(compact, str):
            raise TokenError("malformed", "Token must be a string")
        if len(compact) > MAX_TOKEN_LENGTH:
            raise TokenError("too_long", "Token is too long")
        if not compact or any(ord(ch) < 33 or ord(ch) > 126 for ch in compact):
            raise TokenError("malformed", "Token contains invalid characters")
        parts = compact.split(".")
        if len(parts) != 3:
            raise TokenError("malformed", "Token must have three dot-separated parts")
        version, payload_b64, signature = parts
        if version != TOKEN_VERSION:
            raise TokenError("unsupported_version", "Unsupported token version")
        if not payload_b64 or not signature:
            raise TokenError("malformed", "Token is missing a payload or signature")
        return version, payload_b64, signature

    def verify(self, compact: str, *, now: Optional[float] = None, check_expiry: bool = True,
               max_length: int = MAX_TOKEN_LENGTH) -> OpenToken:
        if isinstance(compact, str) and len(compact) > max_length:
            raise TokenError("too_long", "Token is too long")
        version, payload_b64, signature = self._split(compact)
        signing_input = f"{version}.{payload_b64}".encode("ascii")
        # Decode the signature once so malformed signatures fail as malformed
        # rather than as a signature mismatch.
        try:
            sig_bytes = b64url_decode(signature)
        except TokenError:
            raise TokenError("malformed", "Token signature is not valid base64url")
        if len(sig_bytes) != 32:
            raise TokenError("malformed", "Token signature has the wrong length")
        matched = False
        for key in self._keys:
            expected = hmac.new(key, signing_input, hashlib.sha256).digest()
            if hmac.compare_digest(expected, sig_bytes):
                matched = True
                break
        if not matched:
            raise TokenError("bad_signature", "Token signature does not match")
        payload_bytes = b64url_decode(payload_b64)
        if len(payload_bytes) > MAX_PAYLOAD_BYTES:
            raise TokenError("too_long", "Token payload is too large")
        try:
            payload = json.loads(payload_bytes.decode("utf-8"))
        except (ValueError, UnicodeDecodeError) as exc:
            raise TokenError("malformed", "Token payload is not valid JSON") from exc
        token = OpenToken.from_payload(payload)
        current = time.time() if now is None else now
        if token.issued_at > current + CLOCK_SKEW_SECONDS:
            raise TokenError("not_yet_valid", "Token was issued in the future")
        if check_expiry and token.expires_at is not None and current > token.expires_at:
            raise TokenError("expired", "Token has expired")
        return token

    def inspect(self, compact: str) -> Dict[str, Any]:
        """Return the payload without checking the signature (diagnostics only)."""
        _, payload_b64, _ = self._split(compact)
        try:
            payload = json.loads(b64url_decode(payload_b64).decode("utf-8"))
        except (ValueError, UnicodeDecodeError) as exc:
            raise TokenError("malformed", "Token payload is not valid JSON") from exc
        if not isinstance(payload, dict):
            raise TokenError("malformed", "Token payload is not an object")
        return payload


def with_mode(token: OpenToken, mode: str) -> OpenToken:
    return replace(token, mode=_validate_mode(mode))
