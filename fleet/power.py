"""Integrate measured battery-side current over a timestamped trace."""

import csv
import math

FIRST_PACK_MAH = 1000


def number(value, label):
    value = float(value)
    if not math.isfinite(value) or value < 0:
        raise ValueError(f"{label} must be finite and nonnegative")
    return value


def budget(average_ma, capacity_mah=FIRST_PACK_MAH, reserve=0.2):
    """Project runtime at a whole-badge average discharge current."""
    average = number(average_ma, "average current")
    capacity = number(capacity_mah, "capacity")
    fraction = number(reserve, "reserve")
    if not capacity or fraction >= 1:
        raise ValueError("capacity must be positive and reserve must be below 1")
    usable = capacity * (1 - fraction)
    return {"capacity_mah": capacity, "reserve": fraction, "average_ma": average,
            "usable_mah": usable, "projected_hours": usable / average if average else None,
            "nominal_hours_to_empty": capacity / average if average else None,
            "max_average_ma_12h": usable / 12, "max_average_ma_16h": usable / 16}


def integrate(lines, capacity_mah=FIRST_PACK_MAH, reserve=0.2, *, max_gap_s):
    capacity = number(capacity_mah, "capacity")
    reserve = number(reserve, "reserve")
    max_gap = number(max_gap_s, "maximum sample gap")
    if not capacity or reserve >= 1 or not max_gap:
        raise ValueError("capacity and maximum gap must be positive; reserve must be below 1")
    rows = csv.DictReader(lines)
    if rows.fieldnames != ["time_s", "current_ma", "state"]:
        raise ValueError("CSV header must be time_s,current_ma,state")
    states = {}
    checkpoints = {}
    charge = 0
    start = None
    previous = None
    for row in rows:
        if None in row or not all(row.values()):
            raise ValueError(f"invalid trace row {rows.line_num}")
        at = number(row["time_s"], "time")
        current = number(row["current_ma"], "current")
        state = row["state"].strip()
        if not state:
            raise ValueError("state may not be blank")
        if previous:
            prior_at, prior_current, prior_state = previous
            elapsed = at - prior_at
            if not 0 < elapsed <= max_gap:
                raise ValueError(f"timestamp order or sample gap at row {rows.line_num}")
            totals = states.setdefault(prior_state, {"seconds": 0, "mah": 0})
            totals["seconds"] += elapsed
            interval_charge = (prior_current + current) / 2 * elapsed / 3600
            totals["mah"] += interval_charge
            for hours in (12, 16):
                boundary = start + hours * 3600
                if prior_at < boundary <= at:
                    partial = boundary - prior_at
                    boundary_current = prior_current + (current - prior_current) * (partial / elapsed)
                    checkpoints[hours] = charge + (prior_current + boundary_current) / 2 * partial / 3600
            charge += interval_charge
        else:
            start = at
        previous = at, current, state
    if not states:
        raise ValueError("at least two samples required")
    duration = sum(row["seconds"] for row in states.values())
    average = charge * 3600 / duration
    estimate = budget(average, capacity, reserve)
    usable, runtime = estimate["usable_mah"], estimate["projected_hours"]
    return {"seconds": duration, "mah": charge, **estimate,
            "projects_12h": None if runtime is None else runtime >= 12,
            "projects_16h": None if runtime is None else runtime >= 16,
            "measured_12h_with_reserve": checkpoints.get(12, math.inf) <= usable,
            "measured_16h_with_reserve": checkpoints.get(16, math.inf) <= usable,
            "states": states}
