"""The gap entry rule and its geometry, no simulation."""
from twin.signal.gap_entry import _crossing, accepts


def test_crossing_distances_along_both_paths():
    a = [(0, 0), (10, 0), (10, 10)]
    b = [(5, -5), (5, 5)]
    assert _crossing(a, b) == (5.0, 5.0)
    assert _crossing(a, [(20, 0), (30, 0)]) is None
    assert _crossing(a, [(0, 5), (20, 5)]) == (15.0, 10.0)


def test_follows_an_oncoming_vehicle_into_a_gap_of_the_critical_size():
    # the turner would be at the conflict point at 10.0. One oncoming vehicle is there at 8.5, the next at 13.0: a 4.5 s gap
    assert accepts([(8.5, 10.0), (13.0, 10.0)], critical=4.5, lag=1.5)
    assert not accepts([(8.5, 10.0), (12.9, 10.0)], critical=4.5, lag=1.5)       # the gap is 4.4 s
    assert not accepts([(8.6, 10.0), (13.5, 10.0)], critical=4.5, lag=1.5)       # it would cross 1.4 s behind the first


def test_waits_for_sumo_when_there_is_no_vehicle_to_follow():
    assert not accepts([], 4.5, 1.5)
    assert not accepts([(20.0, 10.0)], 4.5, 1.5)


def test_every_oncoming_lane_has_to_pass():
    assert accepts([(8.0, 10.0), (8.2, 9.8), (14.0, 10.0)], 4.5, 1.5)
    assert not accepts([(8.0, 10.0), (9.0, 9.8), (14.0, 10.0)], 4.5, 1.5)       # 0.8 s behind the vehicle in the second lane


def test_never_follows_a_vehicle_standing_in_a_queue():
    assert not accepts([(8.5, 10.0), (float("nan"), 10.0), (20.0, 10.0)], 4.5, 1.5)


def test_a_rolling_turner_follows_through_ahead_of_a_queue_that_is_only_starting():
    from twin.signal.gap_entry import follows
    assert follows([(8.0, 4.0)], margin=2.5, lag=2.0)           # the oncoming vehicle is there 4 s after the turner
    assert not follows([(5.0, 4.0)], margin=2.5, lag=2.0)       # only 1 s after: too close
    assert follows([(5.0, 4.0)], margin=0.0, lag=2.0)           # with no margin the turner goes and the oncoming vehicle waits
    assert follows([(3.0, 4.0)], margin=-1.5, lag=1.0) and not follows([(3.5, 4.0)], margin=-1.5, lag=1.0)     # behind one that is first: the lag


def test_a_rolling_turner_needs_no_one_to_cross_behind_but_never_guesses_an_unknown_arrival():
    from twin.signal.gap_entry import follows
    assert follows([], margin=2.5, lag=2.0)
    assert not follows([(float("nan"), 4.0)], margin=2.5, lag=2.0)
