"""Open-request broker: mint signed tokens, consume them once, track the active equation.

The broker is the single place that knows which equation the editor is
currently showing. It backs the local HTTP endpoints (``/api/open/*``) and
the single-instance IPC handler, and it enforces the security properties of
the open flow:

* every hand-off token is signed with the per-user key;
* tokens expire (default 15 minutes, configurable in settings);
* a token may be consumed only once — the replay guard keeps consumed nonces
  in a per-user file so restarting the local service does not reopen them;
* a request may carry the equation payload read from the document so the
  editor can load it without reopening the file (the payload is kept in
  memory for the pending request and returned on the single successful
  consume).
"""
from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional

from . import links as linkmod
from .locks import FileLock
from .settings import SettingsError, SettingsStore, atomic_write_text, runtime_dir
from .tokens import (
    DEFAULT_TTL,
    MAX_DOCUMENT_LENGTH,
    MAX_REV,
    MODES,
    TokenCodec,
    TokenError,
    OpenToken,
    validate_equation_id,
    _validate_document,
    _validate_host,
    _validate_rev,
)
from .instance import PendingStore, identity

MAX_PAYLOAD_BYTES = 1_048_576
MAX_TTL = 24 * 60 * 60


class BrokerError(Exception):
    """Error with a stable code and HTTP status for the API layer."""

    def __init__(self, code: str, message: str, status: int = 400):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status


def broker_error_from_token(exc: TokenError) -> BrokerError:
    status = {
        "bad_signature": 403,
        "expired": 410,
        "already_consumed": 410,
        "malformed": 400,
        "invalid_field": 400,
        "unsupported_version": 400,
        "too_long": 400,
        "not_yet_valid": 400,
        "invalid_key": 500,
    }.get(exc.code, 400)
    return BrokerError(exc.code, str(exc), status)


class ReplayGuard:
    """Remember consumed token nonces until their tokens would have expired."""

    def __init__(self, path: Optional[Path] = None, *, clock=time.time):
        base = runtime_dir(create=True)
        self.path = Path(path) if path is not None else base / f"consumed-{identity()}.json"
        self.lock_path = Path(str(self.path) + ".lock")
        self._clock = clock
        self._local = threading.RLock()

    def _read(self) -> Dict[str, float]:
        try:
            raw = self.path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return {}
        except OSError as exc:
            raise BrokerError("replay_unavailable", f"Could not read replay guard: {exc}", 503) from exc
        try:
            data = json.loads(raw)
        except ValueError as exc:
            raise BrokerError("replay_unavailable", "Replay guard file is not valid JSON", 503) from exc
        if not isinstance(data, dict):
            raise BrokerError("replay_unavailable", "Replay guard file is not a JSON object", 503)
        out: Dict[str, float] = {}
        for key, value in data.items():
            if isinstance(key, str) and isinstance(value, (int, float)):
                out[key] = float(value)
        return out

    def _write(self, data: Mapping[str, float]) -> None:
        try:
            atomic_write_text(self.path, json.dumps(dict(data), ensure_ascii=True, sort_keys=True) + "\n")
        except OSError as exc:
            raise BrokerError("replay_unavailable", f"Could not write replay guard: {exc}", 503) from exc

    def _prune(self, data: Dict[str, float], now: float) -> Dict[str, float]:
        cutoff = now - 60.0
        return {nonce: exp for nonce, exp in data.items() if exp >= cutoff}

    def is_consumed(self, nonce: str) -> bool:
        with self._local:
            now = self._clock()
            data = self._prune(self._read(), now)
            return nonce in data

    def check_and_mark(self, nonce: str, expires_at: Optional[int], *, now: Optional[float] = None) -> bool:
        """Return True the first time ``nonce`` is seen, False on a replay."""
        with self._local:
            current = self._clock() if now is None else now
            guard = FileLock(self.lock_path, timeout=2.0)
            if not guard.acquire():
                raise BrokerError("replay_busy", "Replay guard is busy; try again", 503)
            try:
                data = self._prune(self._read(), current)
                if nonce in data:
                    return False
                data[nonce] = float(expires_at) if expires_at is not None else current + MAX_TTL
                self._write(data)
                return True
            finally:
                guard.release()


def _validate_payload(payload: Any) -> Optional[Dict[str, Any]]:
    if payload is None:
        return None
    if not isinstance(payload, Mapping):
        raise BrokerError("invalid_payload", "Payload must be a JSON object", 400)
    try:
        encoded = json.dumps(payload, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")
    except (TypeError, ValueError) as exc:
        raise BrokerError("invalid_payload", f"Payload is not JSON serialisable: {exc}", 400) from exc
    if len(encoded) > MAX_PAYLOAD_BYTES:
        raise BrokerError("payload_too_large", "Payload exceeds the 1 MiB limit", 413)
    return json.loads(encoded.decode("utf-8"))


class OpenBroker:
    """Coordinates open requests, one-time tokens and the active editor state."""

    def __init__(self, codec: Optional[TokenCodec] = None, settings_store: Optional[SettingsStore] = None, *,
                 replay_guard: Optional[ReplayGuard] = None, pending_store: Optional[PendingStore] = None,
                 clock=time.time):
        self._codec = codec
        self.settings_store = settings_store or SettingsStore()
        self.replay_guard = replay_guard or ReplayGuard(clock=clock)
        self.pending_store = pending_store or PendingStore(clock=clock)
        self._clock = clock
        self._lock = threading.RLock()
        self._pending: Dict[str, Dict[str, Any]] = {}
        self._active: Optional[Dict[str, Any]] = None

    @property
    def codec(self) -> TokenCodec:
        if self._codec is None:
            self._codec = TokenCodec.from_config()
        return self._codec

    # -- token minting -----------------------------------------------------
    def _resolve_mode(self, mode: Optional[str]) -> str:
        if mode in (None, "", "auto"):
            try:
                return self.settings_store.load().open_mode
            except SettingsError as exc:
                raise BrokerError("settings_error", str(exc), 500) from exc
        if mode not in MODES:
            raise BrokerError("invalid_mode", "Mode must be 'panel', 'window' or 'auto'", 400)
        if mode == "auto":
            return self.settings_store.load().open_mode
        return mode

    def request_open(self, *, equation_id: Optional[str] = None, document: Optional[str] = None,
                     rev: Optional[int] = None, mode: Optional[str] = None, host: str = "word",
                     action: str = "open", source: str = "link", payload: Any = None,
                     ttl: Optional[int] = None, web_base: Optional[str] = None,
                     persist: bool = False) -> Dict[str, Any]:
        try:
            eq_id = validate_equation_id(equation_id)
            doc = _validate_document(document)
            rev_v = _validate_rev(rev)
            host_v = _validate_host(host)
        except TokenError as exc:
            raise broker_error_from_token(exc) from exc
        if action not in ("open", "edit"):
            raise BrokerError("invalid_action", "Action must be 'open' or 'edit'", 400)
        if not isinstance(source, str) or len(source) > 64:
            raise BrokerError("invalid_field", "Source tag is too long", 400)
        resolved_mode = self._resolve_mode(mode)
        settings = self.settings_store.load()
        ttl_value = settings.token_ttl if ttl is None else ttl
        if isinstance(ttl_value, bool) or not isinstance(ttl_value, int) or not (1 <= ttl_value <= MAX_TTL):
            raise BrokerError("invalid_ttl", "Token lifetime must be between 1 and 86400 seconds", 400)
        clean_payload = _validate_payload(payload)
        now = self._clock()
        compact, token = self.codec.mint_open(
            equation_id=eq_id, document=doc, rev=rev_v, mode=resolved_mode, host=host_v,
            action=action, ttl=ttl_value, now=now,
        )
        base = web_base or self.settings_store.web_base(settings)
        try:
            protocol_url = linkmod.build_protocol_url(compact)
            web_url = linkmod.build_web_url(compact, base)
        except TokenError as exc:
            raise broker_error_from_token(exc) from exc
        record = {
            "requestId": token.nonce,
            "token": compact,
            "equationId": eq_id,
            "document": doc,
            "rev": rev_v,
            "mode": resolved_mode,
            "host": host_v,
            "action": action,
            "source": source or "link",
            "payload": clean_payload,
            "createdAt": now,
            "expiresAt": float(token.expires_at) if token.expires_at is not None else None,
            "protocolUrl": protocol_url,
            "webUrl": web_url,
        }
        with self._lock:
            self._prune_pending(now)
            self._pending[token.nonce] = record
        if persist:
            self.pending_store.append(record)
        return self._public_request(record)

    @staticmethod
    def _public_request(record: Mapping[str, Any]) -> Dict[str, Any]:
        expires = record.get("expiresAt")
        now = float(record.get("createdAt") or time.time())
        return {
            "ok": True,
            "requestId": record["requestId"],
            "token": record["token"],
            "url": record["protocolUrl"],
            "webUrl": record["webUrl"],
            "equationId": record["equationId"],
            "document": record["document"],
            "rev": record["rev"],
            "mode": record["mode"],
            "host": record["host"],
            "action": record["action"],
            "source": record["source"],
            "createdAt": record["createdAt"],
            "expiresAt": expires,
            "expiresIn": max(0, int(expires - now)) if isinstance(expires, (int, float)) else None,
            "hasPayload": record.get("payload") is not None,
        }

    def _prune_pending(self, now: float) -> None:
        for nonce in list(self._pending):
            expires = self._pending[nonce].get("expiresAt")
            if isinstance(expires, (int, float)) and expires < now:
                self._pending.pop(nonce, None)

    # -- consuming / resolving --------------------------------------------
    def _verify(self, token: str, *, now: Optional[float] = None, check_expiry: bool = True) -> OpenToken:
        try:
            return self.codec.verify(token, now=now, check_expiry=check_expiry)
        except TokenError as exc:
            raise broker_error_from_token(exc) from exc

    def consume(self, token: str, *, expect_equation_id: Optional[str] = None,
                now: Optional[float] = None) -> Dict[str, Any]:
        current = self._clock() if now is None else now
        parsed = self._verify(token, now=current)
        if expect_equation_id is not None:
            try:
                expect = validate_equation_id(expect_equation_id)
            except TokenError as exc:
                raise broker_error_from_token(exc) from exc
            if parsed.equation_id != expect:
                raise BrokerError("equation_mismatch", "Token belongs to a different equation", 409)
        if not self.replay_guard.check_and_mark(parsed.nonce, parsed.expires_at, now=current):
            raise BrokerError("already_consumed", "This open link has already been used", 410)
        with self._lock:
            record = self._pending.pop(parsed.nonce, None)
            self._prune_pending(current)
            try:
                if record is None:
                    record = self.pending_store.pop_token(token)
                else:
                    self.pending_store.remove_token(token)
            except Exception:
                # A damaged pending file must not turn a valid in-memory
                # request into a failure; the token itself is still verified.
                pass
            payload = record.get("payload") if record else None
            document = parsed.document if parsed.document is not None else (record.get("document") if record else None)
            rev = parsed.rev if parsed.rev is not None else (record.get("rev") if record else None)
            source = record.get("source") if record else parsed.host
            active = {
                "equationId": parsed.equation_id,
                "document": document,
                "rev": rev,
                "mode": parsed.mode,
                "host": parsed.host,
                "action": parsed.action,
                "source": source,
                "requestId": parsed.nonce,
                "openedAt": current,
            }
            self._active = active
        result = dict(active)
        result.update({"ok": True, "payload": payload, "wasPending": record is not None})
        return result

    def resolve(self, token: str, *, now: Optional[float] = None) -> Dict[str, Any]:
        current = self._clock() if now is None else now
        parsed = self._verify(token, now=current)
        consumed = self.replay_guard.is_consumed(parsed.nonce)
        with self._lock:
            record = self._pending.get(parsed.nonce)
        result = {
            "ok": True,
            "valid": True,
            "consumed": consumed,
            "pending": record is not None,
            "equationId": parsed.equation_id,
            "document": parsed.document if parsed.document is not None else (record or {}).get("document"),
            "rev": parsed.rev if parsed.rev is not None else (record or {}).get("rev"),
            "mode": parsed.mode,
            "host": parsed.host,
            "action": parsed.action,
            "issuedAt": parsed.issued_at,
            "expiresAt": parsed.expires_at,
            "expiresIn": max(0, int(parsed.expires_at - current)) if parsed.expires_at is not None else None,
            "requestId": parsed.nonce,
        }
        return result

    def cancel(self, token: str, *, now: Optional[float] = None) -> Dict[str, Any]:
        current = self._clock() if now is None else now
        parsed = self._verify(token, now=current, check_expiry=False)
        with self._lock:
            removed = self._pending.pop(parsed.nonce, None) is not None
        file_removed = False
        try:
            file_removed = self.pending_store.remove_token(token)
        except Exception:
            file_removed = False
        # Mark the nonce as spent so a cancelled link cannot be used later.
        newly_spent = self.replay_guard.check_and_mark(parsed.nonce, parsed.expires_at, now=current)
        return {"ok": True, "cancelled": removed or file_removed or newly_spent,
                "alreadyConsumed": not newly_spent and not removed and not file_removed,
                "requestId": parsed.nonce}

    # -- active state ------------------------------------------------------
    def active(self) -> Dict[str, Any]:
        with self._lock:
            active = dict(self._active) if self._active else None
        return {"ok": True, "active": active, "openMode": self.settings_store.get_open_mode()}

    def set_active(self, *, equation_id: str, document: Optional[str] = None,
                   rev: Optional[int] = None, mode: Optional[str] = None,
                   window_id: Optional[str] = None, now: Optional[float] = None) -> Dict[str, Any]:
        try:
            eq_id = validate_equation_id(equation_id)
            doc = _validate_document(document)
            rev_v = _validate_rev(rev)
        except TokenError as exc:
            raise broker_error_from_token(exc) from exc
        resolved = self._resolve_mode(mode)
        current = self._clock() if now is None else now
        active = {
            "equationId": eq_id, "document": doc, "rev": rev_v, "mode": resolved,
            "windowId": window_id if isinstance(window_id, str) and len(window_id) <= 64 else None,
            "updatedAt": current,
        }
        with self._lock:
            self._active = active
        return {"ok": True, "active": dict(active)}

    def clear_active(self) -> Dict[str, Any]:
        with self._lock:
            self._active = None
        return {"ok": True, "active": None}

    # -- pending file store ------------------------------------------------
    def file_pending(self) -> List[Dict[str, Any]]:
        return self.pending_store.list()

    def take_file_pending(self) -> List[Dict[str, Any]]:
        return self.pending_store.take()

    def clear_file_pending(self) -> int:
        return self.pending_store.clear()

    # -- settings ----------------------------------------------------------
    def get_mode(self) -> Dict[str, Any]:
        return {"ok": True, "openMode": self.settings_store.get_open_mode()}

    def set_mode(self, mode: str) -> Dict[str, Any]:
        if mode not in ("panel", "window"):
            raise BrokerError("invalid_mode", "Mode must be 'panel' or 'window'", 400)
        try:
            self.settings_store.set_open_mode(mode)
        except SettingsError as exc:
            raise BrokerError("settings_error", str(exc), 500) from exc
        return {"ok": True, "openMode": mode}

    @staticmethod
    def _notify(callback: Optional[Any], value: Dict[str, Any]) -> None:
        if callable(callback):
            try:
                callback(value)
            except Exception:
                pass  # focus/notification failures must not fail an open request

    # -- single-instance request handler ----------------------------------
    def handle_instance_request(self, request: Mapping[str, Any], *,
                                focus: Optional[Any] = None) -> Dict[str, Any]:
        """Handle a request received by :class:`eqopen.instance.InstanceServer`.

        ``focus`` is an optional callable invoked when an open request arrives
        for an already-running app (for example, to raise the window). It
        receives the broker result dict.
        """
        action = request.get("action")
        if action == "ping":
            return {"ok": True, "service": "formularly-open", "mode": self.settings_store.get_open_mode()}
        if action == "state":
            return self.active()
        if action == "focus":
            self._notify(focus, {"action": "focus"})
            return {"ok": True, "focused": True}
        if action == "open":
            token = request.get("token")
            if isinstance(token, str) and token:
                exclude = request.get("excludeWindow")
                result = self.consume(token)
                result["focused"] = True
                if exclude:
                    result["excludeWindow"] = exclude
                self._notify(focus, result)
                return result
            payload = request.get("payload") if isinstance(request.get("payload"), dict) else None
            if payload is None and isinstance(request.get("request"), dict):
                nested = request["request"]
                payload = nested if "equationId" in nested or "id" in nested else None
            if payload is not None:
                eq_id = payload.get("equationId") or payload.get("id")
                minted = self.request_open(
                    equation_id=eq_id, document=payload.get("document"),
                    rev=payload.get("rev"), mode=payload.get("mode"), host=payload.get("host", "word"),
                    action=payload.get("action", "open"), source=payload.get("source", "instance"),
                    payload=payload.get("payload"),
                )
                result = self.consume(minted["token"])
                result["focused"] = True
                self._notify(focus, result)
                return result
            raise BrokerError("bad_request", "open request needs a token or equation metadata", 400)
        if action == "open_file":
            path = request.get("path")
            if not isinstance(path, str) or not path.strip():
                raise BrokerError("invalid_field", "open_file needs a path", 400)
            result = {"ok": True, "path": path, "focused": True}
            self._notify(focus, result)
            return result
        if action == "set_mode":
            return self.set_mode(str(request.get("mode", "")))
        raise BrokerError("unknown_action", f"Unknown instance action '{action}'", 400)
