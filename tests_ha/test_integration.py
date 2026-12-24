"""Home EMS inside a real Home Assistant test instance: entities, switches, writes, options."""
from __future__ import annotations

from datetime import timedelta

from homeassistant.core import HomeAssistant, State
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_mock_service,
    mock_restore_cache,
)

from custom_components.home_ems.const import DOMAIN

from .conftest import DATA, LIVING, NO_NIGHT, set_house

TARGET = "sensor.home_ems_target_setpoint_living_room"
CONTROL = "switch.home_ems_control_write_setpoint"
EMS = "switch.home_ems_ems_active"
STATUS = "sensor.home_ems_control_status"


async def _setup(hass: HomeAssistant, entry) -> None:
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


async def _refresh(hass: HomeAssistant, entry) -> None:
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()


async def test_setup_creates_the_entities_and_writes_nothing(recorder_mock, hass, entry):
    set_house(hass)
    calls = async_mock_service(hass, "climate", "set_temperature")
    await _setup(hass, entry)

    assert hass.states.get("sensor.home_ems_advice").state == "run"   # floor below the room
    target = hass.states.get(TARGET)
    assert float(target.state) == 19.2 and target.attributes["source"] == "floor"
    assert target.attributes["would_write"] is True
    assert hass.states.get(CONTROL).state == "off"
    assert hass.states.get(EMS).state == "on"
    assert hass.states.get(STATUS).state == "off"
    assert calls == []


async def test_control_writes_the_target_and_falls_back_when_switched_off(recorder_mock, hass, entry):
    set_house(hass)
    calls = async_mock_service(hass, "climate", "set_temperature")
    await _setup(hass, entry)

    await hass.services.async_call("switch", "turn_on", {"entity_id": CONTROL}, blocking=True)
    await hass.async_block_till_done()
    assert [c.data["temperature"] for c in calls] == [19.2]
    assert calls[0].data["entity_id"] == LIVING
    assert hass.states.get("sensor.home_ems_setpoint_changes_today").state == "1"

    # the thermostat reports the new setpoint: nothing more to write
    set_house(hass, setpoint=19.2)
    await _refresh(hass, entry)
    assert len(calls) == 1 and hass.states.get(STATUS).state == "steady"

    # control off: back to the comfort setpoint once
    await hass.services.async_call("switch", "turn_off", {"entity_id": CONTROL}, blocking=True)
    await hass.async_block_till_done()
    assert [c.data["temperature"] for c in calls] == [19.2, 19.0]
    assert hass.states.get(STATUS).state == "off"


async def test_change_by_hand_pauses_control(recorder_mock, hass, entry):
    set_house(hass)
    calls = async_mock_service(hass, "climate", "set_temperature")
    await _setup(hass, entry)
    await hass.services.async_call("switch", "turn_on", {"entity_id": CONTROL}, blocking=True)
    await hass.async_block_till_done()
    assert len(calls) == 1

    coordinator = entry.runtime_data
    coordinator.executor.last_write -= timedelta(minutes=5)   # past the settle time
    set_house(hass, setpoint=21.0)                            # someone turned it up
    await _refresh(hass, entry)
    assert hass.states.get(STATUS).state == "override"
    assert len(calls) == 1


async def test_ems_off_gives_no_target(recorder_mock, hass, entry):
    set_house(hass)
    await _setup(hass, entry)
    await hass.services.async_call("switch", "turn_off", {"entity_id": EMS}, blocking=True)
    await hass.async_block_till_done()
    target = hass.states.get(TARGET)
    assert target.attributes["source"] == "off"
    assert target.state in ("unknown", "unavailable")


async def test_control_switch_is_restored_without_writing(recorder_mock, hass, entry):
    mock_restore_cache(hass, [State(CONTROL, "on")])
    set_house(hass)
    calls = async_mock_service(hass, "climate", "set_temperature")
    await _setup(hass, entry)
    assert hass.states.get(CONTROL).state == "on"
    assert entry.runtime_data.control is True
    # restoring writes nothing by itself; the next update does
    assert calls == []
    await _refresh(hass, entry)
    assert [c.data["temperature"] for c in calls] == [19.2]


async def test_options_menu_has_control_and_keeps_other_screens(recorder_mock, hass, entry):
    set_house(hass)
    await _setup(hass, entry)
    hass.config_entries.async_update_entry(entry, options={**NO_NIGHT, "comfort_setpoint": 19.5})
    await hass.async_block_till_done()

    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.MENU
    assert result["menu_options"] == ["planner", "control", "bedrooms", "pv_appliances",
                                     "battery_reserve", "overview"]
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"next_step_id": "control"})
    assert result["type"] is FlowResultType.FORM and result["step_id"] == "control"
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"override_hours": 3, "write_interval_minutes": 10})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options["override_hours"] == 3
    assert entry.options["comfort_setpoint"] == 19.5   # planner screen value kept


async def test_bedroom_below_target_before_bedtime_asks_for_a_run(hass, freezer):
    freezer.move_to("2026-11-10T20:00:00+00:00")
    bedtime = (dt_util.now() + timedelta(minutes=30)).strftime("%H:%M")
    set_house(hass, room=19.4, flow=21.0)         # floor fine, room above its minimum: no run
    hass.states.async_set("climate.room_a", "heat", {"current_temperature": 15.0, "temperature": 13.0})
    entry = MockConfigEntry(domain=DOMAIN, title="Home EMS", data=DATA, unique_id=DOMAIN, options={**NO_NIGHT,
        "bedrooms": f'- entiteit: climate.room_a\n  naam: Room A\n  doel: 17\n  bedtijd: "{bedtime}"\n'})
    await _setup(hass, entry)

    rooms = hass.states.get("sensor.home_ems_bedrooms_open")
    assert rooms.state == "1" and rooms.attributes["needs_run"] is True
    assert rooms.attributes["rooms"][0]["setpoint"] == 17.0
    target = hass.states.get(TARGET)
    assert target.attributes["source"] == "bedroom" and float(target.state) == 19.6


async def test_negative_price_shows_which_inverter_would_go_off(hass, freezer):
    freezer.move_to("2027-05-01T11:05:00+00:00")
    set_house(hass, flow=21.0, grid_w=-2500.0)     # exporting 2.5 kW
    hass.states.async_set("sensor.inverter_a", "2000")
    hass.states.async_set("sensor.inverter_b", "3000")
    hass.states.async_set("sensor.price", "0.10", {
        "today": [{"start": "2027-05-01T11:00:00+00:00", "price": 0.10, "market": -0.02}],
        "prices": []})
    entry = MockConfigEntry(domain=DOMAIN, title="Home EMS", data=DATA, unique_id=DOMAIN, options={**NO_NIGHT,
        "price_entity": "sensor.price",
        "pv_power_entities": ["sensor.inverter_a", "sensor.inverter_b"]})
    await _setup(hass, entry)

    curtail = hass.states.get("sensor.home_ems_solar_and_appliances_pv_curtailment_inverters_off")
    assert curtail.state == "1"
    assert curtail.attributes["off"] == ["sensor.inverter_a"]


async def test_a_write_that_did_not_arrive_is_retried(recorder_mock, hass, entry):
    set_house(hass)
    calls = async_mock_service(hass, "climate", "set_temperature")
    await _setup(hass, entry)
    await hass.services.async_call("switch", "turn_on", {"entity_id": CONTROL}, blocking=True)
    await hass.async_block_till_done()
    assert [c.data["temperature"] for c in calls] == [19.2]

    # the thermostat still shows 19.0 after the settle time: retry, not a change by hand
    entry.runtime_data.executor.last_write -= timedelta(minutes=5)
    await _refresh(hass, entry)
    assert [c.data["temperature"] for c in calls] == [19.2, 19.2]
    assert hass.states.get(STATUS).state == "writing"


async def test_reconfigure_changes_the_thermostat_and_keeps_the_options(recorder_mock, hass, entry):
    set_house(hass)
    await _setup(hass, entry)
    hass.config_entries.async_update_entry(entry, options={**NO_NIGHT, "comfort_setpoint": 19.5})
    await hass.async_block_till_done()

    result = await entry.start_reconfigure_flow(hass)
    assert result["type"] is FlowResultType.FORM and result["step_id"] == "reconfigure"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {**DATA, "living_climate": "climate.other_thermostat"})
    assert result["type"] is FlowResultType.ABORT and result["reason"] == "reconfigure_successful"
    assert entry.data["living_climate"] == "climate.other_thermostat"
    assert entry.options["comfort_setpoint"] == 19.5


async def test_solar_boost_survives_a_reload(recorder_mock, hass, entry):
    set_house(hass, hp_w=900.0, grid_w=-1500.0)   # running on solar, still exporting
    await _setup(hass, entry)
    coordinator = entry.runtime_data
    coordinator.pv_boost.extra = 0.3
    coordinator._prev_raised = 0.3
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.runtime_data is not coordinator
    assert entry.runtime_data.pv_boost.extra == 0.3
    assert entry.runtime_data._prev_raised == 0.3


async def test_planner_options_in_sections_are_saved_flat(recorder_mock, hass, entry):
    set_house(hass)
    await _setup(hass, entry)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"next_step_id": "planner"})
    assert result["type"] is FlowResultType.FORM
    # every section is required; the fields in it have defaults
    user_input = {str(key): {} for key in result["data_schema"].schema}
    user_input["temperatures"]["comfort_setpoint"] = 19.2
    user_input["solar_price"]["dynamic_from"] = "2027-01-16"
    result = await hass.config_entries.options.async_configure(result["flow_id"], user_input)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options["comfort_setpoint"] == 19.2
    assert entry.options["dynamic_from"] == "2027-01-16"
    assert "temperatures" not in entry.options


async def test_fixed_tariff_switches_the_price_rules_off(recorder_mock, hass):
    set_house(hass)
    entry = MockConfigEntry(domain=DOMAIN, title="Home EMS", data=DATA, unique_id=DOMAIN,
                            options={**NO_NIGHT, "dynamic_from": "2099-01-01"})
    await _setup(hass, entry)
    coordinator = entry.runtime_data
    assert coordinator.fixed_tariff() is True
    assert coordinator.settings().expensive_share == 0
    assert coordinator.arbiter_settings().low_price == 0


async def test_unreachable_thermostat_gives_a_notification_and_no_writes(recorder_mock, hass, entry, freezer):
    set_house(hass)
    calls = async_mock_service(hass, "climate", "set_temperature")
    await _setup(hass, entry)
    await hass.services.async_call("switch", "turn_on", {"entity_id": CONTROL}, blocking=True)
    await hass.async_block_till_done()
    written = len(calls)
    hass.states.async_set(LIVING, "unavailable")
    await _refresh(hass, entry)
    for _ in range(3):                                        # Home EMS updates every minute;
        freezer.tick(timedelta(minutes=5))                    # longer gaps count as 5 min
        await _refresh(hass, entry)
    assert len(calls) == written                              # nothing written into it
    assert hass.states.get(STATUS).state == "error"
    assert entry.runtime_data.outage_watch.alert is True
    set_house(hass, setpoint=21.0)                            # back, with another setpoint
    await _refresh(hass, entry)
    assert entry.runtime_data.outage_watch.alert is True      # not over after a moment
    freezer.tick(timedelta(minutes=31))
    await _refresh(hass, entry)
    assert entry.runtime_data.outage_watch.alert is False


async def test_no_heat_while_the_thermostat_asks_gives_a_notification(recorder_mock, hass, entry, freezer):
    set_house(hass, room=18.3, setpoint=18.8, hp_w=5.0, flow=25.0)
    async_mock_service(hass, "climate", "set_temperature")
    await _setup(hass, entry)
    await hass.services.async_call("switch", "turn_on", {"entity_id": CONTROL}, blocking=True)
    await hass.async_block_till_done()
    for _ in range(7):
        freezer.tick(timedelta(minutes=5))
        set_house(hass, room=18.3, setpoint=18.8, hp_w=5.0, flow=25.0)
        await _refresh(hass, entry)
    assert entry.runtime_data.demand_watch.alert is True
    set_house(hass, room=18.3, setpoint=18.8, hp_w=900.0, flow=25.0)   # the heat pump starts
    await _refresh(hass, entry)
    assert entry.runtime_data.demand_watch.alert is False


async def test_pause_after_a_change_by_hand_survives_a_reload(recorder_mock, hass, entry):
    set_house(hass)
    async_mock_service(hass, "climate", "set_temperature")
    await _setup(hass, entry)
    # the pause only exists while control is on (switching control off clears it)
    await hass.services.async_call("switch", "turn_on", {"entity_id": CONTROL}, blocking=True)
    await hass.async_block_till_done()
    until = dt_util.now() + timedelta(hours=1)
    entry.runtime_data.executor.override_until = until
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.runtime_data.executor.override_until == until


async def test_planner_model_switch_is_off_by_default_and_switches_without_reload(recorder_mock, hass, entry):
    set_house(hass)
    await _setup(hass, entry)
    switch = "switch.home_ems_planner_planner_with_house_model"
    assert hass.states.get(switch).state == "off"
    coordinator = entry.runtime_data
    await hass.services.async_call("switch", "turn_on", {"entity_id": switch}, blocking=True)
    await hass.async_block_till_done()
    assert hass.states.get(switch).state == "on"
    assert coordinator.planner_model is True
    assert entry.runtime_data is coordinator                  # no reload


async def test_a_passing_cloud_does_not_stop_a_solar_run_and_no_solar_restart_right_after(
        recorder_mock, hass, freezer):
    """12 Nov 2026: a cloud stopped a run on solar at the top, and the sun back minutes
    later started it again for three minutes."""
    freezer.move_to("2027-05-01T10:00:00+00:00")
    entry = MockConfigEntry(domain=DOMAIN, title="Home EMS", data=DATA, unique_id=DOMAIN,
                            # no minimum run time: within it "keep_running" holds every run,
                            # and the test is about what holds a run on solar
                            options={**NO_NIGHT, "pv_power_entities": ["sensor.inverter"],
                                     "min_run_minutes": 0})

    async def minute(room: float, hp_w: float, grid_w: float, pv_w: float, n: int = 1) -> str:
        for _ in range(n):
            freezer.tick(timedelta(minutes=1))
            set_house(hass, room=room, setpoint=room + 0.1, flow=21.0, hp_w=hp_w, grid_w=grid_w)
            hass.states.async_set("sensor.inverter", str(pv_w))
            await _refresh(hass, entry)
        return entry.runtime_data.target.source

    set_house(hass, room=19.5, setpoint=18.5, flow=21.0, hp_w=5.0, grid_w=-3000.0)
    hass.states.async_set("sensor.inverter", "4500")
    await _setup(hass, entry)
    # a steady surplus starts a run on solar (the room is at the day top, 19.5)
    assert await minute(19.5, 5.0, -3000.0, 4500.0, n=6) == "pv"
    # the heat pump runs on solar: it goes on past the top
    assert await minute(19.5, 1500.0, -1500.0, 4500.0, n=3) == "pv"
    # a cloud for a minute: the five-minute solar power still holds the run
    assert await minute(19.5, 1500.0, 900.0, 300.0) == "pv"
    # the run ends (heat pump off); the sun is back with a large export
    await minute(19.6, 5.0, -3000.0, 4500.0, n=15)
    assert entry.runtime_data.target.source != "pv"           # no solar start yet
    assert "just ended" in entry.runtime_data.data.reason
    # half an hour after the run ended a run on solar may start again
    assert await minute(19.6, 5.0, -3000.0, 4500.0, n=16) == "pv"


RESERVE = {
    "reserve_soc_entity": "sensor.backup_battery_soc",
    "reserve_external_control": "switch.backup_battery_external_control",
    "reserve_force_mode": "select.backup_battery_forced_mode",
    "reserve_charge_power_entity": "number.backup_battery_charge_power",
    "reserve_charge_to_entity": "number.backup_battery_charge_to",
    "reserve_grid_sensors": ["sensor.grid_phase_1", "sensor.grid_phase_2"],
    "reserve_hold_entities": ["number.other_battery_max_discharge"],
}
RESERVE_SWITCH = "switch.home_ems_battery_battery_reserve"
RESERVE_STATUS = "sensor.home_ems_battery_battery_reserve_status"


def set_battery(hass, soc, *, external="off", mode="standby", grid="230"):
    hass.states.async_set("sensor.backup_battery_soc", str(soc))
    hass.states.async_set("switch.backup_battery_external_control", external)
    hass.states.async_set("select.backup_battery_forced_mode", mode)
    hass.states.async_set("number.backup_battery_charge_power", "0")
    hass.states.async_set("number.backup_battery_charge_to", "100")
    hass.states.async_set("number.other_battery_max_discharge", "800")
    for phase in ("sensor.grid_phase_1", "sensor.grid_phase_2"):
        hass.states.async_set(phase, grid)


async def test_battery_reserve_charges_at_the_start_level_and_stops_at_the_stop_level(
        recorder_mock, hass, freezer):
    freezer.move_to("2026-11-14T03:00:00+00:00")
    entry = MockConfigEntry(domain=DOMAIN, title="Home EMS", data=DATA, unique_id=DOMAIN,
                            options={**NO_NIGHT, **RESERVE})
    log: list[tuple[str, str, dict]] = []

    async def record(call):
        log.append((call.domain, call.service, dict(call.data)))

    set_house(hass)
    set_battery(hass, 30)
    await _setup(hass, entry)
    # after the setup: the switch platform registers switch.turn_on/off itself
    for domain, service in (("switch", "turn_on"), ("switch", "turn_off"),
                            ("number", "set_value"), ("select", "select_option")):
        hass.services.async_register(domain, service, record)
    assert hass.states.get(RESERVE_SWITCH).state == "off"
    assert log == []

    # switch.turn_on is replaced by the recorder above, so switch the guard on directly
    await entry.runtime_data.async_set_reserve(True)
    await hass.async_block_till_done()
    assert hass.states.get(RESERVE_SWITCH).state == "on"
    assert hass.states.get(RESERVE_STATUS).state == "idle"
    log.clear()

    # at the start level, the grid meter reporting for over a minute: charge
    freezer.tick(timedelta(minutes=2))
    set_battery(hass, 15)
    await _refresh(hass, entry)
    assert hass.states.get(RESERVE_STATUS).state == "charging"
    assert log == [
        ("number", "set_value", {"entity_id": "number.other_battery_max_discharge", "value": 0}),
        ("switch", "turn_on", {"entity_id": "switch.backup_battery_external_control"}),
        ("number", "set_value", {"entity_id": "number.backup_battery_charge_power", "value": 1000.0}),
        ("number", "set_value", {"entity_id": "number.backup_battery_charge_to", "value": 24.0}),
        ("select", "select_option", {"entity_id": "select.backup_battery_forced_mode", "option": "charge"}),
    ]
    log.clear()

    # charging and everything as asked: nothing written
    freezer.tick(timedelta(minutes=1))
    set_battery(hass, 18, external="on", mode="charge")
    hass.states.async_set("number.backup_battery_charge_power", "1000")
    hass.states.async_set("number.backup_battery_charge_to", "24")
    hass.states.async_set("number.other_battery_max_discharge", "0")
    await _refresh(hass, entry)
    assert log == []

    # at the stop level: standby, own control, the other battery back to 800 W, and the
    # charge-to level back to 100 % last (it is also the limit for charging on solar)
    freezer.tick(timedelta(minutes=30))
    hass.states.async_set("sensor.backup_battery_soc", "24")
    await _refresh(hass, entry)
    assert hass.states.get(RESERVE_STATUS).state == "idle"
    assert log == [
        ("select", "select_option", {"entity_id": "select.backup_battery_forced_mode", "option": "standby"}),
        ("switch", "turn_off", {"entity_id": "switch.backup_battery_external_control"}),
        ("number", "set_value", {"entity_id": "number.other_battery_max_discharge", "value": 800.0}),
        ("number", "set_value", {"entity_id": "number.backup_battery_charge_to", "value": 100.0}),
    ]


async def test_battery_reserve_stops_when_the_grid_meter_goes_silent(recorder_mock, hass, freezer):
    freezer.move_to("2026-11-14T03:00:00+00:00")
    entry = MockConfigEntry(domain=DOMAIN, title="Home EMS", data=DATA, unique_id=DOMAIN,
                            options={**NO_NIGHT, **RESERVE})
    log: list[tuple[str, str]] = []

    async def record(call):
        log.append((call.domain, call.service))

    set_house(hass)
    set_battery(hass, 15, grid="unavailable")
    await _setup(hass, entry)
    for domain, service in (("switch", "turn_on"), ("switch", "turn_off"),
                            ("number", "set_value"), ("select", "select_option")):
        hass.services.async_register(domain, service, record)
    # switch.turn_on is replaced by the recorder above, so switch the guard on directly
    await entry.runtime_data.async_set_reserve(True)
    await hass.async_block_till_done()
    assert hass.states.get(RESERVE_SWITCH).state == "on"
    # no grid values: no charge
    assert hass.states.get(RESERVE_STATUS).state == "waiting" and log == []

    set_battery(hass, 15)
    for _ in range(2):
        freezer.tick(timedelta(minutes=1))
        await _refresh(hass, entry)
    assert hass.states.get(RESERVE_STATUS).state == "charging"
    log.clear()

    freezer.tick(timedelta(minutes=1))
    set_battery(hass, 16, external="on", mode="charge", grid="unavailable")
    await _refresh(hass, entry)
    assert hass.states.get(RESERVE_STATUS).state == "waiting"
    assert log[:2] == [("select", "select_option"), ("switch", "turn_off")]



async def test_house_model_checks_are_there_before_the_model_steers(recorder_mock, hass, entry):
    set_house(hass)
    await _setup(hass, entry)
    ready = hass.states.get("sensor.home_ems_planner_house_model_ready_to_steer")
    assert ready.state == "too_little_data"        # no plan, nothing compared or learned yet
    assert ready.attributes["reasons"]
    assert hass.states.get("sensor.home_ems_planner_house_model_prediction_error") is not None
    assert hass.states.get("sensor.home_ems_planner_house_model_run_hours_at_night_above_the_minimum") is not None
    assert hass.states.get("binary_sensor.home_ems_planner_house_model_run_planned_now") is not None


async def test_entities_are_grouped_in_sub_devices_under_home_ems(recorder_mock, hass, entry):
    from homeassistant.helpers import device_registry as dr, entity_registry as er
    set_house(hass)
    await _setup(hass, entry)
    devices, entities = dr.async_get(hass), er.async_get(hass)
    ours = dr.async_entries_for_config_entry(devices, entry.entry_id)
    main = next(d for d in ours if (DOMAIN, entry.entry_id) in d.identifiers)
    subs = {d.name for d in ours if d.via_device_id == main.id}
    assert subs == {"Home EMS planner", "Home EMS solar and appliances", "Home EMS battery",
                    "Home EMS overview"}
    ready = entities.async_get("sensor.home_ems_planner_house_model_ready_to_steer")
    assert devices.async_get(ready.device_id).via_device_id == main.id
    assert entities.async_get(TARGET).device_id == main.id          # control stays on top
    runs = entities.async_get("sensor.home_ems_runs_today")
    assert runs.entity_category == "diagnostic"


async def test_an_appliance_waits_with_its_plug_off_and_starts_on_solar(recorder_mock, hass, freezer):
    freezer.move_to("2027-05-01T08:00:00+00:00")
    entry = MockConfigEntry(domain=DOMAIN, title="Home EMS", data=DATA, unique_id=DOMAIN, options={
        **NO_NIGHT,
        "appliances": "- naam: Vaatwasser\n  kwh: 1.0\n  duur: 2\n  klaar_voor: \"18:00\"\n"
                      "  stekker: switch.dish\n  max_wachten: 6\n"})
    set_house(hass, flow=21.0, grid_w=300.0)                  # importing: no solar
    hass.states.async_set("switch.dish", "on")
    events = []
    hass.bus.async_listen("home_ems_appliance", lambda e: events.append(e.data))
    await _setup(hass, entry)
    # after the setup: the switch integration registers its own services when it loads
    off = async_mock_service(hass, "switch", "turn_off")
    on = async_mock_service(hass, "switch", "turn_on")
    wait = "switch.home_ems_solar_and_appliances_wait_for_a_good_moment_vaatwasser"
    assert hass.states.get(wait).state == "off"

    # (the switch services are mocked to catch the plug, so arm through the coordinator,
    # which is what the switch entity calls)
    await entry.runtime_data.async_arm_appliance("Vaatwasser", True)
    await hass.async_block_till_done()
    assert [c.data["entity_id"] for c in off] == ["switch.dish"]   # plug off: waiting
    assert hass.states.get(wait).state == "on"
    assert events[-1]["action"] == "waiting"

    for _ in range(3):                                          # still importing: waits
        freezer.tick(timedelta(minutes=1))
        await _refresh(hass, entry)
    assert not [c for c in on if c.data["entity_id"] == "switch.dish"]

    for _ in range(6):                                          # 800 W going out for 6 minutes
        freezer.tick(timedelta(minutes=1))
        set_house(hass, flow=21.0, grid_w=-800.0)
        await _refresh(hass, entry)
    assert [c.data["entity_id"] for c in on if c.data["entity_id"] == "switch.dish"] == ["switch.dish"]
    assert hass.states.get(wait).state == "off"
    assert (events[-1]["action"], events[-1]["reason"]) == ("started", "solar")


async def test_an_appliance_armed_at_a_good_moment_runs_on_and_answers_are_accepted(
        recorder_mock, hass, freezer):
    freezer.move_to("2027-05-01T08:00:00+00:00")
    entry = MockConfigEntry(domain=DOMAIN, title="Home EMS", data=DATA, unique_id=DOMAIN, options={
        **NO_NIGHT,
        "appliances": "- naam: Wasmachine\n  kwh: 1.0\n  duur: 2\n  klaar_voor: \"17:00\"\n"
                      "  stekker: switch.washer\n"})
    set_house(hass, flow=21.0, grid_w=-900.0)                  # 900 W going out
    hass.states.async_set("switch.washer", "on")
    events = []
    hass.bus.async_listen("home_ems_appliance", lambda e: events.append(e.data))
    await _setup(hass, entry)
    off = async_mock_service(hass, "switch", "turn_off")
    for _ in range(6):                                          # five minutes of readings
        freezer.tick(timedelta(minutes=1))
        set_house(hass, flow=21.0, grid_w=-900.0)
        await _refresh(hass, entry)
    await entry.runtime_data.async_arm_appliance("Wasmachine", True)
    await hass.async_block_till_done()
    assert not [c for c in off if c.data["entity_id"] == "switch.washer"]   # plug stays on
    assert (events[-1]["action"], events[-1]["reason"]) == ("started", "solar")
    assert "Wasmachine" not in entry.runtime_data.appliance_waiting
    # the answer service is there; without an open question it changes nothing
    await hass.services.async_call(DOMAIN, "appliance_answer",
                                   {"name": "Wasmachine", "approve": True}, blocking=True)
    assert entry.runtime_data.appliance_later == {}


PROBLEM = "binary_sensor.home_ems_sensor_problem"


async def test_a_sensor_that_does_not_exist_is_reported_and_the_notice_ends(recorder_mock, hass, freezer):
    entry = MockConfigEntry(domain=DOMAIN, title="Home EMS", unique_id=DOMAIN, options=NO_NIGHT,
                            data={**DATA, "battery_power": ["sensor.old_battery_name"]})
    set_house(hass)
    await _setup(hass, entry)
    state = hass.states.get(PROBLEM)
    assert state.state == "off"                                # not at once
    assert [p["entity"] for p in state.attributes["problems"]] == ["sensor.old_battery_name"]
    assert state.attributes["sensors"]["grid_power"] == {"sensor.grid_power": "ok"}
    for _ in range(7):
        freezer.tick(timedelta(minutes=5))
        await _refresh(hass, entry)
    assert hass.states.get(PROBLEM).state == "on"
    assert entry.runtime_data.sensor_watch.reported == {"sensor.old_battery_name": "missing"}
    notes = hass.data["persistent_notification"]
    assert "sensor.old_battery_name" in notes["home_ems_sensor_problem"]["message"]

    # another sensor is chosen (the integration reloads): the notice is gone at once
    hass.states.async_set("sensor.new_battery_name", "0")
    hass.config_entries.async_update_entry(
        entry, data={**DATA, "battery_power": ["sensor.new_battery_name"]})
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get(PROBLEM).state == "off"
    assert "home_ems_sensor_problem" not in hass.data["persistent_notification"]


async def test_the_backup_power_keeps_the_control_going(recorder_mock, hass):
    entry = MockConfigEntry(domain=DOMAIN, title="Home EMS", unique_id=DOMAIN, options=NO_NIGHT,
                            data={**DATA, "heat_pump_power_backup": ["sensor.local_power"]})
    set_house(hass, hp_w=900.0)
    hass.states.async_set("sensor.local_power", "880")
    await _setup(hass, entry)
    hass.states.async_set("sensor.heat_pump_power", "unavailable")
    await _refresh(hass, entry)
    assert entry.runtime_data.data.heat_pump_running is True
    assert hass.states.get(PROBLEM).attributes["heat_pump_power_source"] == "backup"


async def test_a_thermostat_that_takes_no_writes_is_tried_less_often(recorder_mock, hass, entry, freezer):
    from homeassistant.exceptions import HomeAssistantError
    set_house(hass)
    await _setup(hass, entry)
    tries, broken = [], True

    async def set_temperature(call):
        tries.append(call.data["temperature"])
        if broken:
            raise HomeAssistantError("no answer")

    hass.services.async_register("climate", "set_temperature", set_temperature)
    await hass.services.async_call("switch", "turn_on", {"entity_id": CONTROL}, blocking=True)
    await hass.async_block_till_done()
    first = len(tries)
    assert first == 1 and hass.states.get(STATUS).state == "error"
    for _ in range(14):
        freezer.tick(timedelta(minutes=1))
        set_house(hass)
        await _refresh(hass, entry)
    assert len(tries) == 4                                     # after 1, 3 and 7 minutes
    assert entry.runtime_data.outage_watch.alert is True       # and it is reported
    broken = False
    freezer.tick(timedelta(minutes=1))
    set_house(hass)
    await _refresh(hass, entry)
    assert len(tries) == 5 and hass.states.get(STATUS).state == "writing"
    assert entry.runtime_data.write_backoff.failures == 0


async def test_the_fixed_tariff_is_decided_per_quarter(recorder_mock, hass, freezer):
    freezer.move_to("2027-01-15T12:00:00+00:00")
    tz = dt_util.get_default_time_zone()
    day = dt_util.now().replace(hour=0, minute=0, second=0, microsecond=0, tzinfo=tz)
    rows = [{"start": (day + timedelta(minutes=15 * k)).isoformat(), "price": 0.40, "market": 0.10}
            for k in range(192)]
    set_house(hass)
    hass.states.async_set("sensor.price", "0.40", {"today": rows[:96], "prices": rows})
    entry = MockConfigEntry(domain=DOMAIN, title="Home EMS", data=DATA, unique_id=DOMAIN, options={
        **NO_NIGHT, "price_entity": "sensor.price", "dynamic_from": "2027-01-16",
        "cost_settings": "contracten:\n  - vanaf: 2026-01-01\n    stroom: 0.30\n"
                         "    teruglevering: 0.05\n  - vanaf: 2027-01-16\n    dynamisch: true\n"
                         "    stroom: 0.35\nsaldering_tot: 2026-12-31\n"})
    await _setup(hass, entry)
    slots = entry.runtime_data.build_slots()
    assert {(s.price, s.market) for s in slots[:96]} == {(0.30, 0.05)}
    assert {(s.price, s.market) for s in slots[96:]} == {(0.40, 0.10)}


def _two_batteries(hass):
    """Two batteries as devices; the first one is the reserve battery. Returns the entry."""
    from homeassistant.helpers import device_registry as dr, entity_registry as er
    other = MockConfigEntry(domain="test")
    other.add_to_hass(hass)
    ids = {}
    for name in ("Hall", "Barn"):
        device = dr.async_get(hass).async_get_or_create(
            config_entry_id=other.entry_id, identifiers={("test", name)}, name=name)
        for kind in ("power", "soc"):
            ids[name, kind] = er.async_get(hass).async_get_or_create(
                "sensor", "test", f"{name}_{kind}", device_id=device.id,
                suggested_object_id=f"{name.lower()}_{kind}").entity_id
    hass.states.async_set(ids["Hall", "power"], "0")
    hass.states.async_set(ids["Hall", "soc"], "50")
    hass.states.async_set(ids["Barn", "power"], "unavailable")
    hass.states.async_set("number.barn_limit", "unavailable")
    return MockConfigEntry(
        domain=DOMAIN, title="Home EMS", unique_id=DOMAIN,
        data={**DATA, "battery_power": [ids["Barn", "power"], ids["Hall", "power"]]},
        options={**NO_NIGHT, "reserve_soc_entity": ids["Hall", "soc"],
                 "reserve_hold_entities": ["number.barn_limit"]})


def _battery_switches(hass):
    return [s for s in hass.states.async_all("switch") if "battery_in_use" in s.entity_id]


async def test_a_battery_switched_off_for_the_winter_gives_no_notice(recorder_mock, hass, freezer):
    entry = _two_batteries(hass)
    set_house(hass)
    await _setup(hass, entry)
    switches = _battery_switches(hass)
    assert len(switches) == 1                                  # not for the reserve battery
    assert switches[0].state == "on" and switches[0].name.endswith("Battery in use: Barn")
    assert switches[0].attributes["reporting"] is False
    for _ in range(7):
        freezer.tick(timedelta(minutes=5))
        await _refresh(hass, entry)
    assert hass.states.get(PROBLEM).state == "on"
    assert set(entry.runtime_data.sensor_watch.reported) == {"sensor.barn_power", "number.barn_limit"}

    await hass.services.async_call("switch", "turn_off", {"entity_id": switches[0].entity_id},
                                   blocking=True)
    await hass.async_block_till_done()
    await _refresh(hass, entry)
    state = hass.states.get(PROBLEM)
    assert state.state == "off" and state.attributes["problems"] == []
    assert state.attributes["sensors"]["battery_power"]["sensor.barn_power"] == "switched_off"
    assert "home_ems_sensor_problem" not in hass.data["persistent_notification"]

    # it stays off after a reload
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert _battery_switches(hass)[0].state == "off"


async def test_the_season_advice_comes_once_and_ends_with_the_switch(recorder_mock, hass, freezer):
    from custom_components.home_ems.overview import Usage
    freezer.move_to("2027-11-20 12:00:00+00:00")
    entry = _two_batteries(hass)
    set_house(hass)
    await _setup(hass, entry)
    c = entry.runtime_data
    now = dt_util.now()

    def days(export):
        return {now.date() - timedelta(days=i): Usage(import_kwh=9, export_kwh=export, pv_kwh=9)
                for i in range(1, 15)}

    def advice():
        return next(s for s in hass.states.async_all("sensor") if "season" in s.entity_id)

    notes = hass.data["persistent_notification"]
    assert advice().state == "fine"
    c._advise_battery_season(days(1.0), now)
    c.async_update_listeners()
    await hass.async_block_till_done()
    assert advice().state == "turn_off" and advice().attributes["batteries"] == ["Barn"]
    assert advice().attributes["solar_to_store_kwh_day"] == 1.0
    assert "Barn" in notes["home_ems_battery_season"]["message"]

    await hass.services.async_call(
        "switch", "turn_off", {"entity_id": _battery_switches(hass)[0].entity_id}, blocking=True)
    await hass.async_block_till_done()
    assert advice().state == "fine" and "home_ems_battery_season" not in notes

    freezer.move_to("2028-03-05 12:00:00+00:00")
    now = dt_util.now()
    c._advise_battery_season(days(6.0), now)
    assert c.season_advice.state == "turn_on" and "home_ems_battery_season" in notes
