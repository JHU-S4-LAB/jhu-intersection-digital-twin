"""Tests of the method run at any site. Tests that assert facts of the site the package was first built for (its 35
zones, its phase names, its lane table, its crosswalk phases) are skipped when the model file describes another site."""
import os
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[1]
if not os.environ.get("TWIN_SITE") and not (_ROOT / "data").is_dir() and (_ROOT / "sites" / "lottsford").is_dir():
    os.environ["TWIN_SITE"] = "lottsford"       # a repository with several intersections: the tests run on the first one unless TWIN_SITE names another

FIRST_SITE = "OBC-AG-SA-C034936"
OF_THE_FIRST_SITE = {
    "test_table_is_a_distribution_over_legal_lanes", "test_network_contains_only_the_intersection", "test_steering_plans_cover_every_lane_of_every_approach",
    "test_phase_table", "test_zones", "test_every_phase_has_a_name_and_a_passage_time", "test_a_change_touches_only_what_it_names",
    "test_each_crosswalk_crosses_one_leg_and_walks_with_the_right_turn_phase", "test_walk_option_changes_only_the_crosswalk_links", "test_detectors_cover_every_lane_zone",
}


def pytest_collection_modifyitems(config, items):
    from twin import config as C
    if C.SITE_ID == FIRST_SITE:
        return
    skip = pytest.mark.skip(reason="asserts facts of the first site")
    for item in items:
        if item.name in OF_THE_FIRST_SITE:
            item.add_marker(skip)
