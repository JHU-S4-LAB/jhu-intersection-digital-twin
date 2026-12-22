import numpy as np
import pandas as pd

from twin.demand.build import outage_slots


def _entries(per_slot):
    rows = []
    for (h, k), v in per_slot.items():
        for direction in ("EB", "WB"):
            rows.append({"t": pd.Timestamp("2026-06-08") + pd.Timedelta(hours=h, minutes=5 * k), "direction": direction, "entries": v})
    return pd.DataFrame(rows)


def test_an_empty_slot_in_a_busy_hour_is_an_outage():
    e = _entries({(7, k): (0 if k in (3, 4) else 20) for k in range(12)})
    d = outage_slots(e)
    assert d[7].tolist() == [k in (3, 4) for k in range(12)]
    assert not d[8].any()


def test_an_empty_slot_in_a_quiet_hour_is_traffic():
    e = _entries({(2, k): (0 if k == 5 else 2) for k in range(12)})
    assert not outage_slots(e).any()


def test_a_slot_with_no_record_counts_as_empty():
    e = _entries({(7, k): 20 for k in range(12) if k != 0})
    assert outage_slots(e)[7, 0] and outage_slots(e)[7].sum() == 1
