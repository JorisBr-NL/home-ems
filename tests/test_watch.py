"""Tests for watching tado (v0.10.10)."""
from __future__ import annotations

import importlib.util
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

_SPEC = importlib.util.spec_from_file_location(
    "home_ems_watch", Path(__file__).parents[1] / "custom_components" / "home_ems" / "watch.py")
watch = importlib.util.module_from_spec(_SPEC)
sys.modules["home_ems_watch"] = watch
_SPEC.loader.exec_module(watch)

T0 = datetime(2026, 11, 11, 0, 0, tzinfo=timezone.utc)


def minutes(n: int) -> datetime:
    return T0 + timedelta(minutes=n)


def test_a_flapping_thermostat_gives_one_notice():
    w = watch.OutageWatch()
    events = []
    # away 4 minutes, back 1 minute, again and again (like the night of 10/11 Nov)
    for m in range(0, 120):
        reachable = m % 5 == 4
        events.append(w.update(reachable, minutes(m)))
    assert events.count(watch.RAISE) == 1
    assert watch.CLEAR not in events
    assert w.alert


def test_the_notice_ends_after_thirty_minutes_back():
    w = watch.OutageWatch()
    for m in range(0, 15):
        w.update(False, minutes(m))
    assert w.alert
    assert w.update(True, minutes(15)) is None
    assert w.update(True, minutes(44)) is None
    assert w.update(True, minutes(45)) == watch.CLEAR
    assert not w.alert and w.since is None


def test_a_short_dropout_gives_no_notice_and_no_notice_with_control_off():
    w = watch.OutageWatch()
    for m in range(0, 5):
        assert w.update(False, minutes(m)) is None
    off = watch.OutageWatch()
    assert all(off.update(False, minutes(m), armed=False) is None for m in range(0, 30))


def test_no_heat_while_asking_for_thirty_minutes():
    w = watch.DemandWatch()
    assert w.update(True, False, minutes(0)) is None
    assert w.update(True, False, minutes(29)) is None
    assert w.update(True, False, minutes(30)) == watch.RAISE
    assert w.update(True, False, minutes(31)) is None           # only once
    assert w.update(True, True, minutes(40)) == watch.CLEAR     # the heat pump runs


def test_no_notice_when_not_asking_or_running():
    w = watch.DemandWatch()
    for m in range(0, 60):
        assert w.update(False, False, minutes(m)) is None
    for m in range(0, 60):
        assert w.update(True, True, minutes(m)) is None


def test_a_missing_sensor_is_reported_once_after_half_an_hour_and_ends_by_itself():
    w = watch.SensorWatch()
    bad = {"sensor.a": None, "sensor.b": watch.MISSING}
    changes = [m for m in range(0, 60) if w.update(bad, minutes(m))]
    assert changes == [30]
    assert w.reported == {"sensor.b": watch.MISSING}
    assert w.problems == {"sensor.b": watch.MISSING} and w.since("sensor.b") == minutes(0)
    good = {"sensor.a": None, "sensor.b": None}
    changes = [m for m in range(60, 120) if w.update(good, minutes(m))]
    assert changes == [90] and w.reported == {} and w.problems == {}


def test_a_restart_gives_no_notice_and_a_removed_sensor_is_forgotten():
    w = watch.SensorWatch()
    for m in range(0, 10):          # everything unavailable for ten minutes
        assert not w.update({"sensor.a": watch.UNAVAILABLE}, minutes(m))
    for m in range(10, 60):
        assert not w.update({"sensor.a": None}, minutes(m))
    for m in range(60, 95):
        w.update({"sensor.a": watch.MISSING}, minutes(m))
    assert w.reported
    assert w.update({"sensor.new": None}, minutes(95))      # another sensor was chosen
    assert w.reported == {}


def test_a_sensor_that_comes_and_goes_gives_one_notice_and_slow_ones_wait_longer():
    w = watch.SensorWatch()
    changes = 0
    for m in range(0, 240):
        state = None if m % 5 == 4 else watch.UNAVAILABLE
        changes += w.update({"sensor.a": state, "sensor.pv": state}, minutes(m),
                            {"sensor.pv": timedelta(hours=2)})
        if m == 100:
            assert set(w.reported) == {"sensor.a"}
    assert changes == 2 and set(w.reported) == {"sensor.a", "sensor.pv"}


def test_the_backup_power_takes_over_at_once_and_the_main_one_only_when_steady():
    p = watch.PowerSource()
    assert p.pick([600.0, 400.0], [590.0, 410.0], minutes(0)) == 1000.0
    assert p.pick([None, None], [500.0, 450.0], minutes(1)) == 950.0     # cloud gone
    assert (p.source, p.complete) == (watch.BACKUP, True)
    assert p.pick([600.0, 400.0], [500.0, 450.0], minutes(2)) == 950.0   # back for a moment
    assert p.pick([None, 400.0], [500.0, 450.0], minutes(3)) == 950.0
    for m in range(4, 9):
        assert p.pick([600.0, 400.0], [500.0, 450.0], minutes(m)) == 950.0
    assert p.pick([600.0, 400.0], [500.0, 450.0], minutes(9)) == 1000.0  # five minutes steady
    assert p.source == watch.MAIN


def test_power_without_a_complete_source_is_what_is_known():
    p = watch.PowerSource()
    assert p.pick([600.0, None], [], minutes(0)) == 600.0 and p.complete is False
    assert p.pick([None], [], minutes(1)) is None
    assert p.pick([None, None], [None, 300.0], minutes(2)) == 300.0 and p.complete is False
    # the backup drops out while the main one is back: no waiting
    assert p.pick([None], [300.0], minutes(3)) == 300.0
    assert p.pick([250.0], [None], minutes(4)) == 250.0 and p.source == watch.MAIN


def test_a_battery_that_is_off_on_purpose_may_be_silent():
    both, limit = ["sensor.a", "sensor.b"], ["number.b_limit"]
    assert watch.resting(both, set(), "sensor.a", limit) == set()
    assert watch.resting(both, {"sensor.b"}, "sensor.a", limit) == {"sensor.b", "number.b_limit"}
    # the reserve battery may never go missing unnoticed
    assert watch.resting(both, {"sensor.a"}, "sensor.a", limit) == set()
    # another battery is still in use: its limit is still needed
    three = [*both, "sensor.c"]
    assert watch.resting(three, {"sensor.b"}, "sensor.a", limit) == {"sensor.b"}
    assert watch.resting([], set(), None, limit) == set()


def test_switching_a_battery_off_ends_its_notice():
    w = watch.SensorWatch()
    bad = {"sensor.a": None, "sensor.b": watch.UNAVAILABLE}
    for m in range(0, 40):
        w.update(bad, minutes(m))
    assert w.reported == {"sensor.b": watch.UNAVAILABLE}
    assert w.update({"sensor.a": None}, minutes(41)) is True and w.reported == {}
