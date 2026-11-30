"""Tests for the energy and cost overview (no Home Assistant needed)."""
from __future__ import annotations

import importlib.util
import sys
from datetime import date, timedelta
from pathlib import Path

import pytest

_PATH = Path(__file__).parents[1] / "custom_components" / "home_ems" / "overview.py"
_SPEC = importlib.util.spec_from_file_location("home_ems_overview", _PATH)
ov = importlib.util.module_from_spec(_SPEC)
sys.modules["home_ems_overview"] = ov
_SPEC.loader.exec_module(ov)

SETTINGS = ov.parse_settings({
    "contracten": [
        {"naam": "vast A", "vanaf": "2025-01-01", "stroom": 0.30, "gas": 1.30, "vast_per_dag": 3.50},
        {"naam": "vast B", "vanaf": "2026-01-20", "stroom": 0.25, "gas": 1.20, "vast_per_dag": 2.50},
        {"naam": "dynamisch", "vanaf": "2027-01-25", "dynamisch": True, "stroom": 0.24,
         "teruglevering": 0.05, "gas": 1.25, "vast_per_dag": 2.6},
    ],
    "voorschotten": [{"vanaf": "2025-01-01", "bedrag": 250}, {"vanaf": "2026-01-01", "bedrag": 150}],
    "laadpaal_vergoeding": [{"vanaf": "2025-11-01", "tot": "2026-06-30", "per_kwh": 0.35}],
    "cashback": {2025: 300},
    "afrekening": {2025: 1500},
})


def flat_days(start: date, end: date, **values) -> dict:
    out, d = {}, start
    while d <= end:
        out[d] = ov.Usage(**values)
        d += timedelta(days=1)
    return out


def test_parse_settings_and_lookups():
    s = SETTINGS
    assert [c.name for c in s.contracts] == ["vast A", "vast B", "dynamisch"]
    assert s.contract(date(2026, 1, 19)).name == "vast A"
    assert s.contract(date(2026, 1, 20)).name == "vast B"
    assert s.contract(date(2024, 12, 31)) is None
    assert s.advance(date(2025, 12, 1)) == 250 and s.advance(date(2026, 1, 1)) == 150
    assert s.ev_refund(date(2026, 6, 30)) == 0.35 and s.ev_refund(date(2026, 7, 1)) == 0.0
    with pytest.raises(ValueError):
        ov.parse_settings({"contracten": [{"stroom": 1}]})


def test_derived_usage():
    # total use = import + solar - export; own use = share of the solar used in the house
    u = ov.Usage(import_kwh=5000, export_kwh=4000, pv_kwh=6000, hp_kwh=1500, ev_kwh=300)
    assert u.total_kwh == 7000
    assert u.general_kwh == 7000 - 1500 - 300
    row = ov.MonthRow(date(2025, 1, 1), "actual", u, ov.Costs(), 0).as_dict()
    assert row["own_use_pct"] == 33


def test_day_costs_net_metering_then_separate_prices():
    s = SETTINGS
    # under net metering export earns the purchase price, also below zero
    c = ov.day_costs(date(2026, 6, 1), ov.Usage(import_kwh=5, export_kwh=15, gas_m3=1), s)
    assert c.power == pytest.approx(-10 * 0.25)
    assert c.gas == pytest.approx(1.20) and c.fixed == pytest.approx(2.50)
    # January 2027: fixed contract without net metering, export earns its export price (0 here)
    c = ov.day_costs(date(2027, 1, 5), ov.Usage(import_kwh=10, export_kwh=2), s)
    assert c.power == pytest.approx(10 * 0.25)
    # dynamic contract: actual cost statistics win over the expected prices
    c = ov.day_costs(date(2027, 2, 1), ov.Usage(import_kwh=10, export_kwh=4, import_cost=2.0,
                                                export_revenue=0.3), s)
    assert c.power == pytest.approx(1.7)
    c = ov.day_costs(date(2027, 2, 1), ov.Usage(import_kwh=10, export_kwh=4), s)
    assert c.power == pytest.approx(10 * 0.24 - 4 * 0.05)
    # wallbox refund
    assert ov.day_costs(date(2025, 12, 5), ov.Usage(ev_kwh=10), s).ev_refund == pytest.approx(-3.5)


def _history():
    """Two years with a heat pump that uses more when it is colder, and summer solar."""
    days = {}
    d = date(2025, 1, 1)
    while d < date(2026, 11, 1):
        temp = ov.NORMAL_TEMP[d.month - 1]
        hdd = max(0.0, 18 - temp)
        pv = 30 * ov.NORMAL_PV[d.month - 1]
        days[d] = ov.Usage(import_kwh=12 + 0.8 * hdd - 0.4 * pv, export_kwh=0.6 * pv, pv_kwh=pv,
                           gas_m3=0.5 + 0.05 * hdd, hp_kwh=0.8 * hdd, ev_kwh=0.0,
                           temp_sum=temp, temp_days=1)
        d += timedelta(days=1)
    return days


def test_forecaster_learns_heat_pump_and_gas_from_degree_days():
    months = ov.by_month(_history())
    f = ov.Forecaster.learn(months)
    assert f.hp_fit[1] == pytest.approx(0.8, rel=0.01)
    assert f.gas_fit[1] == pytest.approx(0.05, rel=0.01)
    dec = f.predict(date(2026, 12, 1))
    assert dec.hp_kwh == pytest.approx(0.8 * (18 - 4.2) * 31, rel=0.02)
    assert dec.gas_m3 == pytest.approx((0.5 + 0.05 * (18 - 4.2)) * 31, rel=0.02)
    # the yearly solar yield is learned from the months with data
    year = sum(30 * ov.NORMAL_PV[m - 1] * ov.month_days(date(2025, m, 1)) for m in range(1, 13))
    assert f.pv_year == pytest.approx(year, rel=0.03)
    # self-use share of solar from the same month earlier: 40%
    assert dec.export_kwh == pytest.approx(0.6 * dec.pv_kwh, rel=0.02)


def test_build_overview_actual_running_and_forecast_months():
    days = _history()
    today = date(2026, 10, 30)
    days = {d: u for d, u in days.items() if d < today}
    years = ov.build_overview(days, today, SETTINGS)
    assert [y.year for y in years] == [2025, 2026]
    y25, y26 = years
    # settlement years follow the contracts: 1 Jan 2025 - 19 Jan 2026 and 20 Jan 2026 - 24 Jan 2027
    assert (y25.start, y25.end) == (date(2025, 1, 1), date(2026, 1, 19))
    assert (y26.start, y26.end) == (date(2026, 1, 20), date(2027, 1, 24))
    assert y25.complete and len(y25.rows) == 13 and y25.rows[-1].as_dict()["days"] == "1-19"
    statuses = [r.status for r in y26.rows]
    assert statuses[:9] == ["actual"] * 9 and statuses[9] == "running" and statuses[10:] == ["forecast"] * 3
    assert y26.rows[0].as_dict()["days"] == "20-31" and y26.rows[-1].as_dict()["days"] == "1-24"
    # January 2026 is split, but its advance is counted once (in the row with its last day)
    assert y25.rows[-1].advance == 0 and y26.rows[0].advance == 150
    # running month: 29 actual days plus 2 forecast days
    oct_row = y26.rows[9]
    assert oct_row.month == date(2026, 10, 1)
    assert oct_row.usage.temp_days == 31
    d = y25.as_dict()
    assert d["cashback"] == 300 and d["settlement"] == 1500
    # cashback and wallbox refund are paid apart: not on the bill, only in the net costs
    assert d["costs"] == pytest.approx(sum(r.costs.total for r in y25.rows), abs=0.01)
    assert d["months"][-1]["cum_advance"] == 12 * 250
    assert d["expected_settlement"] == pytest.approx(d["costs"] - d["advances"], abs=0.01)
    assert d["net_costs"] == pytest.approx(d["costs"] - 300 + d["ev_refund"], abs=0.01)


def test_net_export_surplus_of_a_year_earns_the_export_price():
    s = ov.parse_settings({"contracten": [{"vanaf": "2026-01-01", "stroom": 0.25,
                                           "teruglevering": 0.10}]})
    # 2026: every day 1 kWh import and 2 kWh export -> 365 kWh net surplus
    days = flat_days(date(2026, 1, 1), date(2026, 12, 31), import_kwh=1, export_kwh=2)
    year = ov.build_overview(days, date(2027, 1, 1), s)[0]
    assert year.as_dict()["costs"] == pytest.approx(-365 * 0.10, abs=0.05)
    # with net import nothing changes
    days = flat_days(date(2026, 1, 1), date(2026, 12, 31), import_kwh=2, export_kwh=1)
    year = ov.build_overview(days, date(2027, 1, 1), s)[0]
    assert year.as_dict()["costs"] == pytest.approx(365 * 0.25, abs=0.05)


def test_export_csv_follows_workbook_columns():
    years = ov.build_overview(_history(), date(2026, 10, 30), SETTINGS)
    lines = ov.export_csv(years).splitlines()
    head = lines[0].split(";")
    assert head[:5] == ["Maand", "Dagen", "Status", "Buitentemp gem °C", "Gas m³"]
    assert head[21:24] == ["Cum voorschot €", "Vergoeding laadpaal €/kWh", "Retour laadpaal € (apart)"]
    rows = [line.split(";") for line in lines[1:]]
    # all settlement years in one file, oldest first; months split by a contract change
    assert rows[0][0] == "jan 2025" and rows[0][1] == "31" and rows[0][2] == "werkelijk"
    split = [r for r in rows if r[0].startswith("jan 2026")]
    assert [r[0] for r in split] == ["jan 2026 (1-19)", "jan 2026 (20-31)"]
    assert [r[1] for r in split] == ["19", "12"]
    assert split[1][head.index("Cum totaal €")] == split[1][head.index("Totaal €")]  # new year restarts
    last = rows[-1]
    assert last[2] == "verwachting" and "," in last[head.index("Totaal €")]
    assert last[head.index("Saldering (ja/nee)")] in ("ja", "nee")
    assert rows[0][head.index("Eigen verbruik %")].endswith("%")
    assert ov.years_csv(years).splitlines()[1].startswith("2025;2025-01-01;2026-01-19;vast A;ja;")


def test_export_csv_marks_months_after_net_metering():
    s = ov.parse_settings({"contracten": [{"naam": "A", "vanaf": "2026-01-01", "stroom": 0.25,
                                           "teruglevering": 0.10}]})
    days = flat_days(date(2026, 11, 1), date(2027, 1, 31), import_kwh=1, export_kwh=0)
    rows = [r.split(";") for r in ov.export_csv(ov.build_overview(days, date(2027, 2, 1), s)).splitlines()[1:]]
    saldering = {r[0]: r[14] for r in rows}
    assert saldering["dec 2026"] == "ja" and saldering["jan 2027"] == "nee"


def test_clean_daily_drops_glitches_and_negative_days():
    values = {date(2026, 4, d): 15.0 for d in range(1, 29)}
    values[date(2026, 4, 10)] = 65535.0   # inverter reported a wrong total for a moment
    values[date(2026, 4, 11)] = -3.0      # meter went back
    clean, dropped = ov.clean_daily(values)
    assert [d for d, _ in dropped] == [date(2026, 4, 10), date(2026, 4, 11)]
    # glitch days are repaired with the days around them, so the month total stays right
    assert len(clean) == 28 and clean[date(2026, 4, 10)] == 15.0 and clean[date(2026, 4, 11)] == 15.0
    # a busy day well within the limit stays (EV charging)
    values = {date(2026, 4, d): 10.0 for d in range(1, 29)} | {date(2026, 4, 5): 75.0}
    assert ov.clean_daily(values)[1] == []


def test_manual_months_replace_statistics_and_feed_the_forecast():
    s = ov.parse_settings({
        "contracten": [{"vanaf": "2025-01-01", "stroom": 0.30, "gas": 1.30, "vast_per_dag": 3.50}],
        "handmatig": {"2025-02": {"gas": 100, "opwek": 200, "teruglevering": 150, "afname": 500,
                                  "warmtepomp": 250, "laadpaal": 0, "temp": 4.0}},
    })
    feb = s.manual[(date(2025, 2, 1), date(2025, 2, 28))]
    assert feb.import_kwh == 500 and feb.mean_temp == pytest.approx(4.0)
    stats = flat_days(date(2025, 2, 1), date(2025, 2, 28), import_kwh=999)
    days = ov.apply_manual(stats, s.manual)
    month = ov.by_month(days)[date(2025, 2, 1)]
    assert month.import_kwh == pytest.approx(500) and month.hp_kwh == pytest.approx(250)
    assert month.mean_temp == pytest.approx(4.0) and month.temp_days == 28
    row = ov.build_overview(days, date(2025, 3, 1), s)[0].as_dict()["months"][0]
    assert row["gas_cost"] == pytest.approx(100 * 1.30, abs=0.01)
    assert row["power_cost"] == pytest.approx((500 - 150) * 0.30, abs=0.01)


def test_settlement_years_follow_contracts_and_anniversaries():
    s = ov.parse_settings({"contracten": [
        {"vanaf": "2025-01-01"}, {"vanaf": "2026-01-20"}, {"vanaf": "2027-01-25", "naam": "dynamisch"}]})
    years = ov.settlement_years(s, date(2028, 3, 1))
    assert years[0][:2] == (date(2025, 1, 1), date(2026, 1, 19))      # 19 days longer: no stub year
    assert years[1][:2] == (date(2026, 1, 20), date(2027, 1, 24))
    assert years[2] == (date(2027, 1, 25), date(2028, 1, 24), "dynamisch")
    assert years[3][:2] == (date(2028, 1, 25), date(2029, 1, 24))
    assert len(years) == 4


def test_manual_period_inside_a_month():
    s = ov.parse_settings({"handmatig": {"2026-01-01/2026-01-12": {"afname": 600, "temp": 1.0},
                                         "2026-01-13/2026-01-31": {"afname": 950, "temp": 3.0}}})
    days = ov.apply_manual({}, s.manual)
    assert days[date(2026, 1, 12)].import_kwh == pytest.approx(600 / 12)
    assert days[date(2026, 1, 13)].import_kwh == pytest.approx(950 / 19)
    jan = ov.by_month(days)[date(2026, 1, 1)]
    assert jan.import_kwh == pytest.approx(1550) and jan.temp_days == 31
    with pytest.raises(ValueError):
        ov.parse_settings({"handmatig": {"2026-01-13/2026-01-01": {}}})


def test_forecast_learns_only_from_the_last_twelve_months():
    # gas use halved a year ago: the forecast must follow the new level
    days = {}
    d = date(2024, 1, 1)
    while d < date(2026, 11, 1):
        temp = ov.NORMAL_TEMP[d.month - 1]
        gas = 1.4 if d < date(2025, 10, 1) else 0.7
        days[d] = ov.Usage(gas_m3=gas, hp_kwh=0.8 * max(0, 18 - temp), temp_sum=temp, temp_days=1)
        d += timedelta(days=1)
    f = ov.Forecaster.learn(ov.by_month(days))
    assert f.predict(date(2026, 11, 1)).gas_m3 == pytest.approx(0.7 * 30, rel=0.05)


def test_forecast_uses_own_solar_month_and_last_wallbox_month():
    months = {
        date(2025, 1, 1): ov.Usage(pv_kwh=50, ev_kwh=0),
        date(2026, 1, 1): ov.Usage(pv_kwh=150, ev_kwh=200),
        date(2026, 8, 1): ov.Usage(pv_kwh=900, ev_kwh=250),
        date(2026, 9, 1): ov.Usage(pv_kwh=600, ev_kwh=40),
    }
    f = ov.Forecaster.learn(months)
    jan = f.predict(date(2027, 1, 1))
    assert jan.pv_kwh == pytest.approx((50 + 150) / 2)
    assert jan.ev_kwh == 40


def test_learn_from_date_uses_a_plain_mean_until_enough_months():
    s = ov.parse_settings({"leren_vanaf": {"gas": "2026-08-01"}})
    assert s.learn_from == {"gas": date(2026, 8, 1)}
    days = {}
    d = date(2025, 3, 1)
    while d < date(2026, 11, 1):
        temp = ov.NORMAL_TEMP[d.month - 1]
        gas = 0.7 if d >= date(2026, 8, 1) else 1.5   # different use before August
        days[d] = ov.Usage(gas_m3=gas, hp_kwh=0.8 * max(0, 18 - temp), temp_sum=temp, temp_days=1)
        d += timedelta(days=1)
    f = ov.Forecaster.learn(ov.by_month(days), s.learn_from)
    assert f.gas_fit is None and f.hp_fit is not None
    assert f.predict(date(2026, 12, 1)).gas_m3 == pytest.approx(0.7 * 31)
    with pytest.raises(ValueError):
        ov.parse_settings({"leren_vanaf": {"water": "2026-08-01"}})


def test_wallbox_refund_is_outside_the_costs_and_discount_lowers_fixed_costs():
    s = ov.parse_settings({
        "contracten": [{"vanaf": "2027-02-01", "dynamisch": True, "vast_per_dag": 0.70,
                        "korting_per_maand": 10}],
        "laadpaal_vergoeding": [{"vanaf": "2027-01-01", "tot": "2027-03-31", "per_kwh": 0.35}],
    })
    c = ov.day_costs(date(2027, 2, 1), ov.Usage(ev_kwh=10), s)
    assert c.ev_refund == pytest.approx(-3.5)
    assert c.total == pytest.approx(0.70 - 10 * 12 / 365)   # refund not in the total
    days = flat_days(date(2027, 2, 1), date(2027, 3, 31), ev_kwh=10)
    y = ov.build_overview(days, date(2027, 4, 1), s)[0].as_dict()
    assert y["ev_refund"] == pytest.approx(-3.5 * 59, abs=0.01)
    assert y["costs"] == pytest.approx(sum(m["total"] for m in y["months"]), abs=0.05)


def test_calendar_years_for_a_contract():
    s = ov.parse_settings({"contracten": [
        {"vanaf": "2025-01-01"},
        {"vanaf": "2027-01-25", "naam": "maandfactuur", "jaren": "kalender"}]})
    years = ov.settlement_years(s, date(2028, 6, 1))
    assert [y[:2] for y in years] == [
        (date(2025, 1, 1), date(2025, 12, 31)),
        (date(2026, 1, 1), date(2027, 1, 24)),       # 24 days left: added to the last year
        (date(2027, 1, 25), date(2027, 12, 31)),     # first calendar year ends on 31 December
        (date(2028, 1, 1), date(2028, 12, 31)),
    ]
    with pytest.raises(ValueError):
        ov.parse_settings({"contracten": [{"vanaf": "2027-01-25", "jaren": "boekjaar"}]})


# ---------------------------------------------------------------- batteries (v0.13.2)


def test_battery_losses_do_not_count_as_house_use():
    u = ov.Usage(import_kwh=100, export_kwh=50, pv_kwh=200, bat_in_kwh=30, bat_out_kwh=26)
    assert u.total_kwh == 100 + 200 - 50 - 4
    assert ov.parse_settings({"batterijen": [
        {"naam": "a", "vanaf": "2026-11-11", "aanschaf": 1000},
        {"naam": "b", "vanaf": "2026-11-12", "aanschaf": 1000}]}).battery_investment == 2000


def test_battery_saving_with_net_metering_is_only_the_losses():
    h = ov.Hour(import_kwh=1, export_kwh=0, bat_in_kwh=2, bat_out_kwh=0)
    assert ov.battery_saving(h, 0.25, 0.05, True) == pytest.approx(-0.5)
    h = ov.Hour(bat_in_kwh=1.0, bat_out_kwh=0.88)
    assert ov.battery_saving(h, 0.25, 0.05, True) == pytest.approx(-0.03)


def test_battery_saving_without_net_metering():
    # charging from solar: without the battery those 2 kWh would have been exported
    h = ov.Hour(import_kwh=0, export_kwh=1, bat_in_kwh=2)
    assert ov.battery_saving(h, 0.30, 0.05, False) == pytest.approx(-0.10)
    # discharging in the evening: without the battery 1.5 kWh more import
    h = ov.Hour(import_kwh=0.2, export_kwh=0, bat_out_kwh=1.5)
    assert ov.battery_saving(h, 0.30, 0.05, False) == pytest.approx(0.45)
    # charging from the grid (reserve) costs the purchase price
    h = ov.Hour(import_kwh=1.2, export_kwh=0, bat_in_kwh=1.0)
    assert ov.battery_saving(h, 0.30, 0.05, False) == pytest.approx(-0.30)
    # discharging into the grid only earns the export price
    h = ov.Hour(import_kwh=0, export_kwh=0.5, bat_out_kwh=0.5)
    assert ov.battery_saving(h, 0.30, 0.05, False) == pytest.approx(0.025)


def test_battery_day_savings_use_hourly_prices_with_a_dynamic_contract():
    s = SETTINGS   # dynamic from 2027-01-25, net metering until 2026-12-31
    day = date(2027, 2, 1)
    hours = {day: [
        ov.Hour(export_kwh=1, bat_in_kwh=2, export_revenue=0.0),           # midday, sells at 0
        ov.Hour(import_kwh=1, bat_out_kwh=1.7, import_cost=0.40),          # evening, 0.40/kWh
    ]}
    saved = ov.battery_day_savings(hours, s)[day]
    # charge: 2 kWh worth the day's export price (0); discharge: 1.7 kWh at 0.40
    assert saved == pytest.approx(1.7 * 0.40)
    # before the dynamic contract: net metering at the fixed price
    old = date(2026, 11, 20)
    assert ov.battery_day_savings({old: [ov.Hour(bat_in_kwh=2, bat_out_kwh=1.8)]}, s)[old] == \
        pytest.approx(-0.2 * 0.25)


def test_battery_columns_in_the_exports():
    s = ov.parse_settings({
        "contracten": [{"naam": "A", "vanaf": "2026-01-01", "stroom": 0.25, "teruglevering": 0.05}],
        "batterijen": [{"naam": "a", "vanaf": "2026-03-01", "aanschaf": 600}],
    })
    days = flat_days(date(2026, 1, 1), date(2026, 2, 28), import_kwh=10)
    days.update(flat_days(date(2026, 3, 1), date(2026, 5, 31), import_kwh=8, bat_in_kwh=3,
                          bat_out_kwh=2.7, bat_saving=0.5))
    years = ov.build_overview(days, date(2026, 6, 1), s)
    lines = ov.export_csv(years).splitlines()
    head = lines[0].split(";")
    assert head[-5:] == ["Batterij geladen kWh", "Batterij ontladen kWh", "Besparing batterij €",
                         "Cum besparing batterij €", "Terugverdiend %"]
    rows = {r.split(";")[0]: r.split(";") for r in lines[1:]}
    assert rows["feb 2026"][-5:] == [""] * 5                  # before the batteries
    assert rows["mrt 2026"][head.index("Batterij geladen kWh")] == "93"
    assert rows["mrt 2026"][head.index("Besparing batterij €")] == "15,50"
    assert rows["mei 2026"][head.index("Cum besparing batterij €")] == "46,00"
    assert rows["mei 2026"][head.index("Terugverdiend %")] == "8%"
    assert rows["jul 2026"][-5:] == [""] * 5                  # forecast
    year = ov.years_csv(years).splitlines()
    yh, y1 = year[0].split(";"), year[1].split(";")
    assert y1[yh.index("Besparing batterij")] == "46,00"
    assert y1[yh.index("Aanschaf batterijen")] == "600,00"
    # 0.50 per day: 600 / (0.5 * 365) = 3.3 years
    assert y1[yh.index("Terugverdientijd jaren")] == "3,30"


def test_battery_statistics_before_the_first_battery_do_not_count():
    s = ov.parse_settings({"contracten": [{"naam": "vast", "vanaf": "2026-01-14", "stroom": 0.25,
                                        "teruglevering": 0.1, "gas": 1.2, "vast_per_dag": 2.5}],
                        "batterijen": [{"naam": "a", "vanaf": "2026-11-15", "aanschaf": 1000}]})
    days = {}
    d = date(2026, 10, 1)
    while d < date(2026, 11, 30):
        # the discharge statistic took over the history of an older sensor: 5 kWh a day
        days[d] = ov.Usage(import_kwh=10, pv_kwh=5, export_kwh=2, bat_out_kwh=5.0,
                        bat_in_kwh=4.0 if d >= date(2026, 11, 15) else 0.0)
        d += timedelta(days=1)
    year = ov.build_overview(days, date(2026, 11, 30), s)[0]
    assert round(year.usage.bat_in_kwh, 1) == 4.0 * 15
    assert round(year.usage.bat_out_kwh, 1) == 5.0 * 15
    october = next(r for r in year.rows if r.month == date(2026, 10, 1))
    assert october.usage.bat_out_kwh == 0 and round(october.usage.total_kwh) == 31 * 13
