"""Equation identity + persistence record (the JSON sidecar schema)."""
from __future__ import annotations

import datetime as _dt
import json
import secrets
import string
from dataclasses import dataclass, field
from typing import Any, Dict, Optional

_ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"  # Crockford base32


def new_equation_id() -> str:
    """Stable, URL-safe, 12-char id: ``eq_`` + 60 bits of entropy."""
    return "eq_" + "".join(secrets.choice(_ALPHABET) for _ in range(12))


def new_bookmark_name(eq_id: str, *, number: bool = False) -> str:
    """Word bookmark name (<= 40 chars, starts with a letter, [A-Za-z0-9_])."""
    core = eq_id.replace("eq_", "")
    name = ("meqnum_" if number else "meq_eq_") + core
    return name[:40]


def utcnow() -> str:
    return _dt.datetime.now(_dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def jdumps(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


@dataclass
class EquationRecord:
    id: str = field(default_factory=new_equation_id)
    kind: str = "display"                 # "display" | "inline"
    ast: Dict[str, Any] = field(default_factory=dict)
    latex: Optional[str] = None
    style: Dict[str, Any] = field(default_factory=dict)
    numbering: Optional[Dict[str, Any]] = None
    rev: int = 1
    source: str = "editor"                # editor | word | pptx | import | orphan
    semantic_hash: str = ""
    format_hash: str = ""
    created: str = field(default_factory=utcnow)
    updated: str = field(default_factory=utcnow)
    anchor: Dict[str, Any] = field(default_factory=dict)
    assets: Dict[str, Any] = field(default_factory=dict)
    extra: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id, "kind": self.kind, "ast": self.ast, "latex": self.latex,
            "style": self.style, "numbering": self.numbering, "rev": self.rev,
            "source": self.source, "semantic_hash": self.semantic_hash,
            "format_hash": self.format_hash, "created": self.created,
            "updated": self.updated, "anchor": self.anchor, "assets": self.assets,
            "extra": self.extra,
        }

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "EquationRecord":
        return cls(
            id=d.get("id") or new_equation_id(), kind=d.get("kind", "display"),
            ast=d.get("ast") or {}, latex=d.get("latex"), style=d.get("style") or {},
            numbering=d.get("numbering"), rev=int(d.get("rev", 1)),
            source=d.get("source", "editor"), semantic_hash=d.get("semantic_hash", ""),
            format_hash=d.get("format_hash", ""), created=d.get("created", utcnow()),
            updated=d.get("updated", utcnow()), anchor=d.get("anchor") or {},
            assets=d.get("assets") or {}, extra=d.get("extra") or {},
        )

    def touch(self, *, source: Optional[str] = None) -> None:
        self.rev += 1
        self.updated = utcnow()
        if source:
            self.source = source
