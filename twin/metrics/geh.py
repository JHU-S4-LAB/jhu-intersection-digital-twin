"""GEH statistic and the movement x hour comparison helper.

GEH(M, C) = sqrt(2 (M - C)^2 / (M + C)) for hourly volumes M (modelled) and C (counted).
The base model bar (CONTEXT.md section 6): GEH < 5 on all twelve turning movements for every hour
06:00 to 20:00 on the representative weekday. The FHWA rule of thumb is GEH < 5 on 85% of links.
"""
from __future__ import annotations

import numpy as np
import pandas as pd


def geh(modelled, counted):
    """Element wise GEH. Both inputs are hourly volumes; returns 0 where both are zero."""
    m = np.asarray(modelled, dtype=float)
    c = np.asarray(counted, dtype=float)
    denom = m + c
    with np.errstate(divide="ignore", invalid="ignore"):
        out = np.sqrt(2.0 * (m - c) ** 2 / denom)
    out = np.where(denom == 0, 0.0, out)
    return out if out.ndim else float(out)


def compare_by_movement_hour(
    modelled: pd.DataFrame,
    counted: pd.DataFrame,
    threshold: float = 5.0,
    hours: range | list[int] | None = None,
) -> pd.DataFrame:
    """Compare two tables indexed by hour with one column per movement.

    Returns a long table with columns hour, movement, modelled, counted, geh, pass.
    Only hours and movements present in both tables are compared; `hours` restricts further
    (e.g. range(6, 20) for the 06:00 to 20:00 bar).
    """
    common_cols = [c for c in counted.columns if c in modelled.columns]
    idx = counted.index.intersection(modelled.index)
    if hours is not None:
        idx = [h for h in idx if h in set(hours)]
    rows = []
    for h in idx:
        for mv in common_cols:
            m = float(modelled.at[h, mv])
            c = float(counted.at[h, mv])
            g = float(geh(m, c))
            rows.append({"hour": h, "movement": mv, "modelled": m, "counted": c, "geh": g, "pass": g < threshold})
    return pd.DataFrame(rows)


def geh_pass_share(comparison: pd.DataFrame) -> float:
    """Share of (hour, movement) cells with GEH below the threshold used to build the comparison."""
    if comparison.empty:
        return float("nan")
    return float(comparison["pass"].mean())


def summarize_by_movement(comparison: pd.DataFrame) -> pd.DataFrame:
    """Per movement: max GEH, mean GEH, share passing, total modelled and counted."""
    g = comparison.groupby("movement")
    return pd.DataFrame(
        {
            "geh_max": g["geh"].max(),
            "geh_mean": g["geh"].mean(),
            "pass_share": g["pass"].mean(),
            "modelled_total": g["modelled"].sum(),
            "counted_total": g["counted"].sum(),
        }
    )
