"""Bridge between the codec AST and SymPy expressions.

SymPy is an optional dependency: importing this module succeeds without it,
and :func:`sympy_available` reports whether the bridge can run.  The converter
never calls ``eval``/``sympify`` on untrusted strings; it walks the AST and
constructs SymPy objects explicitly.

Notation conventions
--------------------
* ``\\sin x`` parses as ``mul(op("sin"), x)``; the bridge interprets known
  operator nodes (``\\sin``, ``\\log``, ...) applied to the following factor as
  function application.  ``f(x)`` for a plain symbol is multiplication unless
  ``function_symbols={"f"}`` is passed.
* ``\\int_a^b f(x)\\,dx`` is recognised as ``Integral`` by the trailing
  differential ``d x``; sums with ``k=1`` limits become ``Sum``; ``\\lim_{x\\to
  0}`` becomes ``Limit``.
* Presentation wrappers (``style``, ``accent``, ``delim``) are transparent.
"""

from __future__ import annotations

import re
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple

from . import ast_nodes as A

try:  # pragma: no cover - availability depends on environment
    import sympy  # type: ignore
    _SYMPY_AVAILABLE = True
except Exception:  # pragma: no cover
    sympy = None  # type: ignore
    _SYMPY_AVAILABLE = False


class SympyBridgeError(ValueError):
    pass


class SympyUnavailableError(RuntimeError):
    pass


def sympy_available() -> bool:
    return _SYMPY_AVAILABLE


def _require_sympy() -> Any:
    if not _SYMPY_AVAILABLE:
        raise SympyUnavailableError("SymPy is not installed in this Python environment")
    return sympy


# ---------------------------------------------------------------------------
# AST -> SymPy
# ---------------------------------------------------------------------------

FUNC_MAP = {
    "sin": "sin", "cos": "cos", "tan": "tan", "cot": "cot", "sec": "sec",
    "csc": "csc", "sinh": "sinh", "cosh": "cosh", "tanh": "tanh",
    "coth": "coth", "sech": "sech", "csch": "csch", "arcsin": "asin",
    "arccos": "acos", "arctan": "atan", "arccot": "acot", "arcsec": "asec",
    "arccsc": "acsc", "arsinh": "asinh", "arcosh": "acosh", "artanh": "atanh",
    "exp": "exp", "ln": "log", "log": "log", "sgn": "sign", "Abs": "Abs",
    "factorial": "factorial",
}


class _ToSympy:
    def __init__(self, *, function_symbols: Optional[Iterable[str]] = None,
                 evaluate: bool = True):
        self.function_symbols: Set[str] = set(function_symbols or [])
        self.evaluate = evaluate

    # -- helpers -----------------------------------------------------------
    def _sym(self, name: str, kind: Optional[str] = None, font: Optional[str] = None) -> Any:
        sp = _require_sympy()
        if name == "pi":
            return sp.pi
        if name in ("infty", "infinity"):
            return sp.oo
        if name == "emptyset":
            return sp.EmptySet
        if name == "True":
            return sp.true
        if name == "False":
            return sp.false
        if name == "i" and kind == "const":
            return sp.I
        if name == "e" and kind == "const":
            return sp.E
        return sp.Symbol(name)

    def _flatten_mul(self, node: Dict[str, Any]) -> List[Dict[str, Any]]:
        t = node.get("type")
        if t == "mul":
            out: List[Dict[str, Any]] = []
            for a in node.get("args", []):
                out.extend(self._flatten_mul(a))
            return out
        if t in ("space", "text"):
            return []
        return [node]

    def _is_operator_factor(self, node: Dict[str, Any]) -> Optional[Tuple[str, Optional[Dict[str, Any]]]]:
        """Return (function name, exponent-or-None) if node is a function head."""
        t = node.get("type")
        if t == "op":
            return node.get("name"), None
        if t == "sym":
            name = node.get("name", "")
            if name in self.function_symbols:
                return name, None
            if name in FUNC_MAP or name in ("sin", "cos", "tan", "log", "ln", "exp"):
                # \mathrm{sin} style or bare known name
                if node.get("font") in ("rm", "it") or name in FUNC_MAP:
                    return name, None
            return None
        if t == "power":
            base = node.get("base", {})
            head = self._is_operator_factor(base)
            if head is not None:
                return head[0], node.get("exp")
            return None
        if t == "subscript":
            base = node.get("base", {})
            if base.get("type") == "op" and base.get("name") in ("log",):
                return "log_base", node.get("sub")
            return None
        return None

    def _call_function(self, name: str, args: List[Any], extra: Optional[Any] = None) -> Any:
        sp = _require_sympy()
        if name == "log_base":
            if len(args) == 1:
                return sp.log(args[0], extra)
            return sp.log(args[0], extra)
        if name in ("log",):
            if len(args) == 1:
                return sp.log(args[0])
            return sp.log(args[0], args[1])
        if name in ("ln",):
            return sp.log(args[0]) if args else sp.Symbol("ln")
        if name == "det" and args:
            return sp.det(args[0])
        if name in ("tr", "trace") and args:
            return sp.trace(args[0])
        if name == "rank" and args:
            return sp.Matrix(args[0]).rank() if not isinstance(args[0], sp.MatrixBase) else args[0].rank()
        if name == "diag" and args:
            return sp.diag(*args)
        if name in ("gcd", "lcm"):
            return (sp.gcd if name == "gcd" else sp.lcm)(*args)
        fn = FUNC_MAP.get(name)
        if fn is not None and hasattr(sp, fn):
            return getattr(sp, fn)(*args)
        if name in self.function_symbols:
            return sp.Function(name)(*args)
        # unknown operator: create a symbolic function application
        return sp.Function(name)(*args)

    def _convert_delim_args(self, node: Dict[str, Any]) -> List[Any]:
        body = node.get("body", A.empty())
        if body.get("type") == "list":
            return [self.convert(a) for a in body.get("args", [])]
        return [self.convert(body)]

    def convert(self, node: Dict[str, Any]) -> Any:
        sp = _require_sympy()
        if not isinstance(node, dict):
            raise SympyBridgeError("AST node must be a dict")
        t = node.get("type")
        if t == "num":
            v = str(node.get("value", "0"))
            try:
                if "." in v:
                    from fractions import Fraction
                    fr = Fraction(v)
                    return sp.Rational(fr.numerator, fr.denominator)
                return sp.Integer(int(v))
            except Exception as exc:
                raise SympyBridgeError(f"invalid number {v!r}") from exc
        if t == "sym":
            return self._sym(node["name"], node.get("kind"), node.get("font"))
        if t == "op":
            name = node.get("name", "")
            if name in self.function_symbols:
                return sp.Function(name)
            return sp.Symbol(name)
        if t == "text":
            txt = node.get("text", "").strip()
            return sp.Symbol(txt.replace(" ", "_")) if txt else sp.Integer(1)
        if t == "empty":
            return sp.Integer(1)
        if t == "space":
            return sp.Integer(1)
        if t == "add":
            return sp.Add(*[self.convert(a) for a in node.get("args", [])])
        if t == "minus":
            args = node.get("args", [])
            if not args:
                return sp.Integer(0)
            out = self.convert(args[0])
            for a in args[1:]:
                out = out - self.convert(a)
            return out
        if t == "neg":
            return -self.convert(node["arg"])
        if t == "binop":
            op = node.get("op", "pm")
            l = self.convert(node["left"])
            r = self.convert(node["right"])
            if op in ("div", "\\div"):
                return l / r
            if op in ("cdot", "times"):
                return l * r
            if op == "cup":
                return sp.Union(l, r)
            if op == "cap":
                return sp.Intersection(l, r)
            if op == "wedge":
                return sp.And(l, r)
            if op == "vee":
                return sp.Or(l, r)
            raise SympyBridgeError(f"unsupported binary operator {op!r}")
        if t == "mul":
            return self._convert_mul(node)
        if t == "frac":
            kind = node.get("kind", "frac")
            if kind not in ("binom", "dbinom", "tbinom"):
                partial = self._partial_derivative(node)
                if partial is not None:
                    return partial
            n = self.convert(node["num"])
            d = self.convert(node["den"])
            if kind in ("binom", "dbinom", "tbinom"):
                return sp.binomial(n, d)
            return n / d
        if t == "power":
            return self.convert(node["base"]) ** self.convert(node["exp"])
        if t == "sqrt":
            arg = self.convert(node["arg"])
            if "index" in node and node["index"] is not None:
                return arg ** (sp.Integer(1) / self.convert(node["index"]))
            return sp.sqrt(arg)
        if t == "factorial":
            return sp.factorial(self.convert(node["base"]))
        if t == "prime":
            return self._convert_prime(node)
        if t == "subscript":
            return self._indexed_symbol(node["base"], node["sub"])
        if t == "subsup":
            base = self._indexed_symbol(node["base"], node["sub"])
            return base ** self.convert(node["sup"])
        if t == "prescript":
            return self._prescript_symbol(node)
        if t == "delim":
            open_s = node.get("open", "(")
            close_s = node.get("close", ")")
            if open_s in ("|", "\\|") and close_s == open_s:
                return sp.Abs(self.convert(node["body"]))
            body = node.get("body", A.empty())
            if body.get("type") == "list":
                items = body.get("args", [])
                if len(items) == 2 and open_s in ("(", "[") and close_s in (")", "]"):
                    return sp.Interval(self.convert(items[0]), self.convert(items[1]),
                                       left_open=(open_s == "("), right_open=(close_s == ")"))
                return sp.Tuple(*[self.convert(a) for a in items])
            return self.convert(body)
        if t == "matrix":
            return self._convert_matrix(node)
        if t == "bigop":
            return self._convert_bigop(node)
        if t == "accent":
            return self.convert(node["base"])
        if t == "over":
            return self.convert(node["base"])
        if t == "style":
            return self.convert(node["body"])
        if t == "rel":
            return self._convert_rel(node)
        if t == "list":
            return sp.Tuple(*[self.convert(a) for a in node.get("args", [])])
        if t == "chem":
            raise SympyBridgeError("chemistry nodes are not algebraic expressions")
        if t in ("unknown", "error"):
            raise SympyBridgeError(f"cannot convert {t} node to SymPy: {node.get('raw', node.get('command', ''))!r}")
        raise SympyBridgeError(f"unsupported AST node type {t!r}")

    def _partial_derivative(self, node: Dict[str, Any]) -> Any:
        sp = _require_sympy()

        def split_partial(n: Dict[str, Any]) -> Optional[Tuple[int, Dict[str, Any]]]:
            if n.get("type") == "mul":
                factors = self._flatten_mul(n)
                count = sum(1 for f in factors if f.get("type") == "sym" and f.get("name") == "partial")
                if count:
                    rest = [f for f in factors if not (f.get("type") == "sym" and f.get("name") == "partial")]
                    return count, _rebuild_mul(rest)
            return None
        num_p = split_partial(node["num"])
        den_p = split_partial(node["den"])
        if num_p is not None and den_p is not None and num_p[0] == den_p[0]:
            order = num_p[0]
            fn_expr = self.convert(num_p[1])
            var_expr = self.convert(den_p[1])
            if isinstance(fn_expr, sp.Symbol) and isinstance(var_expr, sp.Symbol):
                fn_expr = sp.Function(str(fn_expr))(var_expr)
            out = fn_expr
            for _ in range(order):
                out = sp.Derivative(out, var_expr)
            return out
        return None

    def _convert_mul(self, node: Dict[str, Any]) -> Any:
        sp = _require_sympy()
        factors = self._flatten_mul(node)
        results: List[Any] = []
        i = 0
        n = len(factors)
        while i < n:
            f = factors[i]
            head = self._is_operator_factor(f)
            if head is not None:
                name, exp = head
                # gather argument factors
                j = i + 1
                if name == "log_base":
                    # \log_b (x) : subscript carries the base; argument is next factor
                    extra = self.convert(f["sub"])
                    if j < n and factors[j].get("type") == "delim":
                        args = self._convert_delim_args(factors[j])
                        j += 1
                    elif j < n:
                        args = [self.convert(factors[j])]
                        j += 1
                    else:
                        args = [sp.Symbol("x")]
                    val = self._call_function("log_base", args, extra)
                    results.append(val)
                    i = j
                    continue
                args: List[Any] = []
                if j < n and factors[j].get("type") == "delim":
                    args = self._convert_delim_args(factors[j])
                    j += 1
                else:
                    # gather product of following non-operator factors
                    arg_factors: List[Dict[str, Any]] = []
                    while j < n and self._is_operator_factor(factors[j]) is None:
                        arg_factors.append(factors[j])
                        j += 1
                    if arg_factors:
                        if len(arg_factors) == 1:
                            args = [self.convert(arg_factors[0])]
                        else:
                            args = [sp.Mul(*[self.convert(x) for x in arg_factors])]
                    else:
                        args = [sp.Symbol(name)]
                val = self._call_function(name, args)
                if exp is not None:
                    val = val ** self.convert(exp)
                results.append(val)
                i = j
                continue
            # derivative shorthand f'(x) / f''(x)
            if f.get("type") == "prime":
                base = f.get("base", {})
                marks = int(f.get("marks", 1))
                if base.get("type") == "sym" and i + 1 < n and factors[i + 1].get("type") == "delim":
                    fn = sp.Function(base["name"])
                    args = self._convert_delim_args(factors[i + 1])
                    expr = fn(*args)
                    for _ in range(marks):
                        expr = sp.diff(expr, args[0]) if args else expr
                    results.append(expr)
                    i += 2
                    continue
            results.append(self.convert(f))
            i += 1
        if not results:
            return sp.Integer(1)
        if len(results) == 1:
            return results[0]
        return sp.Mul(*results)

    def _convert_prime(self, node: Dict[str, Any]) -> Any:
        sp = _require_sympy()
        base = node.get("base", {})
        marks = int(node.get("marks", 1))
        if base.get("type") == "sym":
            return sp.Symbol(base["name"] + "'" * marks)
        expr = self.convert(base)
        return sp.Symbol(f"({expr})" + "'" * marks)

    def _indexed_symbol(self, base: Dict[str, Any], sub: Dict[str, Any]) -> Any:
        sp = _require_sympy()
        if base.get("type") == "sym":
            name = base["name"]
            try:
                from .generator import to_latex
                sub_s = to_latex(sub)
                sub_s = sub_s.replace(" ", "").replace("\\", "").replace("{", "").replace("}", "")
            except Exception:
                sub_s = str(self.convert(sub))
            return sp.Symbol(f"{name}_{sub_s}")
        return sp.Symbol(f"({A.semantic_key(base)})_{A.semantic_key(sub)}")

    def _prescript_symbol(self, node: Dict[str, Any]) -> Any:
        sp = _require_sympy()
        base = node.get("base", {})
        name = base.get("name", "X") if base.get("type") == "sym" else A.semantic_key(base)
        pre_sub = ""
        pre_sup = ""
        if "pre_sub" in node:
            try:
                pre_sub = str(self.convert(node["pre_sub"]))
            except Exception:
                pre_sub = "?"
        if "pre_sup" in node:
            try:
                pre_sup = str(self.convert(node["pre_sup"]))
            except Exception:
                pre_sup = "?"
        return sp.Symbol(f"^{pre_sup}_{pre_sub}{name}")

    def _convert_matrix(self, node: Dict[str, Any]) -> Any:
        sp = _require_sympy()
        env = node.get("env", "matrix")
        rows = node.get("rows", [])
        if env in ("cases", "dcases") and rows and all(len(r) >= 2 for r in rows):
            pieces = []
            for r in rows:
                expr = self.convert(r[0])
                cond = self.convert(r[1])
                pieces.append((expr, cond))
            return sp.Piecewise(*pieces)
        if rows and all(len(r) == 1 for r in rows):
            return sp.Matrix([self.convert(r[0]) for r in rows])
        return sp.Matrix([[self.convert(c) for c in r] for r in rows])

    # -- big operators -----------------------------------------------------
    @staticmethod
    def _split_limit_rel(rel_node: Dict[str, Any]) -> Optional[Tuple[str, Dict[str, Any]]]:
        if not isinstance(rel_node, dict) or rel_node.get("type") != "rel":
            return None
        ops = rel_node.get("ops", [])
        args = rel_node.get("args", [])
        if len(args) == 2 and args[0].get("type") == "sym" and ops and ops[0] in ("=", "to"):
            return args[0]["name"], args[1]
        return None

    @staticmethod
    def _split_differential(body: Optional[Dict[str, Any]]) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
        """Split ``f(x) d x`` into (integrand, variable name)."""
        if body is None:
            return None, None

        def factors_of(n: Dict[str, Any]) -> List[Dict[str, Any]]:
            if n.get("type") == "mul":
                out: List[Dict[str, Any]] = []
                for a in n.get("args", []):
                    out.extend(factors_of(a))
                return out
            return [n]

        fs = [f for f in factors_of(body) if f.get("type") not in ("space",)]
        if len(fs) >= 2:
            last = fs[-1]
            prev = fs[-2]
            if last.get("type") == "sym" and prev.get("type") == "sym" and prev.get("name") == "d":
                var = last["name"]
                rest = fs[:-2]
                integrand = _rebuild_mul(rest)
                return integrand, var
        return body, None

    def _convert_bigop(self, node: Dict[str, Any]) -> Any:
        sp = _require_sympy()
        name = node.get("name", "sum")
        lower = node.get("lower")
        upper = node.get("upper")
        body = node.get("body")
        if name in ("sum", "prod"):
            lim = self._split_limit_rel(lower) if lower is not None else None
            if lim is not None:
                var_name, lo_node = lim
                lim_var = sp.Symbol(var_name)
                lo = self.convert(lo_node)
                hi = self.convert(upper) if upper is not None else sp.oo
                if body is None:
                    return sp.Symbol(name)
                expr = self.convert(body)
                cls = sp.Sum if name == "sum" else sp.Product
                return cls(expr, (lim_var, lo, hi))
            if body is not None:
                expr = self.convert(body)
                free = list(expr.free_symbols)
                var = free[0] if len(free) == 1 else sp.Symbol("k")
                cls = sp.Sum if name == "sum" else sp.Product
                if lower is None and upper is None:
                    return cls(expr, var)
                lo = self.convert(lower) if lower is not None else sp.Integer(1)
                hi = self.convert(upper) if upper is not None else sp.oo
                return cls(expr, (var, lo, hi))
            return sp.Symbol(name)
        if name in ("int", "oint", "iint", "iiint", "iiiint"):
            integrand_node, var_name = self._split_differential(body)
            if integrand_node is None:
                return sp.Symbol(name)
            expr = self.convert(integrand_node)
            if var_name is None:
                free = list(expr.free_symbols)
                if len(free) != 1:
                    raise SympyBridgeError("cannot determine integration variable")
                lim_var = free[0]
            else:
                lim_var = sp.Symbol(var_name)
            if lower is not None and upper is not None:
                return sp.Integral(expr, (lim_var, self.convert(lower), self.convert(upper)))
            if lower is not None and upper is None:
                return sp.Integral(expr, (lim_var, self.convert(lower), sp.oo))
            if lower is None and upper is not None:
                return sp.Integral(expr, (lim_var, -sp.oo, self.convert(upper)))
            return sp.Integral(expr, lim_var)
        if name == "lim":
            lim = self._split_limit_rel(lower) if lower is not None else None
            if lim is not None and body is not None:
                var_name, point_node = lim
                try:
                    return sp.Limit(self.convert(body), sp.Symbol(var_name),
                                    self.convert(point_node), evaluate=False)
                except TypeError:
                    return sp.Limit(self.convert(body), sp.Symbol(var_name), self.convert(point_node))
            return self.convert(body) if body is not None else sp.Symbol("lim")
        if name in ("max", "min"):
            b = body
            if b is not None and b.get("type") == "delim":
                args = self._convert_delim_args(b)
                return sp.Max(*args) if name == "max" else sp.Min(*args)
            if b is not None:
                return sp.Max(self.convert(b)) if name == "max" else sp.Min(self.convert(b))
        raise SympyBridgeError(f"unsupported big operator {name!r}")

    def _convert_rel(self, node: Dict[str, Any]) -> Any:
        sp = _require_sympy()
        ops = node.get("ops", [])
        args = node.get("args", [])
        if not ops or len(args) < 2:
            raise SympyBridgeError("malformed relation")
        if len(ops) == 1 and len(args) == 2:
            l = self.convert(args[0])
            r = self.convert(args[1])
            op = ops[0]
            if op == "=":
                return sp.Eq(l, r)
            if op in ("!=", "ne"):
                return sp.Ne(l, r)
            if op == "<":
                return sp.Lt(l, r)
            if op == ">":
                return sp.Gt(l, r)
            if op in ("<=", "le"):
                return sp.Le(l, r)
            if op in (">=", "ge"):
                return sp.Ge(l, r)
            raise SympyBridgeError(f"unsupported relation operator {op!r}")
        if all(op == "=" for op in ops) and len(args) == len(ops) + 1:
            return [sp.Eq(self.convert(args[i]), self.convert(args[i + 1])) for i in range(len(ops))]
        raise SympyBridgeError("chained/non-equality relations are not supported")


def _rebuild_mul(factors: List[Dict[str, Any]]) -> Dict[str, Any]:
    if not factors:
        return A.num(1)
    if len(factors) == 1:
        return factors[0]
    return A.mul(*factors, op="implicit")


def ast_to_sympy(node: Dict[str, Any], *, function_symbols: Optional[Iterable[str]] = None,
                 evaluate: bool = True) -> Any:
    """Convert a codec AST node into a SymPy expression/equality/matrix."""
    _require_sympy()
    return _ToSympy(function_symbols=function_symbols, evaluate=evaluate).convert(node)


# ---------------------------------------------------------------------------
# SymPy -> AST
# ---------------------------------------------------------------------------


def sympy_to_ast(expr: Any) -> Dict[str, Any]:
    """Convert a SymPy expression into a codec AST node."""
    sp = _require_sympy()
    if isinstance(expr, bool):
        return A.sym("True" if expr else "False")
    if isinstance(expr, int):
        return A.num(expr if expr >= 0 else 0) if expr >= 0 else A.neg(A.num(-expr))
    if isinstance(expr, float):
        return A.num(repr(expr))
    if isinstance(expr, (list, tuple)):
        return A.lst(*[sympy_to_ast(x) for x in expr])

    def conv(e: Any) -> Dict[str, Any]:
        # numbers
        if e is sp.true:
            return A.sym("True")
        if e is sp.false:
            return A.sym("False")
        if isinstance(e, sp.Integer):
            return A.num(int(e)) if int(e) >= 0 else A.neg(A.num(-int(e)))
        if isinstance(e, sp.Rational):
            p, q = int(e.p), int(e.q)
            if q == 1:
                return A.num(p) if p >= 0 else A.neg(A.num(-p))
            if p < 0:
                return A.neg(A.frac(A.num(-p), A.num(q)))
            return A.frac(A.num(p), A.num(q))
        if isinstance(e, sp.Float):
            s = str(e)
            if s.startswith("-"):
                return A.neg(A.num(s[1:]))
            return A.num(s)
        if isinstance(e, sp.NumberSymbol):
            mapping = {sp.pi: A.sym("pi", kind="greek"), sp.E: A.sym("e", kind="const"),
                       sp.I: A.sym("i", kind="const")}
            if e in mapping:
                return mapping[e]
        if e is sp.oo:
            return A.sym("infty", kind="const")
        if e is -sp.oo:
            return A.neg(A.sym("infty", kind="const"))
        if isinstance(e, sp.Symbol):
            name = str(e)
            if name == "pi":
                return A.sym("pi", kind="greek")
            if name in ("oo", "infty"):
                return A.sym("infty", kind="const")
            m_iso = re.fullmatch(r"\^(\d+)_(\d+)([A-Z][a-z]?)", name)
            if m_iso:
                node: Dict[str, Any] = {"type": "prescript", "base": A.sym(m_iso.group(3))}
                node["pre_sup"] = A.num(m_iso.group(1))
                node["pre_sub"] = A.num(m_iso.group(2))
                return node
            if "_" in name and not name.startswith("("):
                base, sub = name.split("_", 1)
                if len(base) == 1 and sub.isdigit():
                    return A.subscript(A.sym(base), A.num(sub))
                base_node = A.sym(base) if len(base) == 1 else A.sym(base, font="rm")
                return A.subscript(base_node, _parse_subscript_text(sub))
            if len(name) == 1:
                return A.sym(name)
            if name in A.GREEK_NAMES:
                return A.sym(name, kind="greek")
            if name.endswith("'") and len(name) > 1:
                return {"type": "prime", "base": A.sym(name.rstrip("'")), "marks": len(name) - len(name.rstrip("'"))}
            return A.sym(name, font="rm")
        if isinstance(e, sp.Add):
            terms = list(e.args)
            # separate negative terms for readable minus rendering
            pos = [t for t in terms if not t.could_extract_minus_sign()]
            negs = [t for t in terms if t.could_extract_minus_sign()]
            out: Optional[Dict[str, Any]] = None
            for t in pos:
                c = conv(t)
                out = c if out is None else A.add(out, c)
            for t in negs:
                c = conv(-t)
                node = A.neg(c)
                out = node if out is None else A.minus(out, c)
            return out if out is not None else A.num(0)
        if isinstance(e, sp.Mul):
            coeff, rest = e.as_coeff_Mul()
            raw_factors = list(rest.args) if isinstance(rest, sp.Mul) else [rest]
            numer: List[Dict[str, Any]] = []
            denom: List[Dict[str, Any]] = []
            for rf in raw_factors:
                if isinstance(rf, sp.Pow) and rf.exp.is_number and rf.exp.is_negative:
                    pos_exp = -rf.exp
                    if pos_exp == 1:
                        denom.append(conv(rf.base))
                    else:
                        denom.append(A.power(conv(rf.base), conv(pos_exp)))
                else:
                    numer.append(conv(rf))
            neg = False
            if coeff == -1 or coeff is sp.S.NegativeOne:
                neg = True
            elif coeff != 1:
                cnode = conv(coeff)
                if isinstance(coeff, (sp.Integer, sp.Rational, sp.Float)) and float(coeff) < 0:
                    neg = True
                    cnode = conv(-coeff)
                numer.insert(0, cnode)
            if denom:
                top = _mul_nodes(numer) if numer else A.num(1)
                bottom = _mul_nodes(denom)
                node = A.frac(top, bottom)
            else:
                node = _mul_nodes(numer) if numer else A.num(1)
            if neg:
                node = A.neg(node)
            return node
        if isinstance(e, sp.Pow):
            base, exp = e.args
            if exp == sp.Rational(1, 2):
                return A.sqrt(conv(base))
            if isinstance(exp, sp.Rational) and exp.p == 1 and exp.q > 1 and exp.q < 100:
                return A.sqrt(conv(base), index=A.num(int(exp.q)))
            if exp == -1:
                return A.frac(A.num(1), conv(base))
            if isinstance(exp, sp.Integer) and int(exp) < 0:
                return A.frac(A.num(1), A.power(conv(base), A.num(-int(exp))))
            return A.power(conv(base), conv(exp))
        if isinstance(e, sp.Abs):
            return A.delim("|", "|", conv(e.args[0]))
        if isinstance(e, sp.factorial):
            return {"type": "factorial", "base": conv(e.args[0])}
        if isinstance(e, sp.binomial):
            return A.frac(conv(e.args[0]), conv(e.args[1]), kind="binom")
        if isinstance(e, sp.Derivative):
            base_expr = e.expr
            var = e.variables[0] if e.variables else sp.Symbol("x")
            marks = 1
            if isinstance(base_expr, sp.Derivative):
                marks += len(base_expr.variables)
                base_expr = base_expr.expr
            if hasattr(base_expr, "func") and not isinstance(base_expr, sp.Symbol) and base_expr.args:
                fn_name = base_expr.func.__name__
                args = base_expr.args
                if fn_name not in FUNC_MAP and fn_name not in ("log",):
                    fn_node = A.sym(fn_name) if len(fn_name) == 1 else A.sym(fn_name, font="rm")
                    arg_nodes = [conv(a) for a in args]
                    body = arg_nodes[0] if len(arg_nodes) == 1 else A.lst(*arg_nodes)
                    return A.mul({"type": "prime", "base": fn_node, "marks": marks},
                                 A.delim("(", ")", body), op="implicit")
                call = _apply_ast(fn_name, [conv(a) for a in args])
                return {"type": "prime", "base": call, "marks": marks}
            return {"type": "prime", "base": conv(base_expr), "marks": marks}
        if isinstance(e, sp.Integral):
            lims = list(e.limits)
            integrand_body = conv(e.function)
            int_node: Optional[Dict[str, Any]] = None
            var = lims[0][0] if lims and hasattr(lims[0], "__len__") else (
                e.variables[0] if e.variables else sp.Symbol("x"))
            for lim in reversed(lims):
                if hasattr(lim, "__len__") and len(lim) == 3:
                    _, lo, hi = lim
                    var = lim[0] if hasattr(lim, "__getitem__") else var
                    body = A.mul(integrand_body, A.space("thin"), A.sym("d"), A.sym(str(var)))
                    integrand_body = A.bigop("int", conv(lo), conv(hi), body)
                else:
                    var = lim[0] if hasattr(lim, "__getitem__") else var
                    body = A.mul(integrand_body, A.space("thin"), A.sym("d"), A.sym(str(var)))
                    integrand_body = A.bigop("int", body=body)
            if not lims:
                integrand_body = A.bigop("int", body=A.mul(integrand_body, A.space("thin"),
                                                         A.sym("d"), A.sym(str(var))))
            return integrand_body
        if isinstance(e, sp.Sum) or isinstance(e, sp.Product):
            name = "sum" if isinstance(e, sp.Sum) else "prod"
            fn = conv(e.function)
            lims = list(e.limits)
            out = fn
            for lim in lims:
                if hasattr(lim, "__len__") and len(lim) == 3:
                    k, lo, hi = lim
                    lower = A.eq(A.sym(str(k)), conv(lo))
                    out = A.bigop(name, lower, conv(hi), out)
                else:
                    out = A.bigop(name, body=out)
            if not lims:
                out = A.bigop(name, body=out)
            return out
        if isinstance(e, sp.Limit):
            args = e.args
            var = args[1] if len(args) > 1 else sp.Symbol("x")
            point = args[2] if len(args) > 2 else sp.Integer(0)
            expr = args[0] if args else sp.Symbol("x")
            return A.bigop("lim", A.rel(["to"], [A.sym(str(var)), conv(point)]), None, conv(expr))
        if isinstance(e, sp.Equality):
            return A.eq(conv(e.lhs), conv(e.rhs))
        if isinstance(e, sp.Unequality) or isinstance(e, sp.StrictLessThan) or isinstance(e, sp.LessThan) \
                or isinstance(e, sp.StrictGreaterThan) or isinstance(e, sp.GreaterThan):
            opmap = {sp.Equality: "=", sp.Unequality: "!=", sp.StrictLessThan: "<",
                     sp.LessThan: "<=", sp.StrictGreaterThan: ">", sp.GreaterThan: ">="}
            op = "="
            for cls, o in opmap.items():
                if isinstance(e, cls):
                    op = o
                    break
            return A.rel([op], [conv(e.lhs), conv(e.rhs)])
        if isinstance(e, sp.Union) or isinstance(e, sp.Intersection):
            opname = "cup" if isinstance(e, sp.Union) else "cap"
            items = [conv(a) for a in e.args]
            out = items[0]
            for it in items[1:]:
                out = A.binop(opname, out, it)
            return out
        if isinstance(e, sp.Interval):
            left = "(" if e.left_open else "["
            right = ")" if e.right_open else "]"
            return A.delim(left, right, A.lst(conv(e.start), conv(e.end)))
        if isinstance(e, sp.FiniteSet):
            return A.delim("\\{", "\\}", A.lst(*[conv(a) for a in e.args]))
        if isinstance(e, sp.Piecewise):
            rows = []
            for expr_part, cond in e.args:
                rows.append([conv(expr_part), conv(cond)])
            return A.matrix("cases", rows)
        if isinstance(e, sp.MatrixBase):
            rows = [[conv(e[i, j]) for j in range(e.cols)] for i in range(e.rows)]
            return A.matrix("pmatrix", rows)
        if isinstance(e, sp.Tuple):
            return A.lst(*[conv(a) for a in e.args])
        if isinstance(e, sp.core.function.AppliedUndef):
            name = e.func.__name__
            args = [conv(a) for a in e.args]
            return _apply_ast(name, args)
        if isinstance(e, sp.Function):
            name = e.func.__name__ if hasattr(e, "func") else str(e)
            args = [conv(a) for a in e.args]
            fn_ast = A.op(name) if name in FUNC_MAP or name in A.KNOWN_OPERATORS else A.sym(name)
            if not args:
                return fn_ast
            if name == "log" and len(args) == 2:
                return A.mul(A.subscript(A.op("log"), args[1]), A.delim("(", ")", args[0]))
            call = A.mul(fn_ast, A.delim("(", ")", args[0] if len(args) == 1 else A.lst(*args)))
            return call
        # last resort: string symbol
        return A.sym(str(e), font="rm")

    return conv(expr)


def _mul_nodes(factors: List[Dict[str, Any]]) -> Dict[str, Any]:
    if not factors:
        return A.num(1)
    if len(factors) == 1:
        return factors[0]
    return A.mul(*factors, op="implicit")


def _parse_subscript_text(sub: str) -> Dict[str, Any]:
    if sub.isdigit():
        return A.num(sub)
    if len(sub) == 1:
        return A.sym(sub)
    import re as _re
    parts = _re.findall(r"\d+|[A-Za-z]|[^\sA-Za-z0-9]", sub)
    if not parts:
        return A.sym(sub, font="rm")
    nodes: List[Dict[str, Any]] = []
    for p in parts:
        if p.isdigit():
            nodes.append(A.num(p))
        elif len(p) == 1 and p.isalpha():
            nodes.append(A.sym(p))
        else:
            nodes.append(A.sym(p, font="rm"))
    return _mul_nodes(nodes)


def _apply_ast(name: str, args: List[Dict[str, Any]]) -> Dict[str, Any]:
    fn = A.op(name) if name in A.KNOWN_OPERATORS or name in FUNC_MAP else A.sym(name)
    if not args:
        return fn
    body = args[0] if len(args) == 1 else A.lst(*args)
    return A.mul(fn, A.delim("(", ")", body))


# ---------------------------------------------------------------------------
# Numeric evaluation helper (safe: SymPy lambdify on constructed expression)
# ---------------------------------------------------------------------------


def evaluate_numeric(node: Dict[str, Any], subs: Optional[Dict[str, Any]] = None) -> Any:
    """Substitute symbols and evaluate numerically using SymPy ``evalf``."""
    sp = _require_sympy()
    expr = ast_to_sympy(node)
    if subs:
        mapping = {sp.Symbol(k): sp.sympify(v) for k, v in subs.items()}
        expr = expr.subs(mapping)
    return expr.evalf()
