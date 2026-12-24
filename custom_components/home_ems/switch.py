"""Switches for Home EMS: the EMS itself, control (writing the target setpoint), the
planner with the house model (v0.11.1), the battery reserve guard (v0.12), per appliance
with a smart plug "wait for a good moment" (v0.13) and per battery "in use" (v0.14.1)."""
from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.const import STATE_OFF, STATE_ON, STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity
from homeassistant.util import dt as dt_util, slugify

from .coordinator import HomeEmsConfigEntry
from .entity import HomeEmsEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: HomeEmsConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    # not for the battery the reserve guards: it carries the backup port, so it may not
    # disappear without a notice
    coordinator = entry.runtime_data
    reserve_battery = coordinator.reserve_battery()
    registry = er.async_get(hass)
    batteries = [BatteryInUseSwitch(coordinator, e, r.id if (r := registry.async_get(e)) else e)
                 for e in coordinator.battery_entities() if e != reserve_battery]
    async_add_entities([EmsEnabledSwitch(entry.runtime_data, "ems_enabled"),
                        ControlSwitch(entry.runtime_data, "control"),
                        PlannerModelSwitch(entry.runtime_data, "planner_model"),
                        ReserveSwitch(entry.runtime_data, "battery_reserve")]
                       + [ApplianceWaitSwitch(entry.runtime_data, a.name)
                          for a in entry.runtime_data.appliances() if a.plug]
                       + batteries)


class EmsEnabledSwitch(HomeEmsEntity, SwitchEntity, RestoreEntity):
    """Off = the EMS has no target and the thermostat schedule leads. Survives a restart."""

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        if (last := await self.async_get_last_state()) is not None:
            self.coordinator.set_enabled(last.state != STATE_OFF)

    @property
    def is_on(self) -> bool:
        return self.coordinator.enabled

    async def async_turn_on(self, **kwargs: Any) -> None:
        self.coordinator.set_enabled(True)
        await self.coordinator.async_request_refresh()

    async def async_turn_off(self, **kwargs: Any) -> None:
        # with control on, the next update writes the comfort setpoint once
        self.coordinator.set_enabled(False)
        await self.coordinator.async_request_refresh()


class ControlSwitch(HomeEmsEntity, SwitchEntity, RestoreEntity):
    """On = Home EMS writes its target setpoint to the living room thermostat.
    Off by default; restored after a restart (without writing anything)."""

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        if (last := await self.async_get_last_state()) is not None:
            await self.coordinator.async_set_control(last.state == STATE_ON, restore=True)

    @property
    def is_on(self) -> bool:
        return self.coordinator.control

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.coordinator.async_set_control(True)
        await self.coordinator.async_request_refresh()

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.coordinator.async_set_control(False)


class PlannerModelSwitch(HomeEmsEntity, SwitchEntity, RestoreEntity):
    """On = the planner with the house model steers; off = it only shows its plan and the
    old planner steers. Off by default; restored after a restart. Switching takes effect at
    once (a new plan is made), without reloading the integration."""

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        if (last := await self.async_get_last_state()) is not None:
            self.coordinator.set_planner_model(last.state == STATE_ON, replan=False)

    @property
    def is_on(self) -> bool:
        return self.coordinator.planner_model

    async def async_turn_on(self, **kwargs: Any) -> None:
        self.coordinator.set_planner_model(True)
        await self.coordinator.async_request_refresh()

    async def async_turn_off(self, **kwargs: Any) -> None:
        self.coordinator.set_planner_model(False)
        await self.coordinator.async_request_refresh()


class ReserveSwitch(HomeEmsEntity, SwitchEntity, RestoreEntity):
    """On = Home EMS charges the backup battery from the grid before it runs empty (v0.12).
    Off by default; restored after a restart. Off during a charge stops the charge."""

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        if (last := await self.async_get_last_state()) is not None:
            await self.coordinator.async_set_reserve(last.state == STATE_ON, restore=True)

    @property
    def is_on(self) -> bool:
        return self.coordinator.reserve_on

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.coordinator.async_set_reserve(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.coordinator.async_set_reserve(False)


class ApplianceWaitSwitch(HomeEmsEntity, SwitchEntity):
    """On = the appliance waits for a good moment: Home EMS turned its plug off and turns it
    on again at the first of solar, the best window, the deadline or the longest wait (v0.13).
    Off by hand = start now. The waiting state is kept in the Home EMS store."""

    _attr_translation_key = "appliance_wait"

    def __init__(self, coordinator, name: str) -> None:
        super().__init__(coordinator, f"appliance_wait_{slugify(name)}")
        self._attr_translation_key = "appliance_wait"
        self._attr_translation_placeholders = {"name": name}
        self._name = name

    @property
    def is_on(self) -> bool:
        return self._name in self.coordinator.appliance_waiting

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        c = self.coordinator
        since = c.appliance_waiting.get(self._name)
        decision = c.appliance_decisions.get(self._name)
        advice = next((a for a in c.appliance_advice if a.name == self._name), None)
        return {
            "waiting_since": dt_util.as_local(since).isoformat() if since else None,
            "status": decision.detail if decision else None,
            "last_start_reason": decision.reason if decision and decision.start else None,
            "best_start": dt_util.as_local(advice.start).isoformat()
            if advice and advice.start else None,
            "question_open": self._name in c.appliance_questions,
            "later_agreed_until": dt_util.as_local(c.appliance_later[self._name]).isoformat()
            if self._name in c.appliance_later else None,
        }

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.coordinator.async_arm_appliance(self._name, True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.coordinator.async_arm_appliance(self._name, False)


class BatteryInUseSwitch(HomeEmsEntity, SwitchEntity):
    """Off = this battery is switched off on purpose, such as for the winter: no notice about
    its missing sensors (v0.14.1). It does not switch the battery itself: one that is off is
    not on the network, so it can only be turned on by hand. On by default; kept in the Home
    EMS store."""

    def __init__(self, coordinator, entity_id: str, key: str) -> None:
        # the registry id of the power sensor: the switch stays the same when it is renamed
        super().__init__(coordinator, f"battery_in_use_{slugify(key)}")
        self._attr_translation_key = "battery_in_use"
        self._attr_translation_placeholders = {"name": coordinator.battery_name(entity_id)}
        self._battery = entity_id

    @property
    def is_on(self) -> bool:
        return self._battery not in self.coordinator.batteries_off

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        state = self.hass.states.get(self._battery)
        return {
            "power_sensor": self._battery,
            "reporting": state is not None
            and state.state not in (STATE_UNAVAILABLE, STATE_UNKNOWN),
        }

    async def async_turn_on(self, **kwargs: Any) -> None:
        self.coordinator.set_battery_in_use(self._battery, True)
        await self.coordinator.async_request_refresh()

    async def async_turn_off(self, **kwargs: Any) -> None:
        self.coordinator.set_battery_in_use(self._battery, False)
        await self.coordinator.async_request_refresh()
