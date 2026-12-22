"""Lane use table, steering plans and the intersection-only network."""
import json

import pytest

from twin import config as C
from twin.demand import build as demand
from twin.demand import lane_use

pytestmark = pytest.mark.skipif(not lane_use.TABLE_JSON.exists(), reason="build the lane use table first")


def test_table_is_a_distribution_over_legal_lanes():
    table = json.load(open(lane_use.TABLE_JSON))
    allowed = lane_use.allowed_pairs()
    for period, by_dir in table["periods"].items():
        for d, by_mov in by_dir.items():
            for mov, shares in by_mov.items():
                assert abs(sum(shares.values()) - 1.0) < 1e-3, (period, d, mov)
                for lane, share in shares.items():
                    if share > 0:
                        assert mov in allowed[d][lane], (period, d, mov, lane)


def test_table_was_not_estimated_from_sealed_days():
    reg = json.load(open(C.DATA_DIR / "validation_register.json"))
    days = set(lane_use.spring_calibration_weekdays())
    for w in reg["sealed_for_testing"]:
        assert w["from"] not in days and w["to"] not in days
    assert "2026-05-06" not in days and "2026-06-10" not in days


def test_network_contains_only_the_intersection():
    spec = demand.spec()
    text = C.NET_FINAL.read_text(encoding="utf-8")
    edge_ids = {line.split('id="')[1].split('"')[0] for line in text.splitlines()
                if line.strip().startswith("<edge id=") and 'function=' not in line}
    assert edge_ids == set(spec["keep_edges"])
    assert len(edge_ids) == 14
    assert text.count("<tlLogic ") == 1


def test_routes_end_at_the_exit_edge():
    spec = demand.spec()
    exits = set(spec["exit_edges"].values())
    for mov, edges in demand.movement_routes().items():
        assert edges[-1] in exits
        assert all(e in spec["keep_edges"] for e in edges)


def test_steering_plans_cover_every_lane_of_every_approach():
    sumolib = pytest.importorskip("sumolib")  # noqa: F841
    from twin.demand.evaluate import lane_plans

    plans = lane_plans(C.NET_FINAL)
    spec = demand.spec()
    assert len(plans) == 16
    for (letter, pos), plan in plans.items():
        chain = spec["route_chains"]["upstream"][letter] + [spec["approach_edges"][letter]]
        assert set(plan) == set(chain)
        assert plan[spec["approach_edges"][letter]] == 4 - pos  # lane 4 = median ... lane 1 = curb (0 is the sidewalk)
