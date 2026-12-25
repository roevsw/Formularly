"""Rule evaluator for user-supplied TDL output translators."""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Sequence

from .parser import (
    TDLError,
    TDLDocument,
    TDLParseError,
    TDLUnsupportedError,
    canonical_key,
    quoted_segment_value,
)
from .ast_adapter import ast_to_tdl_objects


def _hex4(code: int) -> str:
    return f"0x{int(code):04X}"


def _lookup_rule(doc: TDLDocument, rule_type: str, selectors: Sequence[str]) -> Optional[Any]:
    selectors = list(selectors or [])
    for count in range(len(selectors), -1, -1):
        key = canonical_key([rule_type] + selectors[:count])
        if key in doc.rules:
            return doc.rules[key]
    return None


def _char_rule_matches(entry: Dict[str, Any], code: int, mode: str, style_name: Optional[str]) -> bool:
    if code < entry["start"] or code > entry["end"]:
        return False
    for qualifier in entry["qualifiers"]:
        named = quoted_segment_value(qualifier)
        if named is not None:
            if not style_name or named != style_name:
                return False
            continue
        if qualifier in ("mathmode", "textmode"):
            if qualifier != mode:
                return False
            continue
        return False
    return True


def _lookup_char_rule(doc: TDLDocument, code: int, mode: str, style_name: Optional[str]) -> Optional[Any]:
    best = None
    best_score = -1
    best_width = None
    best_order = -1
    for entry in doc.char_index:
        if not _char_rule_matches(entry, code, mode, style_name):
            continue
        exact = entry["start"] == entry["end"]
        has_mode = mode in entry["qualifiers"]
        has_name = any(quoted_segment_value(q) is not None for q in entry["qualifiers"])
        if exact and has_mode:
            score = 100
        elif exact and has_name:
            score = 90
        elif exact and not entry["qualifiers"]:
            score = 80
        elif not exact and has_mode:
            score = 70
        elif not exact and has_name:
            score = 60
        elif not exact and not entry["qualifiers"]:
            score = 50
        else:
            score = 40
        width = entry["end"] - entry["start"]
        if (score > best_score
                or (score == best_score and (best_width is None or width < best_width
                                             or (width == best_width and entry["order"] > best_order)))):
            best = entry["rule"]
            best_score = score
            best_width = width
            best_order = entry["order"]
    if best is not None:
        return best
    fallback_names = ["deftextchar", "defchar"] if mode == "textmode" else ["defmathchar", "defchar"]
    for name in fallback_names:
        key = canonical_key([name])
        if key in doc.rules:
            return doc.rules[key]
    return None


def _char_count_of(nodes: Sequence[Dict[str, Any]]) -> int:
    count = 0
    for node in nodes or []:
        if not node:
            continue
        if node.get("category") == "char":
            count += len(node.get("charText") or "")
        else:
            count += 1
    return count


def _single_char_node(nodes: Sequence[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    if not nodes or len(nodes) != 1:
        return None
    node = nodes[0]
    if not node:
        return None
    if node.get("category") == "char":
        return node if len(node.get("charText") or "") == 1 else None
    if node.get("category") == "run":
        inner = node.get("contentNodes") or []
        if len(inner) == 1:
            return _single_char_node(inner)
    return None


def _slot_selectors(children: Sequence[Dict[str, Any]], context: Optional[str], options: Optional[Dict[str, Any]] = None) -> List[str]:
    selectors: List[str] = []
    if context:
        selectors.append(context)
    count = _char_count_of(children)
    if count == 0:
        selectors.append("0")
    elif count == 1:
        selectors.append("1")
        single = _single_char_node(children)
        if single and (single.get("embellished") or (options or {}).get("embellished")):
            selectors.append("e")
    return selectors


def _describe_object(obj: Optional[Dict[str, Any]]) -> Dict[str, str]:
    if not obj:
        return {"cmd": "", "desc": "", "full": ""}
    if obj.get("category") == "char":
        code = int(obj.get("code", 0x3F))
        ch = obj.get("charText") or chr(code)
        full = f"U+{code:04X} '{ch}'"
        return {"cmd": f"char/{_hex4(code)}", "desc": f"character {full}", "full": full}
    if obj.get("category") == "func":
        name = obj.get("name") or ""
        return {"cmd": f'func/"{name}"', "desc": f"function {name}", "full": f"function {name}"}
    rule_type = str(obj.get("type") or "object")
    desc = obj.get("description") or (f"{rule_type} ({obj.get('selectorText')})" if obj.get("selectorText") else rule_type)
    return {"cmd": rule_type, "desc": desc, "full": desc}


def _new_context(doc: TDLDocument, options: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "doc": doc,
        "options": options,
        "settings": doc.settings,
        "warnings": [],
        "warned": set(),
        "indentLevel": 0,
        "depth": 0,
        "varStack": [],
        "maxDepth": int(options.get("maxDepth", 256)),
    }


def _add_warning(ctx: Dict[str, Any], code: str, message: str, extra: Optional[Dict[str, Any]] = None) -> None:
    extra = dict(extra or {})
    key = f"{code}:{extra.get('variable') or extra.get('rule') or message}"
    if key in ctx["warned"]:
        return
    ctx["warned"].add(key)
    ctx["warnings"].append({"code": code, "message": message, **extra})


def _translate_sequence(nodes: Sequence[Dict[str, Any]], ctx: Dict[str, Any]) -> str:
    return "".join(_translate_object(node, ctx) for node in (nodes or []) if node)


def _render_content(obj: Dict[str, Any], ctx: Dict[str, Any]) -> str:
    if obj.get("contentContext"):
        return _render_slot(obj, 0, ctx, obj.get("contentNodes") or [], obj.get("contentContext"))
    if isinstance(obj.get("contentNodes"), list):
        return _translate_sequence(obj["contentNodes"], ctx)
    if obj.get("contentString") is not None:
        return str(obj["contentString"])
    if obj.get("category") == "func":
        return str(obj.get("name") or "")
    if obj.get("category") == "char":
        return str(obj.get("charText") or "")
    return ""


def _render_slot(obj: Dict[str, Any], index: int, ctx: Dict[str, Any],
                 explicit_children: Optional[List[Dict[str, Any]]] = None,
                 explicit_context: Optional[str] = None) -> str:
    if explicit_children is not None:
        children = explicit_children
    elif isinstance(obj.get("slots"), list) and index >= 1 and index - 1 < len(obj["slots"]):
        children = obj["slots"][index - 1]
    elif index == 0:
        children = obj.get("contentNodes") or []
    else:
        children = []
    context = explicit_context
    if not context and obj.get("slotContexts") and index - 1 < len(obj["slotContexts"]):
        context = obj["slotContexts"][index - 1]
    if not context and obj.get("type") == "pile":
        context = "p"
    if not context and obj.get("type") == "eqn":
        context = "t"
    selectors = _slot_selectors(children, context)
    slot_rule = _lookup_rule(ctx["doc"], "slot", selectors)
    if slot_rule is None:
        return _translate_sequence(children, ctx)
    if slot_rule.error is not None:
        message = _expand_template(slot_rule.error, obj, ctx, allow_extension=False)
        description = _describe_object(obj)["full"]
        raise TDLError(message, code="tdl_unsupported", rule=slot_rule.key, file=slot_rule.file, line=slot_rule.line, object=description)
    if slot_rule.value is None:
        return _translate_sequence(children, ctx)
    slot_obj = {"type": "slot", "category": "container", "selectors": selectors, "contentNodes": children}
    return _expand_template(slot_rule.value, slot_obj, ctx, allow_extension=False)


def _resolve_variable(name: str, obj: Dict[str, Any], ctx: Dict[str, Any]) -> str:
    if name == "Char":
        return obj.get("charText") or "" if obj.get("category") == "char" else ""
    if name == "CharHex":
        return format(int(obj.get("code")), "X") if obj.get("category") == "char" and obj.get("code") is not None else ""
    if name == "EqnData":
        value = ctx["options"].get("eqnData", ctx["options"].get("eqn_data"))
        return "" if value is None else str(value)
    description = _describe_object(obj)
    if name == "Cmd":
        return description["cmd"]
    if name == "Desc":
        return description["desc"]
    if name == "FullDesc":
        return description["full"]
    if name == "TranslatorName":
        variable = ctx["doc"].variables.get("TranslatorName")
        if variable:
            return _expand_template(variable["value"], obj, ctx, allow_extension=False)
        header = ctx["doc"].header or {}
        return header.get("title") or ctx["options"].get("filename") or ""
    if name == "TranslatorFileName":
        variable = ctx["doc"].variables.get("TranslatorFileName")
        if variable:
            return _expand_template(variable["value"], obj, ctx, allow_extension=False)
        source = ctx["options"].get("filename") or (ctx["doc"].sources[0] if ctx["doc"].sources else "")
        return str(source).replace("\\", "/").split("/")[-1]
    variable = ctx["doc"].variables.get(name)
    if variable is None:
        if ctx["options"].get("warnUnknownVariables"):
            _add_warning(ctx, "unknown_variable", f'Unknown TDL variable "{name}"', {"variable": name})
        return ""
    if name in ctx["varStack"]:
        _add_warning(ctx, "variable_cycle", f'Recursive TDL variable "{name}"', {"variable": name})
        return ""
    ctx["varStack"].append(name)
    try:
        return _expand_template(variable["value"], obj, ctx, allow_extension=False)
    finally:
        ctx["varStack"].pop()


def _count_bare_placeholders(template: str, escchar: str, sepchar: str) -> List[int]:
    positions: List[int] = []
    i = 0
    length = len(template)
    while i < length:
        c = template[i]
        if escchar and c == escchar:
            i += 2
            continue
        if c == sepchar:
            if i + 1 < length and template[i + 1].isdigit():
                i += 1
                while i + 1 < length and template[i + 1].isdigit():
                    i += 1
                i += 1
                continue
            positions.append(i)
        i += 1
    return positions


def _expand_template(template: Optional[str], obj: Dict[str, Any], ctx: Dict[str, Any], *,
                     allow_extension: bool = True) -> str:
    text = str(template if template is not None else "")
    settings = ctx["settings"]
    escchar = settings.get("escchar") or ""
    sepchar = settings.get("sepchar") or "#"
    vardelims = settings.get("vardelims") or "<>"
    open_var = vardelims[0] if len(vardelims) >= 2 else "<"
    close_var = vardelims[-1] if len(vardelims) >= 2 else ">"
    sequential = bool(obj.get("sequential")) and isinstance(obj.get("slots"), list)
    use_extension = allow_extension and sequential
    bare_positions: List[int] = []
    extra_slots: List[Any] = []
    extension_separator = ""
    if use_extension:
        bare_positions = _count_bare_placeholders(text, escchar, sepchar)
        if bare_positions and len(obj["slots"]) > len(bare_positions):
            extra_slots = list(obj["slots"][len(bare_positions):])
            if len(bare_positions) >= 2:
                extension_separator = text[bare_positions[-2] + 1:bare_positions[-1]]
    state = {"seqSlot": 1, "bareSeen": 0}
    out: List[str] = []
    i = 0
    while i < len(text):
        c = text[i]
        if escchar and c == escchar:
            nxt = text[i + 1] if i + 1 < len(text) else None
            if nxt is None:
                out.append(escchar)
                i += 1
                continue
            if nxt == "n":
                out.append("\n" + (settings.get("indent") or "") * ctx["indentLevel"])
            elif nxt == "+":
                ctx["indentLevel"] = min(ctx["indentLevel"] + 1, 64)
            elif nxt == "-":
                ctx["indentLevel"] = max(0, ctx["indentLevel"] - 1)
            elif nxt == "t":
                out.append("\t")
            elif nxt == sepchar:
                out.append(sepchar)
            elif nxt == escchar or nxt == "$":
                out.append(escchar)
            else:
                out.append(nxt)
            i += 2
            continue
        if c == sepchar:
            j = i + 1
            while j < len(text) and text[j].isdigit():
                j += 1
            if j > i + 1:
                index = int(text[i + 1:j], 10)
                out.append(_render_slot(obj, index, ctx))
                i = j
                continue
            if sequential:
                state["bareSeen"] += 1
                out.append(_render_slot(obj, state["seqSlot"], ctx))
                state["seqSlot"] += 1
                if extra_slots and state["bareSeen"] == len(bare_positions):
                    for _extra in extra_slots:
                        if extension_separator:
                            out.append(_expand_template(extension_separator, obj, ctx, allow_extension=False))
                        out.append(_render_slot(obj, state["seqSlot"], ctx))
                        state["seqSlot"] += 1
                    extra_slots = []
            else:
                out.append(_render_content(obj, ctx))
            i += 1
            continue
        if c == open_var:
            close_at = text.find(close_var, i + 1)
            if close_at > i + 1:
                candidate = text[i + 1:close_at]
                if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.-]*", candidate):
                    out.append(_resolve_variable(candidate, obj, ctx))
                    i = close_at + 1
                    continue
        out.append(c)
        i += 1
    return "".join(out)


def _translate_char(obj: Dict[str, Any], ctx: Dict[str, Any]) -> str:
    code = int(obj.get("code") if obj.get("code") is not None else 0x3F)
    mode = obj.get("mode") or "mathmode"
    rule = _lookup_char_rule(ctx["doc"], code, mode, obj.get("styleName"))
    if rule is None:
        return obj.get("charText") or chr(code)
    if rule.error is not None:
        message = _expand_template(rule.error, obj, ctx, allow_extension=False)
        description = _describe_object(obj)["full"]
        raise TDLError(message, code="tdl_unsupported", rule=rule.key, file=rule.file, line=rule.line, object=description)
    if rule.value is None:
        return obj.get("charText") or chr(code)
    return _expand_template(rule.value, obj, ctx, allow_extension=False)


def _fallback_def_rule(obj: Dict[str, Any], ctx: Dict[str, Any]) -> Optional[Any]:
    candidates: List[str] = []
    category = obj.get("category")
    if category == "func":
        candidates.append("deffunc")
    elif category == "emb":
        candidates.append("defemb")
    elif category == "template":
        candidates.append("deftmpl")
    if category == "char":
        candidates.append("defchar")
    for name in candidates:
        key = canonical_key([name])
        if key in ctx["doc"].rules:
            return ctx["doc"].rules[key]
    return None


def _quote_selector(value: str) -> str:
    return '"' + str(value or "").replace("\\", "\\\\").replace('"', '\\"') + '"'


def _translate_object(obj: Optional[Dict[str, Any]], ctx: Dict[str, Any]) -> str:
    if not obj:
        return ""
    if ctx["depth"] > ctx["maxDepth"]:
        raise TDLError("TDL translation depth limit exceeded", code="depth_limit",
                       object=_describe_object(obj)["full"])
    ctx["depth"] += 1
    try:
        if obj.get("category") == "char":
            return _translate_char(obj, ctx)
        selectors = ([_quote_selector(obj.get("name") or "")]
                     if obj.get("category") == "func" else list(obj.get("selectors") or []))
        rule = _lookup_rule(ctx["doc"], str(obj.get("type") or ""), selectors) or _fallback_def_rule(obj, ctx)
        if rule is not None:
            if rule.error is not None:
                message = _expand_template(rule.error, obj, ctx, allow_extension=False)
                description = _describe_object(obj)["full"]
                raise TDLError(message, code="tdl_unsupported", rule=rule.key, file=rule.file,
                               line=rule.line, object=description)
            if rule.value is not None:
                return _expand_template(rule.value, obj, ctx)
            if rule.word is not None:
                return rule.word
        if obj.get("category") == "func":
            return obj.get("name") or ""
        if obj.get("category") == "container":
            return _render_content(obj, ctx)
        if obj.get("category") in ("template", "emb"):
            if ctx["options"].get("lenient"):
                if obj.get("sequential") and isinstance(obj.get("slots"), list):
                    return "".join(_render_slot(obj, index + 1, ctx) for index in range(len(obj["slots"])))
                return _render_content(obj, ctx)
            selectors_text = ("/" + "/".join(obj.get("selectors") or [])) if obj.get("selectors") else ""
            raise TDLError(
                f"No translation rule for {_describe_object(obj)['full']} ({obj.get('type')}{selectors_text})",
                code="no_rule", rule=str(obj.get("type") or ""), object=_describe_object(obj)["full"])
        return _render_content(obj, ctx)
    finally:
        ctx["depth"] -= 1


class TDLTranslator:
    """Applies a parsed TDL document to Formularly equations."""

    def __init__(self, document: TDLDocument, options: Optional[Dict[str, Any]] = None):
        if not isinstance(document, TDLDocument):
            raise TypeError("TDLTranslator requires a parsed TDL document")
        self.document = document
        self.defaults = dict(options or {})

    @property
    def meta(self) -> Dict[str, Any]:
        header = self.document.header or {}
        variable_name = self.document.variables.get("TranslatorName", {}).get("value")
        return {
            "title": header.get("title") or variable_name or "",
            "description": header.get("description") or "",
            "language": header.get("language") or "",
            "version": header.get("version") or "",
            "sources": list(self.document.sources),
            "settings": dict(self.document.settings),
        }

    def translate_detailed(self, doc_or_node: Any, options: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        merged = dict(self.defaults)
        merged.update(options or {})
        root = ast_to_tdl_objects(doc_or_node, merged)
        ctx = _new_context(self.document, merged)
        text = _translate_object(root, ctx)
        return {"text": text, "warnings": ctx["warnings"], "translator": self.meta}

    def translate(self, doc_or_node: Any, options: Optional[Dict[str, Any]] = None) -> str:
        return self.translate_detailed(doc_or_node, options)["text"]


def create_tdl_translator(source_or_document: Any, options: Optional[Dict[str, Any]] = None) -> TDLTranslator:
    if isinstance(source_or_document, TDLDocument):
        document = source_or_document
    else:
        from .parser import parse_tdl

        document = parse_tdl(source_or_document, options)
    return TDLTranslator(document, options)


def translate_with_tdl(doc_or_node: Any, source_or_document: Any, options: Optional[Dict[str, Any]] = None) -> str:
    translator = source_or_document if isinstance(source_or_document, TDLTranslator) else create_tdl_translator(source_or_document, options)
    return translator.translate(doc_or_node, options)
