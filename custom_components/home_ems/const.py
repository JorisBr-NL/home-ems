"""Constants for Home EMS."""
from __future__ import annotations

from datetime import timedelta

DOMAIN = "home_ems"
NAME = "Home EMS"

UPDATE_INTERVAL = timedelta(minutes=1)

CONF_LIVING_CLIMATE = "living_climate"
CONF_KITCHEN_CLIMATE = "kitchen_climate"
CONF_HEAT_PUMP_POWER = "heat_pump_power"
CONF_HEAT_PUMP_POWER_BACKUP = "heat_pump_power_backup"   # used while the main ones are gone (v0.14)
CONF_FLOW_TEMPERATURE = "flow_temperature"
CONF_FLOW_RATE = "flow_rate"
CONF_GRID_POWER = "grid_power"
CONF_OUTSIDE_TEMPERATURE = "outside_temperature"
CONF_CHILL_CLIMATE = "chill_climate"
CONF_BATTERY_POWER = "battery_power"            # battery power sensors (optional, v0.10.4)
CONF_HEAT_OUTPUT = "heat_output"                # heat pump heat output, W (optional, v0.11: learn COP)
CONF_BATTERY_CHARGE_POSITIVE = "battery_charge_positive"   # True: positive = charging

# options (v0.3): data sources for the planner
OPT_PRICE_ENTITY = "price_entity"      # Jeroen.nl stroomprijs, attribute "prices"
OPT_SOLAR_ENTITY = "solar_entity"      # Jeroen.nl opwekvoorspelling vandaag, attribute "hours"
OPT_WEATHER_ENTITY = "weather_entity"  # hourly forecast via weather.get_forecasts
OPT_GAS_ENTITY = "gas_price_entity"    # v0.8: all-in gas price per m3 (Jeroen.nl gasprijs)

# options (v0.3): thresholds, defaults as in model.Settings / planner.PlannerSettings
OPT_COMFORT_SETPOINT = "comfort_setpoint"
OPT_FLOOR_RULE_BAND = "floor_rule_band"
OPT_FLOOR_MIN_MARGIN = "floor_min_margin"
OPT_PV_RUN_THRESHOLD = "pv_run_threshold_w"
OPT_MIN_RUN = "min_run_minutes"
OPT_EXPENSIVE_SHARE = "expensive_share_pct"  # % most expensive quarters of the day = price peak
OPT_MAX_GAP = "max_gap_hours"
OPT_BASE_LOAD = "base_load_kw"
# options (v0.5): comfort band for the arbiter, heat capacity of the house for the planner
OPT_COMFORT_MIN = "comfort_min"
OPT_COMFORT_MAX = "comfort_max"
OPT_CAPACITY = "capacity_kwh_k"
# options (v0.9): steady runs in the cold
OPT_MIN_PAUSE = "min_pause_hours"       # shorter pauses between planned runs are filled
OPT_RUN_HEADROOM = "run_headroom_k"     # run ceiling = comfort setpoint + this
OPT_LIVING_MIN = "living_min"           # v0.10.5: night minimum (by day the comfort setpoint)
OPT_OFF_MARGIN = "off_margin_k"         # off level = living_min - this (tado safety net only)
OPT_START_BAND = "start_band_k"         # a planned run starts only this far below the top
OPT_HEAT_RATE = "heat_rate_kw"          # heat per run-hour at 0 C outside (planner)
OPT_HEAT_RATE_SLOPE = "heat_rate_slope"  # kW less per degree warmer outside
OPT_HEAT_PER_DH = "heat_per_dh"          # v0.14: heat need per degree-hour (18 C base)
OPT_HEAT_BASE = "heat_base_kwh_day"      # ... and per day (negative: sun, people, appliances)
OPT_NIGHT_CEILING = "night_ceiling"     # run ceiling at night (°C), 0 = off
OPT_NIGHT_START = "night_start"         # night window start (local time)
OPT_NIGHT_END = "night_end"             # night window end (local time)
# options (v0.10): larger gap with solar surplus or a low price
OPT_GAP_MAX = "gap_max_k"                # largest gap setpoint - room
OPT_BOOST_MARGIN = "boost_margin_w"      # solar boost: step up/down beyond this export/import, 0 = off
OPT_LOW_PRICE = "low_price_eur"          # all-in price at or below which the gap is largest
OPT_DYNAMIC_FROM = "dynamic_from"        # first day of a dynamic contract; before it prices are ignored

OPTION_DEFAULTS = {
    OPT_COMFORT_SETPOINT: 19.0,
    OPT_FLOOR_RULE_BAND: 0.5,
    OPT_FLOOR_MIN_MARGIN: 0.0,
    OPT_PV_RUN_THRESHOLD: 700,
    OPT_MIN_RUN: 30,
    OPT_EXPENSIVE_SHARE: 25,
    OPT_MAX_GAP: 8,
    OPT_BASE_LOAD: 0.4,
    OPT_COMFORT_MIN: 18.0,
    OPT_COMFORT_MAX: 21.5,
    OPT_CAPACITY: 15.0,
    OPT_MIN_PAUSE: 2.0,
    OPT_RUN_HEADROOM: 0.5,
    OPT_LIVING_MIN: 18.0,
    OPT_OFF_MARGIN: 0.5,
    OPT_START_BAND: 0.3,
    OPT_HEAT_RATE: 2.9,
    OPT_HEAT_RATE_SLOPE: 0.0,
    OPT_HEAT_PER_DH: 0.217,
    OPT_HEAT_BASE: -5.3,
    OPT_NIGHT_CEILING: 0.0,
    OPT_NIGHT_START: "23:00:00",
    OPT_NIGHT_END: "06:00:00",
    OPT_GAP_MAX: 0.6,
    OPT_BOOST_MARGIN: 300,
    OPT_LOW_PRICE: 0.20,
}

# options (v0.4): energy and cost overview, sources are long-term statistics
OPT_STAT_IMPORT = "stat_import"            # grid import kWh (one or more, e.g. tariff 1 and 2)
OPT_STAT_EXPORT = "stat_export"            # grid export kWh
OPT_STAT_PV = "stat_pv"                    # solar production kWh (one per inverter)
OPT_STAT_GAS = "stat_gas"                  # gas m3
OPT_STAT_HEAT_PUMP = "stat_heat_pump"      # heat pump electricity kWh
OPT_STAT_EV = "stat_ev"                    # wallbox kWh
OPT_STAT_OUTSIDE = "stat_outside"          # outside temperature (mean per day)
OPT_STAT_IMPORT_COST = "stat_import_cost"  # actual purchase cost EUR (dynamic contract, e.g. Tibber)
OPT_STAT_EXPORT_REVENUE = "stat_export_revenue"  # actual export compensation EUR
OPT_STAT_BATTERY_IN = "stat_battery_in"    # home batteries: energy charged kWh (one per battery)
OPT_STAT_BATTERY_OUT = "stat_battery_out"  # home batteries: energy discharged kWh (one per battery)
OPT_COST_SETTINGS = "cost_settings"        # YAML: contracts, advances, wallbox refund, cashback
OPT_OVERVIEW_FROM = "overview_from"        # first day of the overview
OPT_EXPORT_DIR = "export_dir"              # folder for the CSV files

OVERVIEW_OPTIONS = (
    OPT_STAT_IMPORT, OPT_STAT_EXPORT, OPT_STAT_PV, OPT_STAT_GAS, OPT_STAT_HEAT_PUMP, OPT_STAT_EV,
    OPT_STAT_OUTSIDE, OPT_STAT_IMPORT_COST, OPT_STAT_EXPORT_REVENUE, OPT_STAT_BATTERY_IN,
    OPT_STAT_BATTERY_OUT, OPT_COST_SETTINGS,
    OPT_OVERVIEW_FROM, OPT_EXPORT_DIR,
)

COST_SETTINGS_EXAMPLE = """\
# Prijzen all-in per kWh / m3 (incl. energiebelasting en btw).
# vast_per_dag: vaste leveringskosten + netbeheer - vermindering energiebelasting, per dag.
contracten:
  - naam: Vast contract
    vanaf: 2025-01-01
    stroom: 0.28
    gas: 1.25
    vast_per_dag: 3.0
saldering_tot: 2026-12-31
voorschotten:
  - vanaf: 2025-01-01
    bedrag: 150
laadpaal_vergoeding: []
cashback: {}
afrekening: {}
# thuisbatterijen: aanschafprijs voor de terugverdientijd (besparing komt uit de statistieken)
batterijen: []
#  - naam: Batterij 1
#    vanaf: 2026-11-01
#    aanschaf: 1000
"""

# options (v0.6): control, the executor that writes the target setpoint (own screen,
# so they are kept apart from OPTION_DEFAULTS, which belong to the planner screen)
OPT_OVERRIDE_HOURS = "override_hours"            # pause after a setpoint changed by hand
OPT_WRITE_INTERVAL = "write_interval_minutes"    # minimum time between two changes
OPT_WRITE_STEP = "write_step_k"         # smallest change worth writing (start/stop always)
CONTROL_DEFAULTS = {OPT_OVERRIDE_HOURS: 2.0, OPT_WRITE_INTERVAL: 5, OPT_WRITE_STEP: 0.1}
CONTROL_OPTIONS = tuple(CONTROL_DEFAULTS)

# options (v0.7): bedrooms (own screen); rooms as YAML, see bedrooms.parse_rooms
OPT_BEDROOMS = "bedrooms"
OPT_BEDROOM_MIN = "bedroom_min_temp"
OPT_BEDROOM_LEAD = "bedroom_lead_hours"
BEDROOM_DEFAULTS = {OPT_BEDROOM_MIN: 13.0, OPT_BEDROOM_LEAD: 6.0}
BEDROOM_OPTIONS = (OPT_BEDROOMS, *BEDROOM_DEFAULTS)

# options (v0.8): PV curtailment and appliances (own screen)
OPT_PV_POWER = "pv_power_entities"     # live power per inverter (W), one sensor each
OPT_APPLIANCES = "appliances"          # YAML, see appliances.parse_appliances
PV_APPLIANCE_OPTIONS = (OPT_PV_POWER, OPT_APPLIANCES)
APPLIANCES_EXAMPLE = """\
# Witgoed achter een slimme stekker; Home EMS adviseert de goedkoopste starttijd.
# Met 'stekker' krijgt het apparaat een schakelaar "Wacht op goed moment". De stekker
# staat altijd aan. Na het starten van de machine zet je die schakelaar aan (bijvoorbeeld
# met een knop): is het nu een goed moment, dan loopt de machine gewoon door; anders gaat
# de stekker uit en zet Home EMS hem weer aan bij zon, het beste venster, of uiterlijk zo
# dat hij klaar is voor 'klaar_voor'. Is later klaar duidelijk beter, dan vraagt Home EMS
# het eerst (event home_ems_appliance, action "ask"). 'max_wachten' (uren) is optioneel.
# - naam: Vaatwasser
#   kwh: 1.1
#   duur: 2.5
#   klaar_voor: "17:00"
#   stekker: switch.vaatwasser
"""
BEDROOMS_EXAMPLE = """\
# Radiatorthermostaten in de slaapkamers (alleen een klep; warm water stroomt als de woonkamer vraagt).
# - entiteit: climate.slaapkamer_1
#   naam: Slaapkamer 1
#   doel: 17
#   bedtijd: "20:00"
"""

# options (v0.12): battery reserve guard (own screen). Charges a battery that feeds a
# backup output from the grid before it runs empty; see reserve.py
OPT_RESERVE_SOC = "reserve_soc_entity"                 # state of charge sensor (%)
OPT_RESERVE_EXTERNAL = "reserve_external_control"      # switch: battery under external (Modbus) control
OPT_RESERVE_FORCE_MODE = "reserve_force_mode"          # select: forced mode (standby / charge)
OPT_RESERVE_POWER_ENTITY = "reserve_charge_power_entity"   # number: forced charge power (W)
OPT_RESERVE_TARGET_ENTITY = "reserve_charge_to_entity"     # number: charge to state of charge (%), optional
OPT_RESERVE_GRID = "reserve_grid_sensors"              # sensors that must report (grid meter), optional
OPT_RESERVE_HOLD = "reserve_hold_entities"             # numbers set to 0 while charging (e.g. max discharge
                                                       # of the other battery), restored afterwards
OPT_RESERVE_START = "reserve_start_soc"
OPT_RESERVE_STOP = "reserve_stop_soc"
OPT_RESERVE_POWER = "reserve_charge_power_w"
OPT_RESERVE_CHARGE_OPTION = "reserve_charge_option"    # option of the forced mode select that charges
OPT_RESERVE_STANDBY_OPTION = "reserve_standby_option"  # ... and that stops
RESERVE_DEFAULTS = {
    OPT_RESERVE_START: 15,
    OPT_RESERVE_STOP: 24,
    OPT_RESERVE_POWER: 1000,
    OPT_RESERVE_CHARGE_OPTION: "charge",
    OPT_RESERVE_STANDBY_OPTION: "standby",
}
RESERVE_ENTITIES = (OPT_RESERVE_SOC, OPT_RESERVE_EXTERNAL, OPT_RESERVE_FORCE_MODE,
                    OPT_RESERVE_POWER_ENTITY, OPT_RESERVE_TARGET_ENTITY, OPT_RESERVE_GRID,
                    OPT_RESERVE_HOLD)
RESERVE_OPTIONS = (*RESERVE_ENTITIES, *RESERVE_DEFAULTS)

OVERVIEW_REFRESH = timedelta(hours=1)

# overview status (sensor "Overview status")
OVERVIEW_OK = "ok"
OVERVIEW_NOT_CONFIGURED = "not_configured"
OVERVIEW_NO_DATA = "no_statistics"
OVERVIEW_BAD_SETTINGS = "invalid_cost_settings"
OVERVIEW_STATUSES = [OVERVIEW_OK, OVERVIEW_NOT_CONFIGURED, OVERVIEW_NO_DATA, OVERVIEW_BAD_SETTINGS]

WEATHER_REFRESH = timedelta(minutes=30)
REPLAN_INTERVAL = timedelta(minutes=5)

# planner status (sensor "Planner status")
PLAN_OK = "ok"
PLAN_NO_TEMPERATURES = "no_temperature_forecast"
PLAN_NO_PRICES = "no_price_data"
PLAN_STATUSES = [PLAN_OK, PLAN_NO_TEMPERATURES, PLAN_NO_PRICES]
