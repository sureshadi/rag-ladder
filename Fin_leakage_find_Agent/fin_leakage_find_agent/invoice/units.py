"""Units of measure: normalise how they are written, and convert between them.

normalize_unit("pcs") == "each", normalize_unit("per hour") == "hour". A unit the table does
not know is kept (lower case, singular), so "bundle" stays "bundle" and simply has no conversion.

conversion_factor(a, b) answers: how many b make one a? Standard factors (dozen, minutes,
grams, pounds, ounces) are built in, and an item's own pack sizes (1 box = 10 each) are added
per call. Factors are Decimals, so prices convert without float error.
"""

from __future__ import annotations

from collections import deque
from decimal import Decimal
from typing import Iterable

ALIASES = {
    "each": ("each", "ea", "pc", "pcs", "piece", "pieces", "unit", "units", "item", "items"),
    "dozen": ("dozen", "dozens", "doz", "dz"),
    "hour": ("hour", "hours", "hr", "hrs", "h"),
    "minute": ("minute", "minutes", "min", "mins"),
    "kg": ("kg", "kgs", "kilo", "kilos", "kilogram", "kilograms"),
    "g": ("g", "gram", "grams"),
    "lb": ("lb", "lbs", "pound", "pounds"),
    "oz": ("oz", "ounce", "ounces"),
    "box": ("box", "boxes", "bx"),
    "case": ("case", "cases", "cs"),
    "pack": ("pack", "packs", "pk"),
}
_LOOKUP = {alias: unit for unit, aliases in ALIASES.items() for alias in aliases}

# (a, b, factor): one a is factor b.
STANDARD = (
    ("dozen", "each", Decimal(12)),
    ("hour", "minute", Decimal(60)),
    ("kg", "g", Decimal(1000)),
    ("lb", "kg", Decimal("0.45359237")),  # exact, by definition
    ("lb", "oz", Decimal(16)),
)


def normalize_unit(text: str) -> str:
    """The canonical name of a unit, or the unit cleaned up if it is not in the table."""
    unit = " ".join(str(text).strip().lower().split()).rstrip(".")
    for prefix in ("per ", "/"):
        if unit.startswith(prefix):
            unit = unit[len(prefix):].strip()
    if not unit:
        raise ValueError("unit is empty")
    if unit in _LOOKUP:
        return _LOOKUP[unit]
    if unit.endswith("s") and unit[:-1] in _LOOKUP:
        return _LOOKUP[unit[:-1]]
    return unit


def conversion_factor(
    from_unit: str, to_unit: str, pack_sizes: Iterable[tuple[str, Decimal, str]] = ()
) -> Decimal | None:
    """How many to_unit make one from_unit, or None if there is no conversion path.

    pack_sizes are (pack unit, quantity, of unit) triples: ("box", 10, "each") means 1 box = 10 each.
    """
    start, goal = normalize_unit(from_unit), normalize_unit(to_unit)
    if start == goal:
        return Decimal(1)

    graph: dict[str, list[tuple[str, Decimal]]] = {}
    edges = list(STANDARD) + [(normalize_unit(a), normalize_unit(b), Decimal(f)) for a, f, b in pack_sizes]
    for a, b, factor in edges:
        graph.setdefault(a, []).append((b, factor))
        graph.setdefault(b, []).append((a, 1 / factor))

    seen = {start}
    queue = deque([(start, Decimal(1))])
    while queue:
        unit, factor = queue.popleft()
        for neighbour, step in graph.get(unit, ()):
            if neighbour == goal:
                return factor * step
            if neighbour not in seen:
                seen.add(neighbour)
                queue.append((neighbour, factor * step))
    return None
