"""Tests for the advice to switch a battery off for the winter and on again (v0.14.1)."""
from __future__ import annotations

import importlib.util
import math
import sys
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace

_SPEC = importlib.util.spec_from_file_location(
    "home_ems_battery_season",
    Path(__file__).parents[1] / "custom_components" / "home_ems" / "battery_season.py")
bs = importlib.util.module_from_spec(_SPEC)
sys.modules["home_ems_battery_season"] = bs
_SPEC.loader.exec_module(bs)

B = "sensor.battery_b"


def usage(export=0.0, bat_in=0.0, pv=20.0, imported=10.0):
    return SimpleNamespace(export_kwh=export, bat_in_kwh=bat_in, pv_kwh=pv, import_kwh=imported)


def last_days(today, n, **values):
    return {today - timedelta(days=i): usage(**values) for i in range(1, n + 1)}


def test_solar_to_store_counts_export_and_solar_in_the_battery():
    today = date(2027, 3, 1)
    assert bs.solar_to_store(last_days(today, 14, export=3, bat_in=4), today) == 7
    # charged from the grid on a dark day: not sun
    assert bs.solar_to_store(last_days(today, 14, bat_in=8, pv=1), today) == 1
    # today is not over yet and does not count
    days = {**last_days(today, 14, export=3), today: usage(export=100)}
    assert bs.solar_to_store(days, today) == 3


def test_no_answer_without_enough_days():
    today = date(2027, 3, 1)
    assert bs.solar_to_store(last_days(today, 9, export=3), today) is None
    assert bs.solar_to_store(last_days(today, 10, export=3), today) == 3
    dead_meter = last_days(today, 14, export=0, imported=0)
    assert bs.solar_to_store(dead_meter, today) is None


def test_two_advices_a_year_when_they_are_followed():
    a, on, given = bs.SeasonAdvice(), True, []
    day = date(2027, 1, 1)
    while day < date(2030, 1, 1):
        # sun over the year, with sunny and dark spells of about a week on top
        year = 10 - 10 * math.cos(2 * math.pi * (day.timetuple().tm_yday + 10) / 365)
        surplus = max(0.0, year + 2.5 * math.sin(day.toordinal() / 2))
        for advice in a.update({B: on}, surplus, day).values():
            given.append((day.year, advice))
            on = advice == bs.TURN_ON
        day += timedelta(days=1)
    assert given[0] == (2027, bs.TURN_OFF)          # it starts in winter with the battery on
    assert given[1:] == [(2027, bs.TURN_ON), (2027, bs.TURN_OFF), (2028, bs.TURN_ON),
                         (2028, bs.TURN_OFF), (2029, bs.TURN_ON), (2029, bs.TURN_OFF)]


def test_an_advice_is_given_once_and_ends_when_followed_or_out_of_season():
    a = bs.SeasonAdvice()
    assert a.update({B: True}, 2.0, date(2027, 11, 20)) == {B: bs.TURN_OFF}
    assert a.update({B: True}, 2.0, date(2027, 11, 21)) == {}
    assert a.update({B: True}, 4.0, date(2027, 11, 22)) == {} and a.state == bs.TURN_OFF
    # a restart: still given, not reported again
    a = bs.SeasonAdvice.from_dict(a.to_dict())
    assert a.update({B: True}, 2.0, date(2027, 11, 23)) == {} and a.state == bs.TURN_OFF
    a.settle({B: False}, date(2027, 11, 24))
    assert a.state == bs.FINE
    # not followed: it ends with the season
    a = bs.SeasonAdvice(given={B: bs.TURN_OFF})
    assert a.update({B: True}, 2.0, date(2028, 2, 1)) == {} and a.state == bs.FINE


def test_no_advice_out_of_season_between_the_levels_or_without_data():
    a = bs.SeasonAdvice()
    assert a.update({B: True}, 1.0, date(2027, 7, 1)) == {}       # a dark week in summer
    assert a.update({B: False}, 9.0, date(2027, 11, 1)) == {}     # a sunny week in autumn
    assert a.update({B: True}, 3.0, date(2027, 11, 1)) == {}
    assert a.update({B: False}, 4.9, date(2027, 3, 1)) == {}
    assert a.update({B: False}, None, date(2027, 3, 1)) == {}
    assert a.update({}, 9.0, date(2027, 3, 1)) == {} and a.state == bs.FINE
    assert bs.SeasonAdvice.from_dict("x").given == {}
