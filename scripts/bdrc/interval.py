"""Interval arithmetic and comparison semantics shared by all rules.

All electrical/timing values are closed intervals ``(lo, hi)``. A comparison
against a limit only yields a certain violation when the *lowest* possible
actual value exceeds the *highest* allowed limit; if the actual interval
crosses the limit the result is merely possible (inferred, never P0).
"""
from __future__ import annotations

import math

EPS = 1e-9


def normalize(value):
    """Return (lo, hi) for a finite scalar/range, or None when invalid.

    Inverted ranges (lo > hi) are rejected rather than silently sorted.
    """
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        number = float(value)
        if not math.isfinite(number):
            return None
        return number, number
    if isinstance(value, (list, tuple)) and len(value) == 2:
        raw_lo, raw_hi = value
        if isinstance(raw_lo, bool) or isinstance(raw_hi, bool):
            return None
        if not isinstance(raw_lo, (int, float)) or not isinstance(raw_hi, (int, float)):
            return None
        lo, hi = float(raw_lo), float(raw_hi)
        if not (math.isfinite(lo) and math.isfinite(hi)) or lo > hi:
            return None
        return lo, hi
    if isinstance(value, dict):
        raw_lo = raw_hi = None
        for lo_key, hi_key in (("min", "max"), ("min_v", "max_v"), ("min_ms", "max_ms"), ("lo", "hi")):
            if lo_key in value or hi_key in value:
                raw_lo, raw_hi = value.get(lo_key), value.get(hi_key)
                break
        if raw_lo is None or raw_hi is None:
            return None
        if isinstance(raw_lo, bool) or isinstance(raw_hi, bool):
            return None
        if not isinstance(raw_lo, (int, float)) or not isinstance(raw_hi, (int, float)):
            return None
        lo, hi = float(raw_lo), float(raw_hi)
        if not (math.isfinite(lo) and math.isfinite(hi)) or lo > hi:
            return None
        return lo, hi
    return None


def compare_upper(actual, limit) -> str:
    """Compare interval ``actual`` against an upper limit interval.

    Returns ``"within"`` (guaranteed <= limit), ``"crossing"`` (may exceed) or
    ``"exceeds"`` (guaranteed > limit).
    """
    a_lo, a_hi = actual
    l_lo, l_hi = limit
    if a_lo > l_hi + EPS:
        return "exceeds"
    if a_hi <= l_lo + EPS:
        return "within"
    return "crossing"


def compare_lower(actual, limit) -> str:
    """Compare interval ``actual`` against a lower limit interval.

    Returns ``"within"`` (guaranteed >= limit), ``"crossing"`` (may fall below)
    or ``"exceeds"`` (guaranteed < limit).
    """
    a_lo, a_hi = actual
    l_lo, l_hi = limit
    if a_hi < l_lo - EPS:
        return "exceeds"
    if a_lo >= l_hi - EPS:
        return "within"
    return "crossing"


def fmt(value) -> str:
    if value is None:
        return "?"
    lo, hi = normalize(value) or (float("nan"), float("nan"))
    if lo == hi:
        return f"{lo:g}"
    return f"[{lo:g},{hi:g}]"
