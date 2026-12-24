"""Sensors for Home EMS."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import (
    PERCENTAGE,
    EntityCategory,
    UnitOfEnergy,
    UnitOfPower,
    UnitOfTemperature,
    UnitOfTime,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from .const import OVERVIEW_STATUSES, PLAN_STATUSES
from .executor import STATUSES as CONTROL_STATUSES
from .battery_season import ADVICES
from .reserve import STATUSES as RESERVE_STATUSES
from .coordinator import HomeEmsConfigEntry, HomeEmsCoordinator
from .entity import HomeEmsEntity
from .model import Advice
from .model_check import READINESS_STATES


@dataclass(frozen=True, kw_only=True)
class HomeEmsSensorDescription(SensorEntityDescription):
    value_fn: Callable[[HomeEmsCoordinator], Any]
    attrs_fn: Callable[[HomeEmsCoordinator], dict[str, Any]] | None = None


def _next_run(c: HomeEmsCoordinator):
    return c.plan.next_run(dt_util.now()) if c.plan else None


def _local(moment) -> str:
    """ISO time in the local time zone of Home Assistant (easier to read than UTC)."""
    return dt_util.as_local(moment).isoformat()


def _plan_attrs(c: HomeEmsCoordinator) -> dict[str, Any]:
    p = c.plan
    if p is None:
        return {"status": c.plan_status, "mode": "observation"}
    nxt = _next_run(c)
    return {
        "status": c.plan_status,
        "mode": "observation",
        "end": _local(nxt.end) if nxt else None,
        "reason": nxt.reason if nxt else None,
        "pv_share": round(nxt.pv_share, 2) if nxt else None,
        "horizon_end": _local(p.horizon_end),
        "run_hours": round(p.run_hours, 2),
        "heat_need_kwh": p.heat_need_kwh,
        "expected_cost": p.expected_cost,
        "baseline_cost": p.baseline_cost,
        "state_kwh": p.state_kwh,
        "gas_cost_per_kwh_heat": p.gas_cost_per_kwh_heat,
        "gas_cheaper_quarters": p.gas_cheaper_quarters,
        "made": _local(p.made),
        "runs": [r.to_dict() | {"start": _local(r.start), "end": _local(r.end)} for r in p.runs],
        "model": p.model,
        **_model_attrs(c),
    }


def _model_attrs(c: HomeEmsCoordinator) -> dict[str, Any]:
    """The plan of the house model (v0.11), also while it only shows: its runs and the
    predicted living room temperature per hour."""
    m = c.model_plan
    if m is None:
        return {"model_runs": [], "predicted": [], **_learned_attrs(c)}
    return {
        "model_runs": [{"start": _local(r.start), "end": _local(r.end), "reason": r.reason,
                        "heat_kwh": round(r.heat_kwh, 2), "cost": round(r.cost, 3)} for r in m.runs],
        "predicted": [{"start": _local(t), "temp": v} for t, v in m.predicted if t.minute == 0],
        **_learned_attrs(c),
    }


def _learned_attrs(c: HomeEmsCoordinator) -> dict[str, Any]:
    """What Home EMS learned about the heat pump: per outdoor temperature (middle of a 2 C
    bucket) the COP and the heat while running, with the hours of running behind it."""
    out = []
    for key in sorted(c.learner.buckets):
        b = c.learner.buckets[key]
        if b.hours > 0 and b.el_kwh > 0:
            out.append({"outside": key * 2 + 1, "cop": round(b.heat_kwh / b.el_kwh, 2),
                        "heat_kw": round(b.heat_kwh / b.hours, 2), "hours": round(b.hours, 1)})
    return {"learned": out}


def _target_attrs(c: HomeEmsCoordinator) -> dict[str, Any]:
    t = c.target
    current = c.current_setpoint()
    return {
        "mode": "control" if c.control else "shadow",
        "source": t.source if t else None,
        "reason": t.reason if t else None,
        "current_setpoint": current,
        "would_write": t.differs_from(current) if t else False,
        "boost": t.boost if t else None,
        "boost_k": t.boost_k if t else 0.0,
        "ceiling": c.arbiter_settings().run_ceiling,
        "night": c.night_now(),
    }


def _this_year(c: HomeEmsCoordinator) -> dict[str, Any] | None:
    """The settlement year (contract year) that contains today."""
    today = dt_util.now().date()
    return next((y.as_dict() for y in c.overview if y.start <= today <= y.end), None)


def _this_month(c: HomeEmsCoordinator) -> dict[str, Any] | None:
    year = _this_year(c)
    return next((m for m in year["months"] if m["status"] == "running"), None) if year else None


def _year_attrs(c: HomeEmsCoordinator) -> dict[str, Any]:
    year = _this_year(c)
    if year is None:
        return {"status": c.overview_status}
    summary = {k: v for k, v in year.items() if k != "months"}
    return summary | {
        "status": c.overview_status,
        "months": year["months"],
        "years": [{k: v for k, v in y.as_dict().items() if k != "months"} for y in c.overview],
    }


SENSORS: tuple[HomeEmsSensorDescription, ...] = (
    # --- energy and cost overview (v0.4)
    HomeEmsSensorDescription(
        key="overview_status",
        device_class=SensorDeviceClass.ENUM,
        options=OVERVIEW_STATUSES,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda c: c.overview_status,
        # days with a glitch in a statistic (left out), so they can be checked
        attrs_fn=lambda c: {"skipped_days_count": len(c.overview_skipped),
                            "skipped_days": c.overview_skipped[:30]},
    ),
    HomeEmsSensorDescription(
        key="year_cost_expected",
        device_class=SensorDeviceClass.MONETARY,
        native_unit_of_measurement="EUR",
        suggested_display_precision=0,
        value_fn=lambda c: y["costs"] if (y := _this_year(c)) else None,
        attrs_fn=_year_attrs,
    ),
    HomeEmsSensorDescription(
        key="settlement_expected",
        device_class=SensorDeviceClass.MONETARY,
        native_unit_of_measurement="EUR",
        suggested_display_precision=0,
        value_fn=lambda c: y["expected_settlement"] if (y := _this_year(c)) else None,
        attrs_fn=lambda c: {k: y[k] for k in ("advances", "costs", "cashback", "ev_refund", "net_costs")}
        if (y := _this_year(c)) else {},
    ),
    HomeEmsSensorDescription(
        key="month_cost_expected",
        device_class=SensorDeviceClass.MONETARY,
        native_unit_of_measurement="EUR",
        suggested_display_precision=0,
        value_fn=lambda c: m["total"] if (m := _this_month(c)) else None,
        attrs_fn=lambda c: _this_month(c) or {},
    ),
    HomeEmsSensorDescription(
        key="own_use_year",
        native_unit_of_measurement=PERCENTAGE,
        suggested_display_precision=0,
        value_fn=lambda c: y["own_use_pct"] if (y := _this_year(c)) else None,
    ),
    HomeEmsSensorDescription(
        key="year_use_expected",
        device_class=SensorDeviceClass.ENERGY,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        suggested_display_precision=0,
        value_fn=lambda c: y["total_kwh"] if (y := _this_year(c)) else None,
        attrs_fn=lambda c: {k: y[k] for k in ("pv_kwh", "export_kwh", "import_kwh", "general_kwh",
                                               "heat_pump_kwh", "ev_kwh", "gas_m3")}
        if (y := _this_year(c)) else {},
    ),
    HomeEmsSensorDescription(
        key="advice",
        device_class=SensorDeviceClass.ENUM,
        options=[a.value for a in Advice],
        value_fn=lambda c: c.data.advice.value,
        attrs_fn=lambda c: {"reason": c.data.reason, "mode": "observation",
                            "setpoint_hint": c.data.setpoint_hint,
                            "plan_says_run": bool(c.plan and c.plan.running_now(dt_util.now()))},
    ),
    # --- arbiter in shadow mode (v0.5)
    HomeEmsSensorDescription(
        key="target_setpoint",
        device_class=SensorDeviceClass.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        value_fn=lambda c: c.target.setpoint if c.target else None,
        attrs_fn=_target_attrs,
    ),
    HomeEmsSensorDescription(
        key="negative_price_export_today",
        device_class=SensorDeviceClass.ENERGY,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        state_class=SensorStateClass.TOTAL_INCREASING,
        suggested_display_precision=2,
        value_fn=lambda c: round(c.tracker.stats.negative_price_export_kwh, 3),
    ),
    # --- PV curtailment and appliances (v0.8, shadow mode)
    HomeEmsSensorDescription(
        key="pv_curtail",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda c: len(c.curtail.off) if c.curtail else None,
        attrs_fn=lambda c: {"mode": "shadow", "off": list(c.curtail.off), "reason": c.curtail.reason,
                            "avoided_export_kwh_today": round(c.curtail_state.avoided_kwh, 3),
                            "avoided_cost_eur_today": round(c.curtail_state.avoided_eur, 3)}
        if c.curtail else {},
    ),
    HomeEmsSensorDescription(
        key="appliance_start",
        device_class=SensorDeviceClass.TIMESTAMP,
        value_fn=lambda c: c.appliance_advice[0].start if c.appliance_advice else None,
        attrs_fn=lambda c: {"mode": "shadow",
                            "appliances": [a.as_dict() for a in c.appliance_advice]},
    ),
    # --- bedrooms (v0.7, shadow mode)
    HomeEmsSensorDescription(
        key="bedrooms_open",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda c: sum(1 for r in c.room_targets if r.setpoint > c.bedroom_settings().min_temp)
        if c.room_targets else None,
        attrs_fn=lambda c: {"mode": "shadow", "rooms": [r.as_dict() for r in c.room_targets],
                            "needs_run": any(r.needs_run for r in c.room_targets)},
    ),
    # --- executor (v0.6)
    HomeEmsSensorDescription(
        key="control_status",
        device_class=SensorDeviceClass.ENUM,
        options=CONTROL_STATUSES,
        value_fn=lambda c: c.action.status if c.action else "off",
        attrs_fn=lambda c: {"reason": c.action.reason if c.action else None}
        | c.executor.to_dict(),
    ),
    # --- battery reserve guard (v0.12)
    HomeEmsSensorDescription(
        key="battery_reserve_status",
        device_class=SensorDeviceClass.ENUM,
        options=RESERVE_STATUSES,
        value_fn=lambda c: c.reserve_decision.status if c.reserve_decision else "off",
        attrs_fn=lambda c: {"reason": c.reserve_decision.reason if c.reserve_decision else None,
                            "start_soc": c.reserve_settings().start_soc,
                            "stop_soc": c.reserve_settings().stop_soc,
                            "charge_power_w": c.reserve_settings().power_w}
        | c.reserve.to_dict(),
    ),
    # --- switch a battery off for the winter, on again in spring (v0.14.1)
    HomeEmsSensorDescription(
        key="battery_season",
        device_class=SensorDeviceClass.ENUM,
        options=ADVICES,
        value_fn=lambda c: c.season_advice.state,
        attrs_fn=lambda c: {"batteries": [c.battery_name(e) for e in c.season_advice.given],
                            "solar_to_store_kwh_day": round(c.season_advice.surplus, 1)
                            if c.season_advice.surplus is not None else None},
    ),
    HomeEmsSensorDescription(
        key="setpoint_writes_today",
        state_class=SensorStateClass.TOTAL_INCREASING,
        value_fn=lambda c: c.tracker.stats.setpoint_writes,
    ),
    # --- day planner (v0.3)
    HomeEmsSensorDescription(
        key="planner_status",
        device_class=SensorDeviceClass.ENUM,
        options=PLAN_STATUSES,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda c: c.plan_status,
    ),
    HomeEmsSensorDescription(
        key="plan_next_run",
        device_class=SensorDeviceClass.TIMESTAMP,
        value_fn=lambda c: r.start if (r := _next_run(c)) else None,
        attrs_fn=_plan_attrs,
    ),
    HomeEmsSensorDescription(
        key="plan_heat_need",
        device_class=SensorDeviceClass.ENERGY,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        suggested_display_precision=1,
        value_fn=lambda c: c.plan.heat_need_kwh if c.plan else None,
    ),
    HomeEmsSensorDescription(
        key="plan_expected_cost",
        device_class=SensorDeviceClass.MONETARY,
        native_unit_of_measurement="EUR",
        suggested_display_precision=2,
        value_fn=lambda c: c.plan.expected_cost if c.plan else None,
        attrs_fn=lambda c: {"baseline_cost": c.plan.baseline_cost,
                            "savings": round(c.plan.savings, 3)} if c.plan else {},
    ),
    # checks on the planner with the house model before it steers (v0.12.2)
    HomeEmsSensorDescription(
        key="model_predicted_living",
        device_class=SensorDeviceClass.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        value_fn=lambda c: c.prediction_log.last_predicted,
        attrs_fn=lambda c: {"lead_hours": c.prediction_log.lead.total_seconds() / 3600},
    ),
    HomeEmsSensorDescription(
        key="model_prediction_error",
        # measured minus predicted; a difference, so no temperature device class
        native_unit_of_measurement=UnitOfTemperature.KELVIN,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=2,
        value_fn=lambda c: c.prediction_log.last_error,
        attrs_fn=lambda c: {"mean_abs_error_24h": c.prediction_log.mean_abs_error(),
                            "hours_compared": c.prediction_log.hours_compared(),
                            "max_error": c.prediction_log.max_error_k},
    ),
    HomeEmsSensorDescription(
        key="model_night_run_hours",
        device_class=SensorDeviceClass.DURATION,
        native_unit_of_measurement=UnitOfTime.HOURS,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=2,
        value_fn=lambda c: c.model_night_hours(),
        attrs_fn=lambda c: {"fixed_tariff": c.fixed_tariff(),
                            "all_night_hours": c.model_night_hours(early_only=False)},
    ),
    HomeEmsSensorDescription(
        key="model_learned_hours",
        device_class=SensorDeviceClass.DURATION,
        native_unit_of_measurement=UnitOfTime.HOURS,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        value_fn=lambda c: (c.learned_now() or {}).get("hours"),
        attrs_fn=lambda c: {k: v for k, v in (c.learned_now() or {}).items() if k != "hours"}
        | {"min_hours": c.learner.min_hours},
    ),
    HomeEmsSensorDescription(
        key="model_readiness",
        device_class=SensorDeviceClass.ENUM,
        options=READINESS_STATES,
        value_fn=lambda c: c.model_readiness().state,
        attrs_fn=lambda c: {"reasons": list(c.model_readiness().reasons)},
    ),
    HomeEmsSensorDescription(
        key="floor_margin",
        # temperature difference, so no temperature device class (HA would convert K to C)
        native_unit_of_measurement=UnitOfTemperature.KELVIN,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        value_fn=lambda c: c.data.floor_margin,
    ),
    HomeEmsSensorDescription(
        key="pv_surplus",
        device_class=SensorDeviceClass.POWER,
        native_unit_of_measurement=UnitOfPower.WATT,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda c: c.data.pv_surplus_w,
    ),
    HomeEmsSensorDescription(
        # 1 while the EMS advises starting a run, else 0; its 5-minute mean is the
        # share of time a run was advised, which the energy export can pick up.
        key="run_advised",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda c: int(c.data.advice is Advice.RUN),
    ),
    HomeEmsSensorDescription(
        key="runs_today",
        state_class=SensorStateClass.TOTAL_INCREASING,
        value_fn=lambda c: c.tracker.stats.runs,
    ),
    HomeEmsSensorDescription(
        key="short_runs_today",
        state_class=SensorStateClass.TOTAL_INCREASING,
        value_fn=lambda c: c.tracker.stats.short_runs,
    ),
    HomeEmsSensorDescription(
        key="unadvised_starts_today",
        state_class=SensorStateClass.TOTAL_INCREASING,
        value_fn=lambda c: c.tracker.stats.unadvised_starts,
    ),
    *(
        HomeEmsSensorDescription(
            key=key,
            device_class=SensorDeviceClass.DURATION,
            native_unit_of_measurement=UnitOfTime.MINUTES,
            state_class=SensorStateClass.TOTAL_INCREASING,
            suggested_display_precision=0,
            value_fn=lambda c, attr=attr: round(getattr(c.tracker.stats, attr), 1),
        )
        for key, attr in (
            ("advised_run_minutes_today", "advised_run_minutes"),
            ("running_minutes_today", "running_minutes"),
            ("pv_running_minutes_today", "pv_running_minutes"),
        )
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: HomeEmsConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    async_add_entities(HomeEmsSensor(coordinator, d) for d in SENSORS)


class HomeEmsSensor(HomeEmsEntity, SensorEntity):
    _unrecorded_attributes = frozenset({"runs", "months", "years", "skipped_days"})
    entity_description: HomeEmsSensorDescription

    def __init__(
        self, coordinator: HomeEmsCoordinator, description: HomeEmsSensorDescription
    ) -> None:
        super().__init__(coordinator, description.key)
        self.entity_description = description

    @property
    def native_value(self) -> Any:
        return self.entity_description.value_fn(self.coordinator)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        fn = self.entity_description.attrs_fn
        return fn(self.coordinator) if fn else None
