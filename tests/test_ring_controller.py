"""The ring and barrier controller on scripted detector inputs, no simulation."""
from twin.signal.ring_controller import Detector, Phase, RingController

DT = 0.5
GROUPS = [[["1", "2"]], [["3", "4"], ["7", "8"]]]


def controller(rest_in_red=True, delay=0.0):
    lim = {"1": (10, 30), "2": (10, 20), "3": (5, 10), "7": (5, 10), "4": (7, 34), "8": (7, 34)}
    phases = {lab: Phase(lab, lo, hi, passage=2.0, yellow=4.0, red=2.0, detectors=[Detector(f"d{lab}")], recall=lab in ("1", "2"))
              for lab, (lo, hi) in lim.items()}
    phases["4"].detectors.append(Detector("d4r", call=True, extend=True, delay=delay))
    return RingController("tls", GROUPS, phases, lambda ps: " ".join(f"{k}{v[0]}" for k, v in sorted(ps.items())),
                          together=[["4", "8"]], rest_in_red=rest_in_red)


def run(c, script, seconds):
    """script: {detector id: [(from, to), ...]} seconds during which the detector is occupied. Returns the greens."""
    ids = [d.id for p in c.phases.values() for d in p.detectors]
    states, t = [], 0.0
    while t <= seconds:
        occ = {i: any(a <= t < b for a, b in script.get(i, [])) for i in ids}
        states.append((t, c.advance(t, occ)))
        t += DT
    return c.log, states


def greens_of(log, phase):
    return [(s, g, w) for s, ph, g, w in log if ph == phase]


def test_main_street_alternates_without_side_calls():
    log, _ = run(controller(), {}, 120)
    assert [ph for _, ph, _, _ in log][:4] == ["1", "2", "1", "2"]
    assert all(g == 10 and w == "gap" for _, _, g, w in log)        # no vehicle: every green ends at its minimum
    assert not any(ph in "3478" for _, ph, _, _ in log)


def test_one_through_phase_alone_and_the_other_ring_rests():
    log, states = run(controller(), {"d4": [(5, 45)]}, 80)
    assert [ph for _, ph, _, _ in log][:4] == ["1", "2", "4", "1"]
    s, g, w = greens_of(log, "4")[0]
    assert s == 32 and w == "gap"                                    # 1: 0 to 10, clearance 6, 2: 16 to 26, clearance 6
    assert g == 14.5                                                 # last occupied step 44.5, passage 2 s: ends at 46.5
    assert not any("8" in st or "7" in st or "3" in st for _, st in states)


def test_arrow_ends_and_its_ring_rests_while_the_other_ring_times():
    log, states = run(controller(), {"d3": [(5, 33)], "d8": [(5, 50)]}, 80)
    a, t8 = greens_of(log, "3")[0], greens_of(log, "8")[0]
    assert a[0] == 32 and t8[0] == 32
    assert a[1] == 5 and a[2] == "gap"                                # the minimum: its detector is empty after 33
    assert t8[1] == 19.5                                             # last occupied step 49.5, passage 2 s: ends at 51.5
    assert not greens_of(log, "4")
    at = {t: st for t, st in states}
    assert at[45.0] == "8g"                                          # the arrow's ring rests in red


def test_holding_the_arrow_until_the_barrier_when_rest_in_red_is_off():
    log, _ = run(controller(rest_in_red=False), {"d3": [(5, 33)], "d8": [(5, 50)]}, 80)
    assert greens_of(log, "3")[0][1] == 19.5 and greens_of(log, "8")[0][1] == 19.5


def test_through_phases_end_together_and_either_extends_both():
    log, _ = run(controller(), {"d4": [(5, 40)], "d8": [(5, 50)]}, 90)
    a, b = greens_of(log, "4")[0], greens_of(log, "8")[0]
    assert a[0] == b[0] == 32 and a[1] == b[1] == 19.5
    # the first is empty from 40, a vehicle arrives on it at 51 before the second has gapped out at 52: both go on
    log, _ = run(controller(), {"d4": [(5, 40), (51, 56)], "d8": [(5, 50)]}, 90)
    a, b = greens_of(log, "4")[0], greens_of(log, "8")[0]
    assert a[1] == b[1] == 25.5


def test_without_simultaneous_gap_out_a_gapped_phase_no_longer_extends_the_pair():
    c = controller()
    c.simultaneous_gap = False
    # the first is empty from 40 and gaps out at 42, a vehicle arrives on it at 51: the pair still ends when the second gaps out at 52
    log, _ = run(c, {"d4": [(5, 40), (51, 56)], "d8": [(5, 50)]}, 90)
    a, b = greens_of(log, "4")[0], greens_of(log, "8")[0]
    assert a[0] == b[0] == 32 and a[1] == b[1] == 19.5


def test_a_resting_ring_starts_a_later_phase_called_before_the_barrier():
    log, _ = run(controller(), {"d8": [(5, 60)], "d4": [(40, 48)]}, 100)
    a, b = greens_of(log, "4")[0], greens_of(log, "8")[0]
    assert b[0] == 32 and a[0] == 40
    assert a[0] + a[1] == b[0] + b[1]                                 # they end together


def test_detector_delay_runs_only_before_the_green():
    log, _ = run(controller(delay=10.0), {"d4r": [(20, 26)]}, 80)    # six seconds on the right-only lane: no call
    assert not greens_of(log, "4")
    log, _ = run(controller(delay=10.0), {"d4r": [(14, 40)]}, 80)    # twelve seconds before the barrier at 26: a call
    s, g, w = greens_of(log, "4")[0]
    assert s == 32 and g == 9.5                                      # and during the green it extends without delay


def test_maximum_green():
    log, _ = run(controller(), {"d3": [(5, 200)]}, 60)
    assert greens_of(log, "3")[0][1:] == (10, "max")


def test_maximum_recall_runs_every_phase_to_its_maximum_and_the_pair_ends_together():
    c = controller()
    for lab in ("1", "2", "4", "8"):
        c.phases[lab].max_recall = True
    log, _ = run(c, {"d3": [(50, 75)]}, 260)        # one call of the arrow, no vehicle anywhere else
    assert [g for _, ph, g, _ in log if ph == "1"][:2] == [30, 30]
    assert [g for _, ph, g, _ in log if ph == "2"][:2] == [20, 20]
    first4, first8 = greens_of(log, "4")[0], greens_of(log, "8")[0]
    arrow = greens_of(log, "3")[0]
    assert arrow[1] == 10 and first4[1] == 34 and first4[2] == "max"       # the arrow's detector is occupied until 75, so it runs to its maximum
    assert first8[0] == arrow[0] and first8[0] + first8[1] == first4[0] + first4[1]      # the through phase without an arrow starts early and waits
    assert first8[1] == 34 + 10 + 4 + 2


def ped_controller(calls):
    lim = {"1": (10, 30), "2": (10, 20), "3": (5, 10), "7": (5, 10), "4": (5, 20), "8": (5, 20)}
    ped = {"2": 30.0, "4": 34.0, "8": 34.0}
    phases = {lab: Phase(lab, lo, hi, passage=2.0, yellow=4.0, red=2.0, detectors=[Detector(f"d{lab}")], recall=lab in ("1", "2"), ped_time=ped.get(lab, 0.0))
              for lab, (lo, hi) in lim.items()}
    return RingController("tls", GROUPS, phases, lambda ps: " ".join(f"{k}{v[0]}" for k, v in sorted(ps.items())), together=[["4", "8"]], rest_in_red=False, ped_calls=calls)


def test_a_pedestrian_call_holds_the_green_for_the_pedestrian_interval():
    log, _ = run(ped_controller({"2": [5.0]}), {}, 120)
    wb = greens_of(log, "2")
    assert wb[0][1] == 30 and wb[0][2] == "ped"                      # no vehicle at all: 30 s instead of the 10 s minimum
    assert wb[1][1] == 10 and wb[1][2] == "gap"                      # the call was served once


def test_a_pedestrian_call_alone_brings_up_its_phase_and_the_vehicle_maximum_does_not_cut_it():
    log, _ = run(ped_controller({"4": [5.0]}), {"d4": [(20, 200)]}, 150)
    s, g, w = greens_of(log, "4")[0]
    assert g == 34 and w == "ped"                                     # vehicles until the end: 34 s, the vehicle maximum of 20 s does not end it
    later = greens_of(log, "4")[1]
    assert later[1] == 20 and later[2] == "max"                       # the next green has no pedestrian: the vehicle maximum


def test_a_call_during_its_own_green_waits_for_the_next_green():
    log, _ = run(ped_controller({"2": [20.0]}), {}, 120)             # westbound is green from 16 to 26
    wb = greens_of(log, "2")
    assert wb[0][1] == 10 and wb[1][1] == 30


def test_pedestrian_recall_serves_the_interval_in_every_cycle():
    c = ped_controller({})
    c.ped_recall = {"2", "4"}
    log, _ = run(c, {}, 400)
    assert all(g == 30 and w == "ped" for _, g, w in greens_of(log, "2"))
    assert len(greens_of(log, "4")) >= 3 and all(g == 34 and w == "ped" for _, g, w in greens_of(log, "4"))    # called with no vehicle, 34 s each time

def test_a_stored_call_brings_up_the_arrow_after_the_vehicle_has_left():
    script = {"d3": [(14, 20)]}                                       # a turner stands in the pocket for six seconds, then leaves on a gap
    log, _ = run(controller(), script, 80)
    assert not greens_of(log, "3")                                   # without a stored call the arrow is not served
    c = controller()
    c.phases["3"].lock = True
    log, _ = run(c, script, 80)
    assert len(greens_of(log, "3")) == 1                             # with a stored call it is served once, to an empty pocket
