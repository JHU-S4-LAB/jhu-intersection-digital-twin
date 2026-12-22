import numpy as np

from twin.metrics.delay import zone_waits


def test_one_user_waits_from_its_arrival():
    c = np.array([0, 0, 1, 1, 1, 1, 1])
    assert zone_waits(c, 0, 6, 0.5) == [2.0]


def test_user_present_at_the_start_is_counted_from_the_start():
    c = np.array([1, 1, 1, 1, 1])
    assert zone_waits(c, 0, 4, 0.5) == [2.0]
    assert zone_waits(c, 2, 4, 0.5) == [1.0]


def test_a_user_that_leaves_in_the_red_is_not_counted():
    c = np.array([0, 1, 1, 1, 0, 0, 0])
    assert zone_waits(c, 0, 6, 0.5) == []


def test_first_in_first_out_when_the_front_user_leaves():
    # first user arrives at step 1, second at step 3, the first leaves at step 5: the second remains
    c = np.array([0, 1, 1, 2, 2, 1, 1, 1])
    assert zone_waits(c, 0, 7, 0.5) == [2.0]


def test_two_users_at_the_green():
    c = np.array([0, 1, 1, 2, 2, 2])
    assert zone_waits(c, 0, 5, 1.0) == [4.0, 2.0]
