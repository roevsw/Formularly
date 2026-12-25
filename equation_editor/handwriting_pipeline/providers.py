"""Pluggable recognition providers plus registry and environment wiring.

A provider is any object implementing::

    name: str
    def capabilities(self) -> Capabilities
    def recognize(self, request: RecognitionRequest) -> List[Hypothesis]

Four providers ship in the box:

* ``offline``    - deterministic stdlib recognizer (strokes/image/SVG/text)
* ``fixture``    - replay recorded hypotheses from JSON fixtures
* ``subprocess`` - run an external recognizer executable over stdin/stdout
* ``http``       - POST to a configured recognition HTTP endpoint

External providers never receive untrusted shell strings or request-supplied
URLs: the command and URL come from trusted configuration (arguments or
environment), payloads are size-checked, timeouts are enforced and responses
are bounded and validated.
"""
from __future__ import annotations

import base64
import json
import os
import shlex
import subprocess
import socket
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from .errors import (InvalidInputError, PipelineError, ProviderNotFoundError,
                     ProviderTimeoutError, ProviderUnavailableError,
                     UnsupportedInputError)
from .latex_ast import parse_latex
from .models import (Capabilities, Hypothesis, MAX_LATEX_CHARS, MAX_PAYLOAD_BYTES,
                     RecognitionRequest, clamp, normalize_options)
from .normalize import normalize_latex
from .recognizer import (apply_chemistry_subscripts, recognize_image_bytes,
                         recognize_strokes, recognize_svg)

PROVIDER_VERSION = "0.4.1.0"


class HandwritingProvider:
    """Base class for recognition providers."""

    name = "base"

    def capabilities(self) -> Capabilities:  # pragma: no cover - interface
        raise NotImplementedError

    def recognize(self, request: RecognitionRequest) -> List[Hypothesis]:  # pragma: no cover
        raise NotImplementedError


# ---------------------------------------------------------------------------
# Offline provider
# ---------------------------------------------------------------------------

class OfflineProvider(HandwritingProvider):
    name = "offline"

    def capabilities(self) -> Capabilities:
        return Capabilities(
            name=self.name,
            version=PROVIDER_VERSION,
            input_types=("strokes", "image", "svg", "text", "latex"),
            output_formats=("latex", "ast", "openmath"),
            offline=True,
            available=True,
            priority=100,
            description=("Deterministic stdlib recognizer: 5x7 bitmap + stroke-font "
                         "prototypes, image preprocessing (lighting, skew, noise), "
                         "multi-line selection, 2-D fraction/script layout and LaTeX "
                         "AST validation. Best for clean printed equations, simple "
                         "handwriting and offline fallback."),
        )

    def recognize(self, request: RecognitionRequest) -> List[Hypothesis]:
        opts = request.options
        domain = opts.get("domain", "math")
        chem = opts.get("chem_subscripts", domain == "chemistry")
        repair = opts.get("repair", True)
        max_alts = int(opts.get("max_alternatives", 3))
        it = request.input_type
        if it == "strokes":
            res = recognize_strokes(request.payload, domain=domain,
                                    chem_subscripts=chem, repair=repair,
                                    max_alternatives=0)
        elif it == "image":
            res = recognize_image_bytes(request.payload, request.mime_type,
                                        domain=domain, chem_subscripts=chem,
                                        repair=repair, max_alternatives=0)
        elif it == "svg":
            res = recognize_svg(request.payload, domain=domain,
                                chem_subscripts=chem, repair=repair,
                                max_alternatives=0)
        elif it in ("text", "latex"):
            raw_text = request.payload if isinstance(request.payload, str) else str(request.payload)
            if len(raw_text) > MAX_LATEX_CHARS:
                raise InvalidInputError("text input too long")
            if it == "text" and domain == "chemistry":
                raw_text = apply_chemistry_subscripts(raw_text)
            parsed = parse_latex(raw_text, repair=repair,
                                 fix_ocr_confusions=opts.get("fix_ocr_confusions", False))
            if parsed.valid and parsed.ast is not None:
                hyp = Hypothesis(latex=parsed.latex,
                                 confidence=clamp(0.55 + 0.43 * parsed.quality, 0.0, 0.98),
                                 provider=self.name, ast=parsed.ast, valid=True,
                                 warnings=list(parsed.warnings))
                return [hyp]
            return [Hypothesis(latex=normalize_latex(raw_text, repair=repair).latex,
                               confidence=0.25, provider=self.name, ast=None,
                               valid=False,
                               warnings=[e.get("message", "parse error")
                                         for e in parsed.errors])]
        else:
            raise UnsupportedInputError(f"offline provider cannot handle {it!r}")
        hyps: List[Hypothesis] = []
        base_alts = res.alternatives[:max_alts]
        for idx, (latex, conf) in enumerate([(res.latex, res.confidence)] + base_alts):
            if idx == 0:
                hyps.append(Hypothesis(latex=latex, confidence=conf, provider=self.name,
                                       ast=res.ast if res.valid else None,
                                       valid=res.valid, warnings=list(res.warnings),
                                       metadata={"offline_glyphs": res.glyphs}))
            else:
                parsed = parse_latex(latex, repair=repair)
                hyps.append(Hypothesis(latex=parsed.latex if parsed.valid else latex,
                                       confidence=conf, provider=self.name,
                                       ast=parsed.ast if parsed.valid else None,
                                       valid=parsed.valid,
                                       warnings=list(parsed.warnings)))
        return hyps


# ---------------------------------------------------------------------------
# Fixture provider
# ---------------------------------------------------------------------------

class FixtureProvider(HandwritingProvider):
    """Replay recorded hypotheses keyed by the SHA-256 of the request."""

    name = "fixture"

    def __init__(self, fixtures_dir: Optional[str] = None,
                 entries: Optional[Dict[str, List[Dict[str, Any]]]] = None) -> None:
        self.fixtures_dir = fixtures_dir
        self._entries: Dict[str, List[Dict[str, Any]]] = dict(entries or {})
        self._loaded = False

    def capabilities(self) -> Capabilities:
        available = bool(self._entries) or bool(
            self.fixtures_dir and os.path.isdir(self.fixtures_dir))
        return Capabilities(
            name=self.name, version=PROVIDER_VERSION,
            input_types=("strokes", "image", "svg", "text", "latex"),
            offline=True, available=available, priority=80,
            description="Deterministic replay of recorded recognition fixtures.")

    def _load(self) -> None:
        if self._loaded:
            return
        self._loaded = True
        if not self.fixtures_dir or not os.path.isdir(self.fixtures_dir):
            return
        for fname in sorted(os.listdir(self.fixtures_dir)):
            if not fname.endswith(".json"):
                continue
            path = os.path.join(self.fixtures_dir, fname)
            try:
                with open(path, "r", encoding="utf-8") as fh:
                    data = json.load(fh)
            except (OSError, json.JSONDecodeError):
                continue
            if isinstance(data, dict) and "cases" in data and isinstance(data["cases"], list):
                for case in data["cases"]:
                    if not isinstance(case, dict):
                        continue
                    hyps = case.get("hypotheses")
                    if not isinstance(hyps, list):
                        continue
                    fp = case.get("fingerprint")
                    if not fp:
                        try:
                            req = RecognitionRequest(
                                input_type=case.get("input_type", "auto"),
                                payload=case.get("payload"),
                                options={"domain": case.get("domain", "math")})
                            fp = req.fingerprint()
                        except Exception:
                            continue
                    self._entries[str(fp)] = hyps
            elif isinstance(data, dict):
                for fp, hyps in data.items():
                    if isinstance(hyps, list):
                        self._entries[str(fp)] = hyps
            elif isinstance(data, list):
                for case in data:
                    if isinstance(case, dict) and case.get("fingerprint"):
                        hyps = case.get("hypotheses")
                        if isinstance(hyps, list):
                            self._entries[str(case["fingerprint"])] = hyps

    def recognize(self, request: RecognitionRequest) -> List[Hypothesis]:
        self._load()
        fp = request.fingerprint()
        entries = self._entries.get(fp)
        if not entries:
            return []
        return hypotheses_from_wire(entries, provider=self.name)


# ---------------------------------------------------------------------------
# Wire helpers for external providers
# ---------------------------------------------------------------------------

WIRE_OPTION_KEYS = ("domain", "language", "hints", "max_alternatives",
                    "chem_subscripts", "repair")


def encode_wire_request(request: RecognitionRequest) -> Dict[str, Any]:
    """Convert a request into the JSON wire format used by external providers."""
    payload = request.payload
    encoding = "json"
    if isinstance(payload, (bytes, bytearray)):
        payload = base64.b64encode(bytes(payload)).decode("ascii")
        encoding = "base64"
    opts = {k: request.options[k] for k in WIRE_OPTION_KEYS if k in request.options}
    return {
        "input_type": request.input_type,
        "mime_type": request.mime_type,
        "payload": payload,
        "payload_encoding": encoding,
        "options": opts,
    }


def _validated_hypothesis(item: Any, provider: str, index: int) -> Hypothesis:
    if not isinstance(item, dict):
        raise ProviderUnavailableError(
            "provider returned a non-object hypothesis",
            details={"provider": provider, "index": index})
    latex = item.get("latex")
    if not isinstance(latex, str) or not latex.strip():
        raise ProviderUnavailableError(
            "provider returned a hypothesis without a non-empty 'latex' string",
            details={"provider": provider, "index": index})
    if len(latex) > MAX_LATEX_CHARS:
        raise ProviderUnavailableError(
            "provider hypothesis exceeds maximum LaTeX length",
            details={"provider": provider, "index": index, "limit": MAX_LATEX_CHARS})
    conf = item.get("confidence", 0.5)
    if isinstance(conf, bool) or not isinstance(conf, (int, float)):
        raise ProviderUnavailableError(
            "provider hypothesis has non-numeric confidence",
            details={"provider": provider, "index": index})
    try:
        conf_f = float(conf)
    except (TypeError, ValueError):
        raise ProviderUnavailableError("provider hypothesis has invalid confidence")
    if conf_f != conf_f:  # NaN
        raise ProviderUnavailableError("provider hypothesis has NaN confidence")
    ast = item.get("ast") if isinstance(item.get("ast"), dict) else None
    warnings = item.get("warnings")
    if not isinstance(warnings, list):
        warnings = []
    warnings = [str(w)[:300] for w in warnings[:20]]
    metadata = item.get("metadata") if isinstance(item.get("metadata"), dict) else {}
    valid = item.get("valid") if isinstance(item.get("valid"), bool) else None
    return Hypothesis(latex=latex.strip(), confidence=clamp(conf_f), provider=provider,
                      ast=ast, valid=valid, warnings=warnings, metadata=metadata)


def hypotheses_from_wire(data: Any, *, provider: str) -> List[Hypothesis]:
    """Parse a provider response (``{"hypotheses": [...]}`` or a list)."""
    if isinstance(data, dict):
        items = data.get("hypotheses")
        if items is None:
            items = data.get("results")
    else:
        items = data
    if not isinstance(items, list):
        raise ProviderUnavailableError(
            "provider response must be a list or an object with 'hypotheses'",
            details={"provider": provider})
    if len(items) > 20:
        items = items[:20]
    return [_validated_hypothesis(item, provider, idx) for idx, item in enumerate(items)]


# ---------------------------------------------------------------------------
# Subprocess provider
# ---------------------------------------------------------------------------

class SubprocessProvider(HandwritingProvider):
    """Run an external recognizer executable with JSON over stdin/stdout."""

    def __init__(self, name: str = "subprocess", command: Optional[Any] = None,
                 timeout_ms: int = 10000, max_response_bytes: int = 2_000_000,
                 env: Optional[Dict[str, str]] = None,
                 input_types: Sequence[str] = ("strokes", "image", "svg", "text", "latex"),
                 description: str = "") -> None:
        self.name = name
        if isinstance(command, str):
            command = shlex.split(command)
        self.command: Optional[List[str]] = list(command) if command else None
        self.timeout_s = max(0.001, timeout_ms / 1000.0)
        self.max_response_bytes = max_response_bytes
        self.extra_env = dict(env or {})
        self.input_types = tuple(input_types)
        self.description = description or (
            "External recognizer executable speaking JSON over stdin/stdout.")

    def capabilities(self) -> Capabilities:
        available = bool(self.command) and (os.path.exists(self.command[0]) or
                                            bool(self.command and self._which(self.command[0])))
        return Capabilities(
            name=self.name, version=PROVIDER_VERSION, input_types=self.input_types,
            output_formats=("latex", "ast"), offline=True, available=available,
            priority=60, description=self.description)

    @staticmethod
    def _which(exe: str) -> Optional[str]:
        if os.path.sep in exe:
            return exe if os.access(exe, os.X_OK) else None
        for d in os.environ.get("PATH", "").split(os.pathsep):
            p = os.path.join(d, exe)
            if os.access(p, os.X_OK):
                return p
        return None

    def recognize(self, request: RecognitionRequest) -> List[Hypothesis]:
        if not self.command:
            raise ProviderUnavailableError(
                f"provider {self.name!r} is not configured (no command)",
                details={"provider": self.name})
        wire = encode_wire_request(request)
        payload = json.dumps(wire, ensure_ascii=False).encode("utf-8")
        if len(payload) > MAX_PAYLOAD_BYTES:
            raise InvalidInputError("request exceeds external provider payload limit")
        timeout_ms = request.options.get("timeout_ms")
        timeout_s = (timeout_ms / 1000.0) if timeout_ms else self.timeout_s
        env = os.environ.copy()
        env.update(self.extra_env)
        try:
            proc = subprocess.run(
                self.command, input=payload, stdout=subprocess.PIPE,
                stderr=subprocess.PIPE, timeout=timeout_s, check=False, env=env)
        except FileNotFoundError as exc:
            raise ProviderUnavailableError(
                f"provider executable not found: {self.command[0]!r}",
                details={"provider": self.name}) from exc
        except subprocess.TimeoutExpired as exc:
            raise ProviderTimeoutError(
                f"provider {self.name!r} timed out after {timeout_s:.2f}s",
                details={"provider": self.name, "timeout_ms": int(timeout_s * 1000)}) from exc
        except OSError as exc:
            raise ProviderUnavailableError(
                f"could not launch provider {self.name!r}: {exc}",
                details={"provider": self.name}) from exc
        if proc.returncode != 0:
            stderr = proc.stderr.decode("utf-8", "replace")[-500:]
            raise ProviderUnavailableError(
                f"provider {self.name!r} exited with status {proc.returncode}",
                details={"provider": self.name, "returncode": proc.returncode,
                         "stderr": stderr})
        raw = proc.stdout
        if len(raw) > self.max_response_bytes:
            raise ProviderUnavailableError(
                f"provider {self.name!r} response too large",
                details={"provider": self.name, "limit": self.max_response_bytes})
        try:
            data = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ProviderUnavailableError(
                f"provider {self.name!r} returned invalid JSON: {exc}",
                details={"provider": self.name}) from exc
        return hypotheses_from_wire(data, provider=self.name)


# ---------------------------------------------------------------------------
# HTTP provider
# ---------------------------------------------------------------------------

class HttpProvider(HandwritingProvider):
    """POST requests to a configured recognition HTTP endpoint."""

    def __init__(self, name: str = "http", url: Optional[str] = None,
                 token: Optional[str] = None, timeout_ms: int = 10000,
                 max_response_bytes: int = 2_000_000,
                 headers: Optional[Dict[str, str]] = None,
                 input_types: Sequence[str] = ("strokes", "image", "svg", "text", "latex"),
                 description: str = "") -> None:
        self.name = name
        self.url = url
        self.token = token if token is not None else os.environ.get("HANDWRITING_HTTP_TOKEN")
        self.timeout_s = max(0.001, timeout_ms / 1000.0)
        self.max_response_bytes = max_response_bytes
        self.headers = dict(headers or {})
        self.input_types = tuple(input_types)
        self.description = description or "HTTP JSON recognition endpoint."

    def capabilities(self) -> Capabilities:
        return Capabilities(
            name=self.name, version=PROVIDER_VERSION, input_types=self.input_types,
            output_formats=("latex", "ast"), offline=False,
            available=bool(self.url), priority=50, description=self.description)

    def recognize(self, request: RecognitionRequest) -> List[Hypothesis]:
        if not self.url:
            raise ProviderUnavailableError(
                f"provider {self.name!r} is not configured (no URL)",
                details={"provider": self.name})
        wire = encode_wire_request(request)
        payload = json.dumps(wire, ensure_ascii=False).encode("utf-8")
        if len(payload) > MAX_PAYLOAD_BYTES:
            raise InvalidInputError("request exceeds HTTP provider payload limit")
        timeout_ms = request.options.get("timeout_ms")
        timeout_s = (timeout_ms / 1000.0) if timeout_ms else self.timeout_s
        headers = {"Content-Type": "application/json", "Accept": "application/json",
                   "User-Agent": "wysiwyg-handwriting-pipeline/1.0"}
        headers.update(self.headers)
        if self.token:
            headers["Authorization"] = "Bearer " + self.token
        req = urllib.request.Request(self.url, data=payload, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=timeout_s) as resp:
                raw = resp.read(self.max_response_bytes + 1)
        except urllib.error.HTTPError as exc:
            body = b""
            try:
                body = exc.read(512)
            except Exception:
                pass
            raise ProviderUnavailableError(
                f"HTTP provider {self.name!r} returned status {exc.code}",
                details={"provider": self.name, "status": exc.code,
                         "body": body.decode("utf-8", "replace")}) from exc
        except (socket.timeout, TimeoutError) as exc:
            raise ProviderTimeoutError(
                f"HTTP provider {self.name!r} timed out after {timeout_s:.2f}s",
                details={"provider": self.name}) from exc
        except urllib.error.URLError as exc:
            reason = getattr(exc, "reason", exc)
            if isinstance(reason, (socket.timeout, TimeoutError)):
                raise ProviderTimeoutError(
                    f"HTTP provider {self.name!r} timed out after {timeout_s:.2f}s",
                    details={"provider": self.name}) from exc
            raise ProviderUnavailableError(
                f"HTTP provider {self.name!r} request failed: {reason}",
                details={"provider": self.name}) from exc
        if len(raw) > self.max_response_bytes:
            raise ProviderUnavailableError(
                f"HTTP provider {self.name!r} response too large",
                details={"provider": self.name, "limit": self.max_response_bytes})
        try:
            data = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ProviderUnavailableError(
                f"HTTP provider {self.name!r} returned invalid JSON: {exc}",
                details={"provider": self.name}) from exc
        return hypotheses_from_wire(data, provider=self.name)


# ---------------------------------------------------------------------------
# Registry & default configuration
# ---------------------------------------------------------------------------

class ProviderRegistry:
    def __init__(self) -> None:
        self._providers: Dict[str, HandwritingProvider] = {}

    def register(self, provider: HandwritingProvider, *, replace: bool = False) -> None:
        name = getattr(provider, "name", None)
        if not isinstance(name, str) or not name:
            raise InvalidInputError("provider must have a non-empty string 'name'")
        if name in self._providers and not replace:
            raise InvalidInputError(f"provider {name!r} is already registered")
        self._providers[name] = provider

    def unregister(self, name: str) -> None:
        self._providers.pop(name, None)

    def get(self, name: str) -> HandwritingProvider:
        try:
            return self._providers[name]
        except KeyError:
            raise ProviderNotFoundError(
                f"unknown provider {name!r}",
                details={"available": sorted(self._providers)})

    def names(self) -> List[str]:
        return sorted(self._providers)

    def all(self) -> List[HandwritingProvider]:
        return [self._providers[n] for n in self.names()]

    def describe(self) -> List[Dict[str, Any]]:
        out = []
        for p in self.all():
            try:
                cap = p.capabilities()
            except Exception as exc:  # pragma: no cover
                cap = Capabilities(name=p.name, available=False,
                                   description=f"capability error: {exc}")
            out.append(cap.to_dict())
        return out


def register_builtin_providers(registry: ProviderRegistry) -> None:
    registry.register(OfflineProvider())
    registry.register(FixtureProvider(os.environ.get("HANDWRITING_FIXTURES")))


def build_default_registry(env: Optional[Dict[str, str]] = None) -> ProviderRegistry:
    """Create a registry populated from environment configuration.

    Recognised variables:

    * ``HANDWRITING_SUBPROCESS_CMD`` - command line for a subprocess provider
    * ``HANDWRITING_HTTP_URL`` / ``HANDWRITING_HTTP_TOKEN`` - HTTP provider
    * ``HANDWRITING_FIXTURES`` - fixture JSON directory
    """
    source = os.environ if env is None else env
    reg = ProviderRegistry()
    reg.register(OfflineProvider())
    reg.register(FixtureProvider(source.get("HANDWRITING_FIXTURES")))
    sub_cmd = source.get("HANDWRITING_SUBPROCESS_CMD")
    if sub_cmd:
        reg.register(SubprocessProvider(
            name="subprocess", command=sub_cmd,
            timeout_ms=int(source.get("HANDWRITING_SUBPROCESS_TIMEOUT_MS", "10000"))))
    http_url = source.get("HANDWRITING_HTTP_URL")
    if http_url:
        reg.register(HttpProvider(
            name="http", url=http_url,
            token=source.get("HANDWRITING_HTTP_TOKEN"),
            timeout_ms=int(source.get("HANDWRITING_HTTP_TIMEOUT_MS", "10000"))))
    return reg


def default_provider_chain(registry: ProviderRegistry,
                           env: Optional[Dict[str, str]] = None) -> List[str]:
    """Ordered provider names used when a request does not pin one."""
    source = os.environ if env is None else env
    custom = source.get("HANDWRITING_PROVIDERS")
    if custom:
        names = [n.strip() for n in custom.split(",") if n.strip()]
        return [n for n in names if n in registry.names()]
    names = registry.names()
    preferred = [n for n in ("subprocess", "http") if n in names]
    chain = list(preferred)
    if "offline" in names:
        chain.append("offline")
    for p in sorted(registry.all(), key=lambda prov: -prov.capabilities().priority):
        if p.name not in chain and p.name != "fixture":
            chain.append(p.name)
    return chain


def register_plugin(spec: str, registry: Optional[ProviderRegistry] = None) -> HandwritingProvider:
    """Load a provider factory from ``module:attribute`` (or ``module``)."""
    import importlib
    if ":" in spec:
        module_name, attr = spec.split(":", 1)
    else:
        module_name, attr = spec, "PROVIDER"
    module = importlib.import_module(module_name)
    if not hasattr(module, attr):
        raise InvalidInputError(f"plugin {spec!r} has no attribute {attr!r}")
    obj = getattr(module, attr)
    provider = obj() if callable(obj) and not hasattr(obj, "recognize") else obj
    if registry is not None:
        registry.register(provider, replace=True)
    return provider
