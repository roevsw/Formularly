"""Report records and the quarantine sink used for rejected content.

A scan yields :class:`Finding` records (stable codes and severities) and
:class:`EquationCandidate` records describing every equation-like object found
in a package.  Content that must not be handed to the renderer or decoder can
be written to a :class:`QuarantineSink`, which stores blobs under sanitised,
content-addressed names with a UTF-8 JSON lines manifest.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

from .errors import QuarantineError
from .limits import MIB

_SAFE_NAME = re.compile(r"[^A-Za-z0-9._-]+")
_STATUSES = ("own", "own-container", "tampered", "damaged", "foreign", "unknown", "reference")


@dataclass
class Finding:
    severity: str          # error | warning | info
    code: str
    part: Optional[str] = None
    message: str = ""
    detail: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict:
        out = {"severity": self.severity, "code": self.code}
        if self.part is not None:
            out["part"] = self.part
        if self.message:
            out["message"] = self.message
        if self.detail:
            out["detail"] = self.detail
        return out


@dataclass
class EquationCandidate:
    part: str
    locator: str
    media_kind: str
    status: str
    reasons: Tuple[str, ...] = ()
    id: Optional[str] = None
    rev: Optional[int] = None
    kind: Optional[str] = None
    digest: Optional[str] = None
    stored_digest: Optional[str] = None
    bytes: int = 0
    count: int = 1

    @property
    def trusted(self) -> bool:
        return self.status == "own"

    def to_dict(self) -> dict:
        out = {
            "part": self.part,
            "locator": self.locator,
            "media_kind": self.media_kind,
            "status": self.status,
            "trusted": self.trusted,
            "reasons": list(self.reasons),
            "bytes": self.bytes,
        }
        for key in ("id", "rev", "kind", "digest", "stored_digest"):
            value = getattr(self, key)
            if value is not None:
                out[key] = value
        if self.count != 1:
            out["count"] = self.count
        return out


@dataclass
class PackageReport:
    name: str = ""
    ok: bool = True
    archive: Dict[str, Any] = field(default_factory=dict)
    findings: List[Finding] = field(default_factory=list)
    candidates: List[EquationCandidate] = field(default_factory=list)
    anchors: List[str] = field(default_factory=list)
    max_findings: int = 5000
    _truncated: bool = field(default=False, repr=False)

    def errors(self) -> List[Finding]:
        return [f for f in self.findings if f.severity == "error"]

    def warnings(self) -> List[Finding]:
        return [f for f in self.findings if f.severity == "warning"]

    def add_finding(self, severity: str, code: str, part: Optional[str] = None,
                    message: str = "", **detail: Any) -> None:
        if severity == "error":
            self.ok = False
        if len(self.findings) >= self.max_findings:
            if not self._truncated:
                self._truncated = True
                self.findings.append(Finding("warning", "report.truncated", None,
                                             "finding limit reached"))
            return
        self.findings.append(Finding(severity, code, part, message, detail))

    def counts(self) -> Dict[str, int]:
        out = {status: 0 for status in _STATUSES}
        for cand in self.candidates:
            out[cand.status] = out.get(cand.status, 0) + 1
        return out

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "ok": self.ok,
            "archive": dict(self.archive),
            "counts": self.counts(),
            "findings": [f.to_dict() for f in self.findings],
            "candidates": [c.to_dict() for c in self.candidates],
            "anchors": list(self.anchors),
        }

    def to_json(self, indent: Optional[int] = 2) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False, sort_keys=True, indent=indent)

    def summary(self) -> str:
        counts = self.counts()
        parts = ", ".join(f"{k}={v}" for k, v in counts.items() if v)
        state = "ok" if self.ok else "blocked"
        return (f"{self.name or 'package'}: {state}; "
                f"{len(self.errors())} errors, {len(self.warnings())} warnings; "
                f"equations: {parts or 'none'}")


def _safe_filename(name: str) -> str:
    base = name.replace("\\", "/").rsplit("/", 1)[-1]
    base = _SAFE_NAME.sub("_", base).strip("._")
    if not base:
        base = "blob.bin"
    return base[:80]


class QuarantineSink:
    """Content-addressed store for rejected blobs with a JSON lines manifest."""

    def __init__(self, directory: Any, *, max_entries: int = 256,
                 max_bytes: int = 64 * MIB):
        self.directory = Path(directory)
        if self.directory.exists() and self.directory.is_symlink():
            raise QuarantineError("quarantine.symlink", "quarantine directory is a symlink")
        try:
            self.directory.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise QuarantineError("quarantine.io", str(exc)) from exc
        self.max_entries = max_entries
        self.max_bytes = max_bytes
        self.manifest_path = self.directory / "manifest.jsonl"
        self._entries = 0
        self._total = 0
        self._load_existing()

    def _load_existing(self) -> None:
        if not self.manifest_path.exists():
            return
        try:
            with self.manifest_path.open("r", encoding="utf-8", errors="replace") as fh:
                while self._entries <= self.max_entries * 4:
                    line = fh.readline(1 << 16)
                    if not line:
                        break
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        rec = json.loads(line)
                    except ValueError:
                        continue
                    if not isinstance(rec, dict):
                        continue
                    self._entries += 1
                    try:
                        self._total += int(rec.get("bytes", 0) or 0)
                    except (TypeError, ValueError):
                        pass
        except OSError as exc:
            raise QuarantineError("quarantine.io", str(exc)) from exc

    @property
    def entries(self) -> int:
        return self._entries

    @property
    def total_bytes(self) -> int:
        return self._total

    def put(self, name: str, data: bytes, reasons: Iterable[str] = ()) -> dict:
        if not isinstance(data, (bytes, bytearray, memoryview)):
            raise QuarantineError("quarantine.invalid_input", "data must be bytes")
        raw = bytes(data)
        if len(raw) > self.max_bytes or self._total + len(raw) > self.max_bytes:
            raise QuarantineError("quarantine.full", "quarantine byte limit reached")
        digest = hashlib.sha256(raw).hexdigest()
        safe = _safe_filename(name)
        target = self.directory / f"{digest[:16]}_{safe}"
        if target.exists():
            if target.is_symlink() or not target.is_file():
                raise QuarantineError("quarantine.io", f"unusable quarantine target {target.name}")
            try:
                existing = target.read_bytes()
            except OSError as exc:
                raise QuarantineError("quarantine.io", str(exc)) from exc
            if existing == raw:
                return {"file": target.name, "sha256": digest, "bytes": len(raw),
                        "reasons": list(reasons), "original": name, "deduplicated": True}
            for suffix in range(1, 1000):
                candidate = self.directory / f"{digest[:16]}-{suffix}_{safe}"
                if not candidate.exists():
                    target = candidate
                    break
                if candidate.is_file() and not candidate.is_symlink():
                    try:
                        if candidate.read_bytes() == raw:
                            return {"file": candidate.name, "sha256": digest,
                                    "bytes": len(raw), "reasons": list(reasons),
                                    "original": name, "deduplicated": True}
                    except OSError:
                        pass
            else:
                raise QuarantineError("quarantine.full", "no free quarantine file name")
        if self._entries >= self.max_entries:
            raise QuarantineError("quarantine.full", "quarantine entry limit reached")
        tmp_name = None
        try:
            fd, tmp_name = tempfile.mkstemp(prefix=".eqguard-", dir=str(self.directory))
            with os.fdopen(fd, "wb") as fh:
                fh.write(raw)
            os.replace(tmp_name, target)
            tmp_name = None
        except OSError as exc:
            raise QuarantineError("quarantine.io", str(exc)) from exc
        finally:
            if tmp_name is not None:
                try:
                    os.unlink(tmp_name)
                except OSError:
                    pass
        record = {"file": target.name, "sha256": digest, "bytes": len(raw),
                  "reasons": list(reasons), "original": name}
        try:
            with self.manifest_path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n")
        except OSError as exc:
            raise QuarantineError("quarantine.io", str(exc)) from exc
        self._entries += 1
        self._total += len(raw)
        return record
