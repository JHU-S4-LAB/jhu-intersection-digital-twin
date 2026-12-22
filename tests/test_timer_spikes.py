import numpy as np

from twin.calibration.signal_settings import timer_spikes


def test_two_timers_and_a_spread_of_gap_outs():
    rng = np.random.default_rng(0)
    g = np.concatenate([rng.uniform(10.5, 19.4, 700), np.full(150, 20.0), np.full(40, 30.0), np.full(110, 10.0)])
    s = [x for x, _ in timer_spikes(g)]
    assert s == [10.0, 20.0, 30.0]


def test_a_smooth_distribution_has_no_spike():
    rng = np.random.default_rng(1)
    assert timer_spikes(rng.uniform(5, 40, 5000)) == []


def test_counted_services_reads_the_later_green_of_a_pair_that_ends_together():
    import pandas as pd

    from twin.calibration import signal_settings as SS
    h = 7 * 3600
    g = pd.DataFrame([
        # both start together and end together after 34 s: a service
        {"phase": "4", "start": h + 0.0, "green": 34.0}, {"phase": "8", "start": h + 0.0, "green": 34.0},
        # 8 started 14.5 s earlier, 4 lasts 34 s: a service, 8 shows 48.5 s
        {"phase": "8", "start": h + 100.0, "green": 48.5}, {"phase": "4", "start": h + 114.5, "green": 34.0},
        # 4 started 14.5 s earlier and lasts 34 s, 8 lasts 19.5 s: hidden from the count
        {"phase": "4", "start": h + 200.0, "green": 34.0}, {"phase": "8", "start": h + 214.5, "green": 19.5},
        # a vehicle green, both 20 s
        {"phase": "4", "start": h + 300.0, "green": 20.0}, {"phase": "8", "start": h + 300.0, "green": 20.0},
        # 4 alone
        {"phase": "4", "start": h + 400.0, "green": 34.0},
    ])
    p = SS.paired_services(g, ("4", "8"))
    assert len(p) == 4 and list(p["later"]) == [34.0, 34.0, 19.5, 20.0]
    assert SS.counted_services(g, ("4", "8"), 34.0) == 2
