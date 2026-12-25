"""An independent model of Windows Installer execution sequencing.

This module does not use the package validator.  It reads the tables of a
parsed package and checks the deferred uninstall-data action against the
documented Windows Installer rules:

* deferred actions carry ``msidbCustomActionTypeInScript`` (0x400) and are
  written into the installation script instead of running while the sequence
  is turned into a script;
* an impersonated deferred action does not carry
  ``msidbCustomActionTypeNoImpersonate`` (0x800);
* the action must be sequenced after InstallInitialize and before
  InstallFinalize, and after RemoveFiles for the data removal to happen after
  the installed files are gone;
* a deferred action cannot read arbitrary session properties.  Data reaches it
  either through the CustomActionData property (set by an earlier property
  assignment custom action whose property name is the action name) or, for an
  executable custom action, through the Target command line, which Windows
  Installer formats while it writes the script.
"""

from __future__ import annotations

import re

from dataclasses import dataclass, field
from typing import Callable, Dict, Iterable, List, Optional, Sequence, Tuple

# Basic custom action types (low six bits of the Type column).
TYPE_MASK = 0x3F
BASIC_TYPES: Dict[int, Tuple[str, str]] = {
    1: ("dll", "binary"),
    2: ("exe", "binary"),
    5: ("jscript", "binary"),
    6: ("vbscript", "binary"),
    17: ("dll", "file"),
    18: ("exe", "file"),
    19: ("error", "none"),
    21: ("jscript", "file"),
    22: ("vbscript", "file"),
    34: ("exe", "directory"),
    35: ("directory", "directory"),
    37: ("jscript", "text"),
    38: ("vbscript", "text"),
    50: ("exe", "property"),
    51: ("property", "none"),
    53: ("jscript", "property"),
    54: ("vbscript", "property"),
}

# Option flag bits from the CustomAction table documentation.
FLAG_CONTINUE = 0x40
FLAG_ASYNC = 0x80
FLAG_ROLLBACK_OR_FIRST = 0x100
FLAG_COMMIT_OR_ONCE = 0x200
FLAG_IN_SCRIPT = 0x400
FLAG_NO_IMPERSONATE = 0x800
FLAG_64BIT_SCRIPT = 0x1000
FLAG_HIDE_TARGET = 0x2000
FLAG_TS_AWARE = 0x4000

SCRIPT_STANDARD_ACTIONS = {
    "InstallInitialize",
    "ProcessComponents",
    "UnpublishFeatures",
    "RemoveRegistryValues",
    "RemoveShortcuts",
    "RemoveFiles",
    "RemoveFolders",
    "InstallFiles",
    "CreateShortcuts",
    "WriteRegistryValues",
    "RegisterUser",
    "RegisterProduct",
    "PublishFeatures",
    "PublishProduct",
    "InstallFinalize",
}


@dataclass
class ActionType:
    raw: int
    basic: int
    kind: str
    source_kind: str
    execution: str  # immediate, deferred, rollback, commit
    impersonates: bool
    continue_on_error: bool
    asynchronous: bool
    hide_target: bool
    ts_aware: bool
    sixty_four_bit_script: bool

    @property
    def deferred(self) -> bool:
        return self.execution == "deferred"

    @property
    def in_script(self) -> bool:
        return self.execution in ("deferred", "rollback", "commit")


def decode_action_type(type_value: int) -> ActionType:
    raw = int(type_value or 0)
    basic = raw & TYPE_MASK
    kind, source_kind = BASIC_TYPES.get(basic, ("unknown", "unknown"))
    if raw & FLAG_IN_SCRIPT:
        if raw & FLAG_ROLLBACK_OR_FIRST:
            execution = "rollback"
        elif raw & FLAG_COMMIT_OR_ONCE:
            execution = "commit"
        else:
            execution = "deferred"
        impersonates = not bool(raw & FLAG_NO_IMPERSONATE)
    else:
        execution = "immediate"
        # NoImpersonate is ignored (and warned about by ICE68) on an
        # immediate action; the action runs as the installing user.
        impersonates = True
    return ActionType(
        raw=raw,
        basic=basic,
        kind=kind,
        source_kind=source_kind,
        execution=execution,
        impersonates=impersonates,
        continue_on_error=bool(raw & FLAG_CONTINUE),
        asynchronous=bool(raw & FLAG_ASYNC),
        hide_target=bool(raw & FLAG_HIDE_TARGET),
        ts_aware=bool(raw & FLAG_TS_AWARE),
        sixty_four_bit_script=bool(raw & FLAG_64BIT_SCRIPT),
    )


# ---------------------------------------------------------------------------
# Conditional expression evaluator (the subset used by package sequences)
# ---------------------------------------------------------------------------


class ConditionError(ValueError):
    pass


def _tokenize(expression: str) -> List[str]:
    tokens: List[str] = []
    index = 0
    text = expression
    while index < len(text):
        ch = text[index]
        if ch.isspace():
            index += 1
            continue
        if ch in "(),":
            tokens.append(ch)
            index += 1
            continue
        if ch == '"':
            end = text.find('"', index + 1)
            if end < 0:
                raise ConditionError("unterminated string in condition: " + expression)
            tokens.append(text[index:end + 1])
            index = end + 1
            continue
        two = text[index:index + 2]
        if two in ("<>", "<=", ">=", "~=", "!=", "><", "<<", ">>"):
            tokens.append(two)
            index += 2
            continue
        if ch in "=<>":
            tokens.append(ch)
            index += 1
            continue
        start = index
        while index < len(text) and (text[index].isalnum() or text[index] in "_.%$?&!{}"):
            index += 1
        if start == index:
            raise ConditionError(f"unexpected character {ch!r} in condition: {expression}")
        tokens.append(text[start:index])
    return tokens


class _ConditionParser:
    def __init__(self, tokens: Sequence[str], properties: Dict[str, str]):
        self.tokens = list(tokens)
        self.pos = 0
        self.properties = properties

    def peek(self) -> Optional[str]:
        return self.tokens[self.pos] if self.pos < len(self.tokens) else None

    def take(self) -> str:
        token = self.peek()
        if token is None:
            raise ConditionError("unexpected end of condition")
        self.pos += 1
        return token

    def parse(self) -> bool:
        value = self.parse_or()
        if self.peek() is not None:
            raise ConditionError("unexpected token in condition: " + str(self.peek()))
        return value

    def parse_or(self) -> bool:
        value = self.parse_and()
        while self.peek() is not None and self.peek().upper() == "OR":
            self.take()
            right = self.parse_and()
            value = value or right
        return value

    def parse_and(self) -> bool:
        value = self.parse_not()
        while self.peek() is not None and self.peek().upper() == "AND":
            self.take()
            right = self.parse_not()
            value = value and right
        return value

    def parse_not(self) -> bool:
        if self.peek() is not None and self.peek().upper() == "NOT":
            self.take()
            return not self.parse_not()
        return self.parse_primary()

    def parse_primary(self) -> bool:
        token = self.peek()
        if token == "(":
            self.take()
            value = self.parse_or()
            if self.peek() != ")":
                raise ConditionError("missing closing parenthesis in condition")
            self.take()
            return value
        left = self.parse_value()
        operator = self.peek()
        if operator in ("=", "<>", "!=", "<", ">", "<=", ">=", "~=", "><", "<<", ">>"):
            self.take()
            right = self.parse_value()
            return self.compare(left, operator, right)
        return self.truth(left)

    def parse_value(self) -> Tuple[str, bool]:
        token = self.take()
        if token.startswith('"') and token.endswith('"'):
            return token[1:-1], True
        if token.startswith("%") and len(token) > 1:
            # Environment variables are outside the modelled properties.
            return "", False
        lowered = token.lower()
        if lowered == "true":
            return "1", True
        if lowered == "false":
            return "0", True
        stripped = token.lstrip("+-")
        if stripped.isdigit():
            return token, True
        raw = self.properties.get(token)
        if raw is None:
            # Nonexistent properties are treated as empty strings.
            raw = ""
        return str(raw), False

    @staticmethod
    def _as_int(value: str) -> Optional[int]:
        text = value.strip()
        if text and (text.isdigit() or (text[0] in "+-" and text[1:].isdigit())):
            try:
                return int(text, 10)
            except ValueError:
                return None
        return None

    def truth(self, value: Tuple[str, bool]) -> bool:
        text, _literal = value
        if text == "":
            return False
        number = self._as_int(text)
        if number is not None:
            return number != 0
        return True

    def compare(self, left: Tuple[str, bool], operator: str, right: Tuple[str, bool]) -> bool:
        left_text, _ = left
        right_text, _ = right
        left_int = self._as_int(left_text)
        right_int = self._as_int(right_text)
        if operator in ("=", "<>", "!=", "~="):
            if left_int is not None and right_int is not None:
                equal = left_int == right_int
            elif operator == "~=":
                equal = left_text.lower() == right_text.lower()
            else:
                equal = left_text == right_text
            if operator in ("=", "~="):
                return equal
            return not equal
        if left_int is None or right_int is None:
            if operator == "<>":
                return True
            return False
        if operator == "<":
            return left_int < right_int
        if operator == ">":
            return left_int > right_int
        if operator == "<=":
            return left_int <= right_int
        if operator == ">=":
            return left_int >= right_int
        if operator == "><":
            return right_text in left_text
        if operator == "<<":
            return left_text.startswith(right_text)
        if operator == ">>":
            return left_text.endswith(right_text)
        raise ConditionError("unsupported comparison operator: " + operator)


def evaluate_condition(expression: Optional[str], properties: Dict[str, str]) -> bool:
    """Evaluate a sequence Condition the way MsiEvaluateCondition does for the
    subset of syntax a package sequence uses.  An empty condition is true."""
    if expression is None or str(expression).strip() == "":
        return True
    tokens = _tokenize(str(expression))
    return _ConditionParser(tokens, properties).parse()


# ---------------------------------------------------------------------------
# Script generation and execution simulation
# ---------------------------------------------------------------------------


@dataclass
class TimelineEvent:
    phase: str  # "generation", "script", "commit", "rollback", "after", "ui"
    kind: str  # "standard", "immediate-ca", "schedule", "deferred-ca", "rollback-ca", "commit-ca", "failure"
    action: str
    sequence: int
    detail: Dict[str, object] = field(default_factory=dict)

    def __str__(self) -> str:
        return f"{self.phase}:{self.kind}:{self.action}@{self.sequence}"


def format_installer_string(value: str, properties: Dict[str, str]) -> str:
    """Expand [Property] tokens the way Windows Installer formats a string."""
    text = str(value or "")
    out: List[str] = []
    index = 0
    while index < len(text):
        if text[index] == "[":
            end = text.find("]", index + 1)
            if end > index:
                name = text[index + 1:end]
                replacement = properties.get(name)
                if replacement is None:
                    out.append(text[index:end + 1])
                else:
                    out.append(str(replacement))
                index = end + 1
                continue
        out.append(text[index])
        index += 1
    return "".join(out)


@dataclass
class SimulationResult:
    events: List[TimelineEvent]
    script: List[TimelineEvent]
    rollback_script: List[TimelineEvent]
    commit_script: List[TimelineEvent]
    properties_at_schedule: Dict[str, Dict[str, str]]
    scheduled_data: Dict[str, Dict[str, str]]
    skipped: List[Tuple[str, int, str]]
    final_properties: Dict[str, str]

    def event_names(self, phase: Optional[str] = None, kind: Optional[str] = None) -> List[str]:
        return [
            event.action
            for event in self.events
            if (phase is None or event.phase == phase) and (kind is None or event.kind == kind)
        ]


def simulate_execute_sequence(
    sequence_rows: Sequence[Dict[str, object]],
    custom_actions: Sequence[Dict[str, object]],
    initial_properties: Dict[str, str],
    *,
    handler: Optional[Callable[[TimelineEvent, SimulationResult, Dict[str, object]], None]] = None,
    fail_script_action: Optional[str] = None,
    run_ui_sequence: Optional[Sequence[Dict[str, object]]] = None,
) -> SimulationResult:
    """Simulate one pass of InstallExecuteSequence.

    Immediate custom actions run while the sequence is processed into the
    script.  Standard actions and deferred custom actions between
    InstallInitialize and InstallFinalize are written into the script and run
    when InstallFinalize executes it.  Property assignment custom actions
    (type 51) update the simulated session properties; the value of a property
    named after a deferred action is captured as that action's
    CustomActionData when the action is written into the script.
    """
    actions = {str(row["Action"]): row for row in custom_actions}
    properties = {str(key): str(value) for key, value in initial_properties.items()}
    result = SimulationResult([], [], [], [], {}, {}, [], properties)
    script_pending: List[TimelineEvent] = []
    in_script = False

    def note(event: TimelineEvent, state: Dict[str, object]) -> None:
        result.events.append(event)
        if handler is not None:
            handler(event, result, state)

    def run_script(state: Dict[str, object]) -> None:
        failed = False
        for op in script_pending:
            if fail_script_action is not None and op.action == fail_script_action:
                failed = True
                result.events.append(TimelineEvent("script", "failure", op.action, op.sequence))
                break
            if op.kind == "schedule":
                executed = TimelineEvent("script", "deferred-ca", op.action, op.sequence, dict(op.detail))
            else:
                executed = op
            result.events.append(executed)
            if handler is not None:
                handler(executed, result, state)
        if failed:
            for op in sorted(result.rollback_script, key=lambda item: item.sequence, reverse=True):
                rollback_event = TimelineEvent("rollback", op.kind, op.action, op.sequence, dict(op.detail))
                result.events.append(rollback_event)
                if handler is not None:
                    handler(rollback_event, result, state)
            return
        for op in result.commit_script:
            commit_event = TimelineEvent("commit", op.kind, op.action, op.sequence, dict(op.detail))
            result.events.append(commit_event)
            if handler is not None:
                handler(commit_event, result, state)

    # The UI sequence runs first in the client process.  Only immediate custom
    # actions run there; deferred custom actions are invalid in it.
    if run_ui_sequence:
        ui_state: Dict[str, object] = {}
        for row in sorted(run_ui_sequence, key=lambda item: int(item["Sequence"] or 0)):
            action = str(row["Action"])
            seq = int(row["Sequence"] or 0)
            if not evaluate_condition(row.get("Condition"), properties):  # type: ignore[arg-type]
                result.skipped.append((action, seq, "ui condition false"))
                continue
            row_action = actions.get(action)
            if row_action is not None:
                info = decode_action_type(int(row_action["Type"] or 0))
                if info.in_script:
                    result.skipped.append((action, seq, "deferred custom action in UI sequence"))
                    continue
                event = TimelineEvent("ui", "immediate-ca", action, seq)
                note(event, ui_state)
                if info.basic == 51:
                    properties[str(row_action.get("Source") or "")] = format_installer_string(
                        str(row_action.get("Target") or ""), properties
                    )

    state: Dict[str, object] = {}
    ordered = sorted(sequence_rows, key=lambda item: int(item["Sequence"] or 0))
    for row in ordered:
        action = str(row["Action"])
        seq = int(row["Sequence"] or 0)
        condition = row.get("Condition")
        if not evaluate_condition(condition, properties):  # type: ignore[arg-type]
            result.skipped.append((action, seq, "condition false"))
            continue
        row_action = actions.get(action)
        if row_action is not None:
            info = decode_action_type(int(row_action["Type"] or 0))
            if info.execution == "rollback":
                if in_script:
                    result.rollback_script.append(TimelineEvent("script", "rollback-ca", action, seq, {"row": row_action}))
                continue
            if info.execution == "commit":
                if in_script:
                    result.commit_script.append(TimelineEvent("commit", "commit-ca", action, seq, {"row": row_action}))
                continue
            if info.execution == "deferred" and in_script:
                detail: Dict[str, object] = {"row": row_action, "info": info}
                data: Dict[str, str] = {}
                if info.kind == "exe":
                    resolved = format_installer_string(str(row_action.get("Target") or ""), properties)
                    detail["formatted_target"] = resolved
                    data["target"] = resolved
                else:
                    # DLL and script custom actions read CustomActionData.
                    data["CustomActionData"] = properties.get(action, "")
                result.properties_at_schedule[action] = dict(properties)
                result.scheduled_data[action] = data
                script_pending.append(TimelineEvent("generation", "schedule", action, seq, detail))
                continue
            if info.execution == "deferred" and not in_script:
                result.skipped.append((action, seq, "deferred custom action outside the script"))
                continue
            # Immediate custom action: runs while the sequence is processed.
            event = TimelineEvent("generation", "immediate-ca", action, seq, {"row": row_action, "info": info})
            note(event, state)
            if info.basic == 51:
                target_name = str(row_action.get("Source") or "")
                properties[target_name] = format_installer_string(str(row_action.get("Target") or ""), properties)
            continue
        # A standard action.
        if action == "InstallInitialize":
            in_script = True
            note(TimelineEvent("generation", "standard", action, seq), state)
            continue
        if action == "InstallFinalize":
            in_script = False
            note(TimelineEvent("generation", "standard", action, seq), state)
            run_script(state)
            continue
        if in_script and action in SCRIPT_STANDARD_ACTIONS:
            script_pending.append(TimelineEvent("script", "standard", action, seq))
            continue
        note(TimelineEvent("generation", "standard", action, seq), state)

    if in_script:
        result.skipped.append(("InstallFinalize", 0, "missing InstallFinalize"))
    result.final_properties = dict(properties)
    result.script = list(script_pending)
    return result


# ---------------------------------------------------------------------------
# Table-level verification of the uninstall-data action
# ---------------------------------------------------------------------------


@dataclass
class Finding:
    severity: str  # "error" or "warning"
    code: str
    message: str


@dataclass
class PackageView:
    """The parts of a parsed package the verifier looks at."""

    tables: Dict[str, List[Dict[str, object]]]
    streams: Dict[str, bytes]  # decoded stream names, e.g. "Binary.Name"
    cab: Dict[str, bytes]


def _decode_msi_stream_name(name: str) -> Tuple[str, bool]:
    # The package reader keeps the compound-file stream names encoded.  The
    # encoding maps pairs of base64 characters to 0x3800-0x47ff and single
    # characters to 0x4800-0x483f.  Table streams begin with U+4840.
    is_table = name.startswith("\u4840")
    text = name[1:] if is_table else name
    alphabet = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz._"
    out: List[str] = []
    for ch in text:
        value = ord(ch)
        if 0x3800 <= value < 0x4800:
            value -= 0x3800
            out.append(alphabet[value & 0x3F])
            out.append(alphabet[value >> 6])
        elif 0x4800 <= value < 0x4840:
            out.append(alphabet[value - 0x4800])
        else:
            out.append(ch)
    return "".join(out), is_table


def package_view(package) -> PackageView:
    decoded: Dict[str, bytes] = {}
    for key, data in package.streams.items():
        try:
            name, is_table = _decode_msi_stream_name(key)
        except Exception:  # pragma: no cover - defensive
            name, is_table = str(key), False
        if not is_table:
            decoded[name] = data
    return PackageView(tables=package.tables, streams=decoded, cab=package.cab)


def _stream_lookup(view: PackageView, name: str) -> Optional[bytes]:
    if name in view.streams:
        return view.streams[name]
    for key, data in view.streams.items():
        if key.lower() == name.lower():
            return data
    return None


def _row_by(rows: Iterable[Dict[str, object]], key: str) -> Dict[str, Dict[str, object]]:
    return {str(row[key]): row for row in rows}


def _sequence_map(rows: Iterable[Dict[str, object]]) -> Dict[str, int]:
    return {str(row["Action"]): int(row["Sequence"] or 0) for row in rows}


def _is_pe(data: bytes) -> bool:
    return len(data) > 0x40 and data[:2] == b"MZ"


def _bracket_tokens(text: str) -> List[str]:
    tokens: List[str] = []
    index = 0
    while index < len(text):
        start = text.find("[", index)
        if start < 0:
            break
        end = text.find("]", start + 1)
        if end < 0:
            break
        tokens.append(text[start:end + 1])
        index = end + 1
    return tokens


def _choice_properties(condition: str, data_texts: Iterable[str], action_name: str) -> List[str]:
    text = " ".join([condition or "", *data_texts])
    candidates: List[str] = []
    for token in re.findall(r"[A-Za-z_][A-Za-z0-9_]*", text):
        if not token.isupper():
            continue
        if token in (
            "REMOVE", "UPGRADINGPRODUCTCODE", "INSTALLED", "UILEVEL", "PRODUCTCODE",
            "VERSIONNT", "VERSIONNT64", "LOCALAPPDATAFOLDER", "COMMENTS", "AND", "OR", "NOT",
        ):
            continue
        if any(part in token for part in ("REMOVE", "KEEP", "PURGE", "DATA", "DELETE")) and token != action_name.upper():
            if token not in candidates:
                candidates.append(token)
    return candidates


def verify_uninstall_data_action(
    view: PackageView,
    action_name: str = "FormularlyRemoveData",
    *,
    expected_folders: Sequence[str] = ("ole", "runtime", "certificates"),
    target_properties: Optional[Dict[str, str]] = None,
) -> Dict[str, object]:
    """Check the package tables for the deferred uninstall-data action.

    Returns a report with ``errors`` and ``warnings`` (lists of Finding) plus a
    description of the action and the resolved schedule-time data.
    """
    errors: List[Finding] = []
    warnings: List[Finding] = []

    def error(code: str, message: str) -> None:
        errors.append(Finding("error", code, message))

    def warn(code: str, message: str) -> None:
        warnings.append(Finding("warning", code, message))

    tables = view.tables
    custom_actions = tables.get("CustomAction", [])
    execute_rows = tables.get("InstallExecuteSequence", [])
    ui_rows = tables.get("InstallUISequence", [])
    action_by_name = _row_by(custom_actions, "Action")
    action_sequences = _sequence_map(execute_rows)
    ui_actions = {str(row["Action"]) for row in ui_rows}

    row = action_by_name.get(action_name)
    if row is None:
        candidates = []
        for item in custom_actions:
            info = decode_action_type(int(item["Type"] or 0))
            if info.in_script and info.basic != 51:
                candidates.append(item)
        if len(candidates) == 1:
            row = candidates[0]
            action_name = str(row["Action"])
        else:
            error("action.missing", f"custom action {action_name} is not in the CustomAction table")
            return {"errors": errors, "warnings": warnings, "action": None}

    info = decode_action_type(int(row["Type"] or 0))
    source = str(row.get("Source") or "")
    target = str(row.get("Target") or "")

    # ---- execution flags -------------------------------------------------
    if not info.in_script:
        error(
            "flags.immediate",
            f"custom action {action_name} is immediate (Type {int(row['Type'])} has no 0x400 flag); "
            "it runs while the installation script is generated, before RemoveFiles executes",
        )
    elif not info.deferred:
        error(
            "flags.not_deferred",
            f"custom action {action_name} is a {info.execution} action (Type {int(row['Type'])}), not a deferred action",
        )
    if info.raw & FLAG_IN_SCRIPT and info.raw & FLAG_NO_IMPERSONATE:
        error(
            "flags.noimpersonate",
            f"custom action {action_name} sets msidbCustomActionTypeNoImpersonate (0x800); "
            "it would run in system context instead of the installing user's profile",
        )
    if info.asynchronous:
        error("flags.async", f"custom action {action_name} sets the asynchronous flag (0x80)")
    if info.kind == "unknown":
        error("type.unknown", f"custom action {action_name} has unknown basic type {info.basic}")

    # ---- source ----------------------------------------------------------
    source_payload: Optional[bytes] = None
    binary_rows = _row_by(tables.get("Binary", []), "Name")
    file_rows = _row_by(tables.get("File", []), "File")
    if info.source_kind == "binary":
        binary_row = binary_rows.get(source)
        if binary_row is None:
            error("source.binary_row", f"custom action {action_name} source {source!r} has no Binary table row")
        elif not int(binary_row.get("Data") or 0):
            error(
                "source.stream_cell",
                f"Binary row {source!r} does not set the stream cell (Data column); Windows Installer would find no stream",
            )
        source_payload = _stream_lookup(view, "Binary." + source)
        if source_payload is None:
            error("source.stream_missing", f"Binary.{source} stream is missing from the package")
        elif len(source_payload) == 0:
            error("source.stream_empty", f"Binary.{source} stream is empty")
        elif info.kind in ("exe", "dll") and not _is_pe(source_payload):
            error("source.not_pe", f"Binary.{source} is not a Windows executable or DLL (no MZ header)")
    elif info.source_kind == "file":
        file_row = file_rows.get(source)
        if file_row is None:
            error("source.file_row", f"custom action {action_name} source {source!r} has no File table row")
        else:
            file_name = str(file_row.get("FileName") or "").split("|")[-1]
            component_key = str(file_row.get("Component_") or "")
            components = _row_by(tables.get("Component", []), "Component")
            component = components.get(component_key, {})
            attributes = int(component.get("Attributes") or 0)
            permanent = bool(attributes & 0x10)  # msidbComponentAttributesPermanent
            sequence_number = action_sequences.get(action_name)
            remove_files = action_sequences.get("RemoveFiles")
            if (
                sequence_number is not None
                and remove_files is not None
                and sequence_number > remove_files
                and not permanent
            ):
                error(
                    "source.type18_removed_before_action",
                    f"custom action {action_name} uses File table entry {source!r} ({file_name}) but is sequenced after "
                    f"RemoveFiles ({remove_files}) at {sequence_number}; the installed file is removed before the "
                    "deferred action runs (Type 18 sequencing restriction)",
                )
            payload = view.cab.get(source)
            if payload is None:
                error("source.cab_missing", f"File {source!r} ({file_name}) is not in the package cabinet")
            elif info.kind in ("exe", "dll") and not _is_pe(payload):
                error("source.not_pe", f"File {source!r} ({file_name}) is not a Windows executable or DLL (no MZ header)")
            else:
                source_payload = payload
    elif info.kind in ("exe", "dll", "jscript", "vbscript"):
        warn("source.other", f"custom action {action_name} uses source kind {info.source_kind!r} ({source!r})")

    if info.kind in ("exe", "dll") and source_payload is not None and source_payload[:2] != b"MZ":
        error("source.not_executable", f"custom action {action_name} does not launch a Windows executable")

    # ---- sequencing ------------------------------------------------------
    sequence = action_sequences.get(action_name)
    if sequence is None:
        error("sequence.missing", f"custom action {action_name} is not in InstallExecuteSequence")
    else:
        install_initialize = action_sequences.get("InstallInitialize", 1500)
        install_finalize = action_sequences.get("InstallFinalize", 6600)
        remove_files = action_sequences.get("RemoveFiles", 3500)
        install_validate = action_sequences.get("InstallValidate", 1400)
        if not (install_initialize < sequence < install_finalize):
            error(
                "sequence.outside_script",
                f"custom action {action_name} at {sequence} is outside the script section "
                f"({install_initialize} < sequence < {install_finalize})",
            )
        if sequence <= remove_files:
            error(
                "sequence.before_removefiles",
                f"custom action {action_name} at {sequence} is not sequenced after RemoveFiles ({remove_files})",
            )
        if sequence <= install_validate:
            error(
                "sequence.before_installvalidate",
                f"custom action {action_name} at {sequence} is not sequenced after InstallValidate ({install_validate}); "
                'REMOVE="ALL" is not guaranteed before InstallValidate',
            )
    if action_name in ui_actions:
        error("sequence.in_ui", f"deferred custom action {action_name} appears in InstallUISequence")

    # ---- condition -------------------------------------------------------
    condition = ""
    for item in execute_rows:
        if str(item["Action"]) == action_name:
            condition = str(item.get("Condition") or "")
    base_scenarios = [
        ("install", {"REMOVE": "", "UPGRADINGPRODUCTCODE": ""}, False),
        ("repair", {"REMOVE": "", "UPGRADINGPRODUCTCODE": "", "REINSTALL": "ALL"}, False),
        ("upgrade_removal", {"REMOVE": "ALL", "UPGRADINGPRODUCTCODE": "{11111111-2222-3333-4444-555555555555}"}, False),
    ]
    scenario_results: Dict[str, object] = {}
    for name, props, expected in base_scenarios:
        supplied = dict(target_properties or {})
        supplied.update(props)
        value = evaluate_condition(condition or None, supplied)
        scenario_results[name] = value
        if value != expected:
            if name == "upgrade_removal" and value and "UPGRADINGPRODUCTCODE" not in condition:
                error(
                    "condition.upgrade",
                    "the uninstall-data condition does not exclude UPGRADINGPRODUCTCODE; an older product removed "
                    "during an upgrade would delete the user's data",
                )
            else:
                error(
                    "condition." + name,
                    f"the uninstall-data condition is {value} during {name}, expected {expected} ({condition!r})",
                )
    # An uninstall that chose remove must run the action.  If the condition
    # mentions a choice property, any of the usual remove values may enable it.
    uninstall_props = dict(target_properties or {})
    uninstall_props.update({"REMOVE": "ALL", "UPGRADINGPRODUCTCODE": ""})
    uninstall_value = evaluate_condition(condition or None, uninstall_props)
    if not uninstall_value:
        for token in re.findall(r"[A-Za-z_][A-Za-z0-9_]*", condition or ""):
            if not token.isupper():
                continue
            if token in ("REMOVE", "UPGRADINGPRODUCTCODE", "AND", "OR", "NOT", "UILEVEL", "INSTALLED"):
                continue
            if any(part in token for part in ("REMOVE", "KEEP", "PURGE", "DATA", "DELETE")):
                for trial in ("1", "yes", "true", "remove"):
                    trial_props = dict(uninstall_props)
                    trial_props[token] = trial
                    if evaluate_condition(condition or None, trial_props):
                        uninstall_value = True
                        break
            if uninstall_value:
                break
    scenario_results["uninstall"] = uninstall_value
    if not uninstall_value:
        error(
            "condition.uninstall",
            f"the uninstall-data condition is false for an uninstall that removes the data ({condition!r})",
        )
    if condition and "REMOVE" not in condition:
        warn("condition.remove", "the uninstall-data condition does not mention REMOVE; the action may run on every transaction")

    # ---- data flow to the deferred action --------------------------------
    setter_rows: List[Dict[str, object]] = []
    for item in custom_actions:
        setter_info = decode_action_type(int(item["Type"] or 0))
        if setter_info.basic == 51 and str(item.get("Source") or "") == action_name:
            setter_rows.append(item)
    setter_sequences = [
        action_sequences.get(str(item["Action"]), 0)
        for item in setter_rows
        if str(item["Action"]) in action_sequences
    ]
    setter_in_ui = any(str(item["Action"]) in ui_actions for item in setter_rows)
    if setter_rows:
        if not setter_sequences:
            error(
                "data.setter_not_sequenced",
                f"the property assignment for {action_name} (CustomActionData) is not in InstallExecuteSequence",
            )
        elif sequence is not None and max(setter_sequences) >= sequence:
            error(
                "data.setter_after_action",
                f"the property assignment setting CustomActionData for {action_name} is at "
                f"{max(setter_sequences)}, not before the deferred action at {sequence}",
            )
        cost_finalize = action_sequences.get("CostFinalize", 1000)
        setter_target = " ".join(str(item.get("Target") or "") for item in setter_rows)
        if "[" in setter_target and setter_sequences and min(setter_sequences) < cost_finalize:
            warn(
                "data.setter_before_costfinalize",
                f"the property assignment for {action_name} is sequenced before CostFinalize ({cost_finalize}); "
                "directory properties may not be resolved yet",
            )
        if setter_in_ui:
            secure = {
                item.strip()
                for item in str((target_properties or {}).get("SecureCustomProperties", "")).split(";")
                if item.strip()
            }
            for prop in _choice_properties(condition, [setter_target], action_name):
                if prop not in secure:
                    warn(
                        "data.choice_not_secure",
                        f"choice property {prop} is set in the UI sequence but is not listed in SecureCustomProperties",
                    )

    default_properties = {
        "LocalAppDataFolder": "C:\\Users\\Example\\AppData\\Local\\",
        "INSTALLDIR": "C:\\Program Files\\Formularly\\",
        "UILevel": "4",
        "REMOVE": "ALL",
        "UPGRADINGPRODUCTCODE": "",
        "ProductCode": "{00000000-0000-0000-0000-000000000000}",
    }
    if target_properties:
        default_properties.update({k: v for k, v in target_properties.items() if isinstance(v, str)})
    simulation = simulate_execute_sequence(execute_rows, custom_actions, default_properties)
    scheduled = simulation.scheduled_data.get(action_name, {})
    data_texts = [str(value) for value in scheduled.values()]
    if setter_rows:
        data_texts.extend(str(item.get("Target") or "") for item in setter_rows)
    data_texts.append(target)

    mechanism = "none"
    if info.kind == "exe":
        mechanism = "target-command-line"
        resolved_target = str(scheduled.get("target", ""))
        if not resolved_target:
            error("data.target_missing", f"custom action {action_name} has no resolved Target command line")
        if "[CustomActionData]" in target:
            error(
                "data.exe_customactiondata",
                f"custom action {action_name} is an executable action; [CustomActionData] is not available to it. "
                "Use properties directly in the formatted Target command line",
            )
        unresolved = _bracket_tokens(resolved_target)
        if unresolved:
            error(
                "data.unresolved_target",
                f"custom action {action_name} Target contains unresolved properties after scheduling: {unresolved}",
            )
    elif info.kind in ("dll", "jscript", "vbscript"):
        mechanism = "CustomActionData"
        custom_action_data = str(scheduled.get("CustomActionData", ""))
        if not custom_action_data:
            error(
                "data.customactiondata_missing",
                f"custom action {action_name} is a deferred {info.kind} action but CustomActionData is empty at "
                "the time it is scheduled; set a property named " + action_name + " with an earlier type 51 action",
            )
        unresolved = _bracket_tokens(custom_action_data)
        if unresolved:
            error(
                "data.unresolved_customactiondata",
                f"CustomActionData for {action_name} contains unresolved properties: {unresolved}",
            )
        if not setter_rows and not setter_in_ui:
            error("data.no_setter", f"no custom action sets the property {action_name} for CustomActionData")
    else:
        data_texts.append(str(scheduled.get("CustomActionData", "")))

    folder_tokens = [folder.lower() for folder in expected_folders]
    lower_data = " ".join(data_texts).lower()
    missing_folders = [folder for folder in folder_tokens if folder not in lower_data]
    if missing_folders and info.kind in ("exe", "dll", "jscript", "vbscript"):
        warn(
            "data.folders_not_in_data",
            f"the data passed to {action_name} does not mention {missing_folders}; the helper may hard-code the list",
        )
    if "localappdatafolder" not in lower_data and "localappdata" not in lower_data:
        error(
            "data.no_localappdata",
            f"the data passed to {action_name} does not resolve the user's local application data folder",
        )
    resolved_lower = " ".join(str(value) for value in scheduled.values()).lower()
    if "formularly" not in resolved_lower:
        error(
            "data.no_formularly_segment",
            f"the resolved data passed to {action_name} does not name the Formularly data folder below the "
            "local application data folder (LocalAppDataFolder is the Local folder itself)",
        )

    choice_props = _choice_properties(condition, data_texts, action_name)
    choice_effect: Dict[str, Dict[str, bool]] = {}
    for prop in choice_props:
        values: Dict[str, bool] = {}
        for raw in ("1", "0", ""):
            props = dict(default_properties)
            props[prop] = raw
            values[raw or "empty"] = evaluate_condition(condition or None, props)
        choice_effect[prop] = values

    # ---- return processing and rollback ----------------------------------
    if info.kind in ("exe", "dll") and not info.continue_on_error:
        warn(
            "return.fails_install",
            f"custom action {action_name} does not set msidbCustomActionTypeContinue; a nonzero helper exit "
            "fails the uninstall with the installer's generic custom-action error. Make sure the helper itself "
            "shows and logs the plain message before returning, or set the Continue flag",
        )
    rollback_actions = [
        item
        for item in custom_actions
        if decode_action_type(int(item["Type"] or 0)).execution == "rollback"
    ]
    if not rollback_actions:
        warn(
            "rollback.missing",
            f"no rollback custom action is declared for the state-changing action {action_name}; "
            "the Windows Installer best-practice guidance asks for one to undo the change if the transaction rolls back",
        )

    return {
        "action": action_name,
        "row": row,
        "info": info,
        "mechanism": mechanism,
        "sequence": sequence,
        "condition": condition,
        "scenario_results": scenario_results,
        "choice_properties": choice_props,
        "choice_effect": choice_effect,
        "scheduled_data": scheduled,
        "setter_rows": setter_rows,
        "simulation": simulation,
        "errors": errors,
        "warnings": warnings,
    }


def summarise_report(report: Dict[str, object]) -> str:
    lines = [f"action: {report.get('action')}"]
    for finding in report.get("errors", []):  # type: ignore[union-attr]
        lines.append("ERROR " + finding.code + ": " + finding.message)
    for finding in report.get("warnings", []):  # type: ignore[union-attr]
        lines.append("WARN  " + finding.code + ": " + finding.message)
    return "\n".join(lines)
