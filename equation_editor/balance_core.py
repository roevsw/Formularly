"""Canonical balancing for reactions with more than one positive solution.

The conservation matrix A (one row per conserved element and, for ionic
reactions, a charge row) defines the solution space ``A x = 0``.  When the
nullspace has several positive directions, several different stoichiometries
conserve every atom and the total charge.

This module chooses one balance deterministically: the balance with the smallest
total number of formula units, with ties broken lexicographically in the input
species order.  For redox systems a caller may pass chemically preferred
candidate vectors (for example the combination of the oxidation and reduction
half-reactions); the first valid candidate is then used.  Other valid balances
are returned alongside the chosen one so that a caller can show alternatives.

All arithmetic uses :class:`fractions.Fraction`; no floating-point rounding is
involved.
"""
from __future__ import annotations

from fractions import Fraction
from itertools import combinations, product
from math import gcd
from typing import Any, Dict, Iterable, Iterator, List, Optional, Sequence, Tuple

SELECTION_RULE = "smallest-total-coefficients"
HALF_REACTION_RULE = "half-reaction-preference"
MAX_ENUMERATED = 1_500_000


def to_fraction(value: Any) -> Fraction:
    """Convert an int, string, Fraction or ``{n, d}`` object to a Fraction."""
    if isinstance(value, Fraction):
        return value
    if isinstance(value, bool):
        return Fraction(int(value))
    if isinstance(value, int):
        return Fraction(value)
    if isinstance(value, float):
        return Fraction(str(value))
    if isinstance(value, str):
        return Fraction(value.strip())
    if isinstance(value, dict) and "n" in value and "d" in value:
        return Fraction(int(value["n"]), int(value["d"]))
    return Fraction(value)


def _lcm(a: int, b: int) -> int:
    if a == 0 or b == 0:
        return 0
    return abs(a // gcd(a, b) * b)


def species_signature(elements: Dict[str, int], charge: Any = 0) -> str:
    """Formula-composition key that ignores phase labels and species order."""
    parts: List[str] = []
    for el in sorted(elements):
        count = int(elements[el])
        if count:
            parts.append(f"{el}{count}")
    return "".join(parts) + "|" + str(to_fraction(charge))


def rref(matrix: Sequence[Sequence[Any]], cols: int) -> Tuple[List[List[Fraction]], List[int]]:
    """Reduced row echelon form over the rationals."""
    R = [[to_fraction(v) for v in row] for row in matrix]
    rows = len(R)
    pivots: List[int] = []
    row = 0
    for col in range(cols):
        if row >= rows:
            break
        sel = None
        for r in range(row, rows):
            if R[r][col] != 0:
                sel = r
                break
        if sel is None:
            continue
        R[row], R[sel] = R[sel], R[row]
        pivot = R[row][col]
        R[row] = [v / pivot for v in R[row]]
        for r in range(rows):
            if r != row and R[r][col] != 0:
                factor = R[r][col]
                R[r] = [a - factor * b for a, b in zip(R[r], R[row])]
        pivots.append(col)
        row += 1
    return R, pivots


def _primitive_nonnegative(vec: Sequence[Fraction]) -> Optional[Tuple[int, ...]]:
    """Scale a rational vector to a primitive integer vector with entries >= 0."""
    values = [to_fraction(v) for v in vec]
    if all(v == 0 for v in values):
        return None
    if all(v <= 0 for v in values):
        values = [-v for v in values]
    if not all(v >= 0 for v in values):
        return None
    L = 1
    for v in values:
        L = _lcm(L, v.denominator)
    ints = [int(v * L) for v in values]
    g = 0
    for v in ints:
        g = gcd(g, abs(v))
    if g == 0:
        return None
    return tuple(v // g for v in ints)


def _extreme_rays(matrix: Sequence[Sequence[Fraction]], n: int, rank: int) -> List[Tuple[int, ...]]:
    """All primitive extreme rays of ``{x >= 0 : A x = 0}``."""
    rays = set()
    for col in range(n):
        if all(row[col] == 0 for row in matrix):
            ray = [0] * n
            ray[col] = 1
            rays.add(tuple(ray))
    max_support = min(rank + 1, n)
    for size in range(2, max_support + 1):
        for support in combinations(range(n), size):
            sub = [[row[c] for c in support] for row in matrix]
            R, pivots = rref(sub, size)
            if len(pivots) != size - 1:
                continue
            free = [c for c in range(size) if c not in pivots]
            if len(free) != 1:
                continue
            vec = [Fraction(0) for _ in range(size)]
            fc = free[0]
            vec[fc] = Fraction(1)
            for pi, pc in enumerate(pivots):
                vec[pc] = -R[pi][fc]
            primitive = _primitive_nonnegative(vec)
            if primitive is None:
                continue
            full = [0] * n
            for idx, col in enumerate(support):
                full[col] = primitive[idx]
            rays.add(tuple(full))
    return sorted(rays)


def _ray_weight_limit(count: int) -> int:
    for weight in (3, 2, 1):
        if (weight + 1) ** count <= 5000:
            return weight
    return 1


def _primitive_positive_vector(vec: Sequence[Any]) -> Optional[Tuple[int, ...]]:
    primitive = _primitive_nonnegative([to_fraction(v) for v in vec])
    if primitive is None or not all(v > 0 for v in primitive):
        return None
    return primitive


def _satisfies(matrix: Sequence[Sequence[Fraction]], vec: Sequence[int]) -> bool:
    for row in matrix:
        total = Fraction(0)
        for a, x in zip(row, vec):
            total += a * x
        if total != 0:
            return False
    return True


def align_preferred(
    candidate: Iterable[Tuple[str, str, Any]],
    targets: Sequence[Tuple[str, str]],
) -> Optional[List[Fraction]]:
    """Align side/signature/coefficient triples to a species list.

    ``candidate`` items are ``(side, signature, coefficient)`` where side is
    ``"left"`` or ``"right"``.  ``targets`` is the target species list in the
    same convention.  Returns ``None`` when the species do not match exactly.
    """
    totals: Dict[Tuple[str, str], Fraction] = {}
    for side, sig, coeff in candidate:
        value = to_fraction(coeff)
        key = (side, sig)
        totals[key] = totals.get(key, Fraction(0)) + value
    keys = set(totals)
    if len(keys) != len(targets) or any(key not in keys for key in targets):
        return None
    out: List[Fraction] = []
    for key in targets:
        value = totals[key]
        if value <= 0:
            return None
        out.append(value)
    return out


def _compositions(total: int, parts: int, prefix: Tuple[int, ...] = ()) -> Iterator[Tuple[int, ...]]:
    if parts == 1:
        if total >= 1:
            yield prefix + (total,)
        return
    for value in range(1, total - parts + 2):
        yield from _compositions(total - value, parts - 1, prefix + (value,))


def _collect_solutions(
    rays: Sequence[Tuple[int, ...]],
    n: int,
    max_weight: int,
    limit: int = 256,
) -> List[Tuple[int, ...]]:
    """Simple positive balances formed from bounded ray combinations."""
    found: Dict[Tuple[int, ...], None] = {}
    for weights in product(range(max_weight + 1), repeat=len(rays)):
        if not any(weights):
            continue
        raw = [0] * n
        for weight, ray in zip(weights, rays):
            if weight:
                for i in range(n):
                    raw[i] += weight * ray[i]
        if any(v <= 0 for v in raw):
            continue
        primitive = _primitive_nonnegative([Fraction(v) for v in raw])
        if primitive is not None and all(v > 0 for v in primitive):
            found[primitive] = None
            if len(found) >= limit:
                break
    return list(found)


def choose_balance(
    matrix: Sequence[Sequence[Any]],
    max_alternatives: int = 4,
    preferred: Optional[Iterable[Sequence[Any]]] = None,
) -> Dict[str, Any]:
    """Choose a canonical positive integer balance for a conservation matrix.

    Returns ``{ok, coefficients, underdetermined, degrees_of_freedom,
    alternatives, selection_rule}``.  ``ok`` is false with ``code`` either
    ``"no_nullspace"`` or ``"no_positive_solution"`` when no strictly positive
    integer vector exists.
    """
    rows = [[to_fraction(v) for v in row] for row in matrix]
    n = len(rows[0]) if rows else 0
    if n == 0:
        return {"ok": False, "code": "no_nullspace", "degrees_of_freedom": 0}
    R, pivots = rref(rows, n)
    r = len(pivots)
    free = [c for c in range(n) if c not in pivots]
    d = len(free)
    if d == 0:
        return {"ok": False, "code": "no_nullspace", "degrees_of_freedom": 0}

    if d == 1:
        fc = free[0]
        vec = [Fraction(0) for _ in range(n)]
        vec[fc] = Fraction(1)
        for pi, pc in enumerate(pivots):
            vec[pc] = -R[pi][fc]
        primitive = _primitive_positive_vector(vec)
        if primitive is None:
            return {"ok": False, "code": "no_positive_solution", "degrees_of_freedom": 1}
        return {
            "ok": True,
            "coefficients": list(primitive),
            "underdetermined": False,
            "degrees_of_freedom": 1,
            "alternatives": [],
            "selection_rule": SELECTION_RULE,
        }

    rays = _extreme_rays(rows, n, r)
    if not rays:
        return {"ok": False, "code": "no_positive_solution", "degrees_of_freedom": d}
    covered = [any(ray[i] > 0 for ray in rays) for i in range(n)]
    if not all(covered):
        return {"ok": False, "code": "no_positive_solution", "degrees_of_freedom": d}
    if len(rays) == 1:
        return {
            "ok": True,
            "coefficients": list(rays[0]),
            "underdetermined": False,
            "degrees_of_freedom": d,
            "alternatives": [],
            "selection_rule": SELECTION_RULE,
        }

    # Candidate solutions from simple combinations of the extreme rays.
    weight_limit = _ray_weight_limit(len(rays))
    ray_solutions = _collect_solutions(rays, n, weight_limit)
    best: Optional[Tuple[int, ...]] = None
    best_sum: Optional[int] = None
    for vec in ray_solutions:
        total = sum(vec)
        if best is None or (total, vec) < (best_sum, best):
            best, best_sum = vec, total
    if best is None:
        return {"ok": False, "code": "no_positive_solution", "degrees_of_freedom": d}
    initial_best_sum = best_sum

    # Validate caller-supplied chemically preferred balances.
    preferred_vectors: List[Tuple[int, ...]] = []
    if preferred:
        for candidate in preferred:
            try:
                if len(candidate) != n:
                    continue
                primitive = _primitive_positive_vector(candidate)
            except Exception:  # noqa: BLE001 - malformed candidate is skipped
                continue
            if primitive is None or not _satisfies(rows, primitive):
                continue
            if primitive not in preferred_vectors:
                preferred_vectors.append(primitive)
                if sum(primitive) < best_sum:
                    best, best_sum = primitive, sum(primitive)

    # Exact bounded enumeration of primitive positive solutions.
    # Free coordinates t are positive integers; pivot coordinates are rational
    # linear combinations of t.  Multiply each pivot form by its common
    # denominator so the inner loop uses integer arithmetic only.
    pivot_forms: List[Tuple[int, List[int]]] = []
    for pi, pc in enumerate(pivots):
        coeffs = [-R[pi][fc] for fc in free]
        denom = 1
        for coeff in coeffs:
            denom = _lcm(denom, coeff.denominator)
        numer = [int(coeff * denom) for coeff in coeffs]
        pivot_forms.append((denom, numer))

    solutions: Dict[Tuple[int, ...], None] = {vec: None for vec in ray_solutions}
    for vec in preferred_vectors:
        solutions[vec] = None
    solutions[best] = None

    enumerated = 0
    total_t = d
    while total_t <= best_sum - r and enumerated < MAX_ENUMERATED:
        for t in _compositions(total_t, d):
            g = 0
            for value in t:
                g = gcd(g, value)
            if g != 1:
                continue
            enumerated += 1
            if enumerated > MAX_ENUMERATED:
                break
            vec = [0] * n
            for j, fc in enumerate(free):
                vec[fc] = t[j]
            ok = True
            for pi, (pc, (denom, numer)) in enumerate(zip(pivots, pivot_forms)):
                acc = 0
                for value, coeff in zip(t, numer):
                    acc += value * coeff
                if acc % denom != 0:
                    ok = False
                    break
                value = acc // denom
                if value < 1:
                    ok = False
                    break
                vec[pc] = value
            if not ok:
                continue
            candidate = tuple(vec)
            total = sum(candidate)
            if total <= initial_best_sum:
                solutions[candidate] = None
            if total < best_sum or (total == best_sum and candidate < best):
                best, best_sum = candidate, total
        total_t += 1

    chosen = preferred_vectors[0] if preferred_vectors else best
    rule = HALF_REACTION_RULE if preferred_vectors and chosen != best else SELECTION_RULE
    solutions[best] = None
    alternatives = sorted(
        (vec for vec in solutions if vec != chosen),
        key=lambda vec: (sum(vec), vec),
    )[:max(0, max_alternatives)]
    return {
        "ok": True,
        "coefficients": list(chosen),
        "underdetermined": True,
        "degrees_of_freedom": d,
        "alternatives": [list(vec) for vec in alternatives],
        "selection_rule": rule,
    }
