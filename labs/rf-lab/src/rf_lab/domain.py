"""Deterministic RF network calculations using SI units."""

from __future__ import annotations

import cmath
import math
from collections.abc import Mapping, Sequence
from functools import wraps
from typing import Any

MAX_SWEEP_ELEMENTS = 32


class DomainError(ValueError):
    """An input is invalid or a requested network calculation is singular."""


def _checked(value: complex) -> complex:
    if not math.isfinite(value.real) or not math.isfinite(value.imag):
        raise DomainError("calculation exceeds the finite numeric range")
    return value


def _numeric_errors(function):
    @wraps(function)
    def checked(*args, **kwargs):
        try:
            return function(*args, **kwargs)
        except (OverflowError, ZeroDivisionError, FloatingPointError) as error:
            raise DomainError("calculation exceeds the finite numeric range or is singular") from error
    return checked


def _number(value: Any, name: str, *, minimum: float | None = None) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise DomainError(f"{name} must be a finite number")
    try:
        result = float(value)
    except (OverflowError, ValueError) as exc:
        raise DomainError(f"{name} must be a finite number") from exc
    if not math.isfinite(result) or (minimum is not None and result < minimum):
        requirement = "finite and " + (f"at least {minimum}" if minimum else "non-negative")
        raise DomainError(f"{name} must be {requirement}")
    return result


def parse_complex(value: Any, name: str = "value") -> complex:
    """Parse a JSON object with real/imaginary parts or a finite real number."""
    if isinstance(value, Mapping):
        if set(value) != {"real", "imag"}:
            raise DomainError(f"{name} must contain exactly real and imag")
        return complex(_number(value["real"], f"{name}.real"),
                       _number(value["imag"], f"{name}.imag"))
    return complex(_number(value, name), 0.0)


def complex_json(value: complex) -> dict[str, float]:
    if not math.isfinite(value.real) or not math.isfinite(value.imag):
        raise DomainError("calculation produced a non-finite result")
    return {"real": value.real, "imag": value.imag}


def parse_load(value: Any) -> complex | None:
    """Return finite load impedance; None represents an ideal open circuit."""
    if isinstance(value, Mapping) and "kind" in value:
        if (not isinstance(value["kind"], str) or value["kind"] not in {"open", "short"}
                or set(value) != {"kind"}):
            raise DomainError("ideal load kind must be open or short")
        return None if value["kind"] == "open" else 0j
    return parse_complex(value, "impedance")


@_numeric_errors
def analyze_load(load: complex | None, reference_ohms: Any = 50) -> dict[str, Any]:
    """Calculate load reflection coefficient and passive-load VSWR."""
    z0 = _number(reference_ohms, "reference_ohms", minimum=0)
    if z0 == 0:
        raise DomainError("reference_ohms must be greater than zero")
    if load is not None and load + z0 == 0:
        raise DomainError("reflection coefficient is singular for this load")
    gamma = 1 + 0j if load is None else _checked(load - z0) / _checked(load + z0)
    if not math.isfinite(gamma.real) or not math.isfinite(gamma.imag):
        raise DomainError("reflection coefficient is singular for this load")
    magnitude = abs(gamma)
    if not math.isfinite(magnitude):
        raise DomainError("reflection magnitude exceeds the finite numeric range")
    if magnitude > 1:
        vswr, vswr_defined = None, False
    elif magnitude == 1:
        vswr, vswr_defined = None, True
    else:
        vswr, vswr_defined = (1 + magnitude) / (1 - magnitude), True
    return {
        "reflection_coefficient": complex_json(gamma),
        "magnitude": magnitude,
        "phase_degrees": math.degrees(cmath.phase(gamma)) if magnitude else 0.0,
        "vswr": vswr,
        "vswr_infinite": vswr_defined and vswr is None,
        "vswr_defined": vswr_defined,
    }


def _matrix(value: Any) -> tuple[complex, complex, complex, complex]:
    if not isinstance(value, Mapping) or set(value) != {"A", "B", "C", "D"}:
        raise DomainError("abcd must contain exactly A, B, C and D")
    return tuple(parse_complex(value[key], f"abcd.{key}") for key in ("A", "B", "C", "D"))


@_numeric_errors
def abcd_to_s(abcd: Any, reference_ohms: Any = 50) -> dict[str, dict[str, float]]:
    """Convert ABCD parameters to S parameters for equal real reference ports."""
    a, b, c, d = _matrix(abcd)
    z0 = _number(reference_ohms, "reference_ohms", minimum=0)
    if z0 == 0:
        raise DomainError("reference_ohms must be greater than zero")
    normalized_terms = tuple(_checked(term) for term in (a, b / z0, c * z0, d))
    denominator = _checked(sum(normalized_terms))
    denominator_scale = sum(abs(term) for term in normalized_terms)
    if not math.isfinite(denominator_scale):
        raise DomainError("ABCD conversion exceeds the finite numeric range")
    if denominator_scale == 0 or abs(denominator) <= 1e-15 * denominator_scale:
        raise DomainError("ABCD-to-S conversion is singular for this network")
    ad, bc = _checked(a * d), _checked(b * c)
    if (a != 0 and d != 0 and ad == 0) or (b != 0 and c != 0 and bc == 0):
        raise DomainError("ABCD determinant is outside the finite numeric range")
    values = {
        "S11": (a + b / z0 - c * z0 - d) / denominator,
        "S21": 2 / denominator,
        "S12": 2 * _checked(ad - bc) / denominator,
        "S22": (-a + b / z0 - c * z0 + d) / denominator,
    }
    return {key: complex_json(value) for key, value in values.items()}


def _element_abcd(element: Any, frequency_hz: float) -> tuple[complex, complex, complex, complex]:
    if not isinstance(element, Mapping) or set(element) != {"topology", "component", "value"}:
        raise DomainError("each element needs topology, component and value")
    topology, component = element["topology"], element["component"]
    if (not isinstance(topology, str) or not isinstance(component, str)
            or topology not in {"series", "shunt"}
            or component not in {"resistor", "inductor", "capacitor"}):
        raise DomainError("element topology or component is unsupported")
    value = _number(element["value"], "element.value", minimum=0)
    if value == 0:
        raise DomainError("component value must be greater than zero")
    if component == "resistor":
        quantity = value if topology == "series" else 1 / value
    else:
        omega = 2 * math.pi * frequency_hz
        product = omega * value
        if not math.isfinite(omega) or not math.isfinite(product) or product == 0:
            raise DomainError("reactive impedance/admittance is outside the finite numeric range")
        inverse = (component == "inductor" and topology == "shunt") or (
            component == "capacitor" and topology == "series"
        )
        quantity = 1 / (1j * product) if inverse else 1j * product
    _checked(complex(quantity))
    if topology == "series":
        return 1 + 0j, quantity, 0j, 1 + 0j
    return 1 + 0j, 0j, quantity, 1 + 0j


@_numeric_errors
def cascade_abcd(elements: Sequence[Any], frequency_hz: Any) -> dict[str, dict[str, float]]:
    """Cascade ideal lumped series/shunt R, L or C elements in listed order."""
    frequency = _number(frequency_hz, "frequency_hz", minimum=0)
    if frequency == 0:
        raise DomainError("frequency_hz must be greater than zero")
    if (isinstance(elements, (str, bytes)) or not isinstance(elements, Sequence)
            or not 1 <= len(elements) <= MAX_SWEEP_ELEMENTS):
        raise DomainError(f"elements must be an array of 1 to {MAX_SWEEP_ELEMENTS} elements")
    a, b, c, d = 1 + 0j, 0j, 0j, 1 + 0j
    for element in elements:
        e, f, g, h = _element_abcd(element, frequency)
        a, b, c, d = a * e + b * g, a * f + b * h, c * e + d * g, c * f + d * h
        for value in (a, b, c, d):
            _checked(value)
    return {key: complex_json(value) for key, value in zip(("A", "B", "C", "D"), (a, b, c, d))}


def _s_metrics(s: dict[str, dict[str, float]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, parts in s.items():
        value = complex(parts["real"], parts["imag"])
        magnitude = abs(value)
        if not math.isfinite(magnitude):
            raise DomainError("S-parameter magnitude exceeds the finite numeric range")
        result[key] = parts
        result[f"{key}_magnitude"] = magnitude
        result[f"{key}_db"] = 20 * math.log10(magnitude) if magnitude else None
    return result


@_numeric_errors
def frequency_sweep(payload: Any) -> dict[str, Any]:
    """Evaluate an ideal lumped-element two-port over a logarithmic sweep."""
    if not isinstance(payload, Mapping):
        raise DomainError("request body must be an object")
    required = {"start_hz", "stop_hz", "points", "reference_ohms", "elements"}
    if set(payload) != required:
        raise DomainError(f"request must contain exactly {', '.join(sorted(required))}")
    start = _number(payload["start_hz"], "start_hz", minimum=0)
    stop = _number(payload["stop_hz"], "stop_hz", minimum=0)
    count = payload["points"]
    if start == 0 or stop <= start:
        raise DomainError("stop_hz must be greater than start_hz, and both must be positive")
    if type(count) is not int or not 2 <= count <= 1001:
        raise DomainError("points must be an integer from 2 to 1001")
    ref = _number(payload["reference_ohms"], "reference_ohms", minimum=0)
    if ref == 0:
        raise DomainError("reference_ohms must be greater than zero")
    elements = payload["elements"]
    points = []
    log_start, log_stop = math.log(start), math.log(stop)
    for index in range(count):
        if index == 0:
            frequency = start
        elif index == count - 1:
            frequency = stop
        else:
            fraction = index / (count - 1)
            frequency = math.exp((1 - fraction) * log_start + fraction * log_stop)
        abcd = cascade_abcd(elements, frequency)
        points.append({"frequency_hz": frequency, "abcd": abcd,
                       "s_parameters": _s_metrics(abcd_to_s(abcd, ref))})
    return {"frequency_unit": "Hz", "reference_ohms": ref, "points": points}


PRACTICES = {
    "matched-load": {
        "title": "Carga adaptada",
        "prompt": "Para ZL = 50 + j0 Ω y Z0 = 50 Ω, calcula Γ (real e imaginario).",
        "expected": (0.0, 0.0),
        "explanation": "Una carga igual a la impedancia de referencia tiene Γ = 0 y ROE = 1.",
    },
    "short-circuit": {
        "title": "Cortocircuito ideal",
        "prompt": "Para un cortocircuito ideal, calcula Γ (real e imaginario) con Z0 real positivo.",
        "expected": (-1.0, 0.0),
        "explanation": "Al tender ZL a cero, (ZL − Z0)/(ZL + Z0) = −1.",
    },
    "open-circuit": {
        "title": "Circuito abierto ideal",
        "prompt": "Para un circuito abierto ideal, calcula Γ (real e imaginario) con Z0 real positivo.",
        "expected": (1.0, 0.0),
        "explanation": "Al tender ZL a infinito, Γ tiende a +1.",
    },
    "quarter-wave": {
        "title": "Impedancia de entrada",
        "prompt": "Una línea ideal sin pérdidas de λ/4 termina en 100 Ω. Con Z0 = 50 Ω, calcula Zin real (Ω).",
        "expected": 25.0,
        "explanation": "Para una línea ideal λ/4, Zin = Z0²/ZL = 50²/100 = 25 Ω.",
    },
}


def check_practice(practice_id: str, answer: Any) -> dict[str, Any]:
    """Check user-submitted analytic fundamentals answers."""
    if practice_id not in PRACTICES:
        raise DomainError("unknown practice")
    practice = PRACTICES[practice_id]
    try:
        if practice_id == "quarter-wave":
            submitted = _number(answer, "answer")
            correct = math.isclose(submitted, practice["expected"], rel_tol=1e-6, abs_tol=1e-9)
        else:
            submitted = parse_complex(answer, "answer")
            expected = practice["expected"]
            correct = math.isclose(submitted.real, expected[0], abs_tol=1e-6) and math.isclose(
                submitted.imag, expected[1], abs_tol=1e-6)
    except DomainError:
        raise
    return {"correct": correct, "explanation": practice["explanation"]}
