"""Watching tado and the sensors (v0.10.10, pure logic, no Home Assistant imports).

Things Home EMS cannot fix but should notice:

- the living room thermostat drops out of Home Assistant. On 10/11 Nov 2026 it came and
  went every few minutes for eight hours, so a notice that disappears as soon as the
  thermostat is back for a moment came and went with it. An outage now ends only after the
  thermostat has been reachable for a while, and it is reported once it adds up to some
  minutes of being away;
- the thermostat asks for heat (setpoint above the room) but the heat pump does not run.
  On 11 Nov at 02:50 the setpoint 18.8 arrived with the room at 18.3, and the heat pump
  only started an hour later: tado did not pass the demand on;
- a configured sensor does not exist (any more) or gives nothing (v0.14). In December 2026
  the heat output was gone for eight days and the battery sensors had new names: the control
  went on, but on half the picture, and nothing said so.

`PowerSource` picks between the main and the backup sensors for the heat pump power.
"""
from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta

RAISE, CLEAR = "raise", "clear"
MAX_STEP = timedelta(minutes=5)   # a longer gap between updates (a restart) counts as this


@dataclass
class OutageWatch:
    """Outages of the thermostat: report once it was away `alert_after` in total, end it
    after it has been back `clear_after` without a break."""

    alert_after: timedelta = timedelta(minutes=10)
    clear_after: timedelta = timedelta(minutes=30)
    since: datetime | None = None          # start of the outage
    away: timedelta = timedelta(0)         # time away during the outage
    back_since: datetime | None = None
    last: datetime | None = None
    alert: bool = False

    def update(self, reachable: bool, now: datetime, armed: bool = True) -> str | None:
        """`armed`: a notice may be raised (control is on). Returns RAISE, CLEAR or None."""
        step = min(now - self.last, MAX_STEP) if self.last is not None else timedelta(0)
        self.last = now
        if not reachable:
            if self.since is None:
                self.since, self.away = now, timedelta(0)
            self.away += step
            self.back_since = None
            if armed and not self.alert and self.away >= self.alert_after:
                self.alert = True
                return RAISE
            return None
        if self.since is None:
            return None
        if self.back_since is None:
            self.back_since = now
        if now - self.back_since >= self.clear_after:
            self.since, self.away, self.back_since = None, timedelta(0), None
            if self.alert:
                self.alert = False
                return CLEAR
        return None


@dataclass
class DemandWatch:
    """The thermostat asks for heat but the heat pump does not run for `after`."""

    after: timedelta = timedelta(minutes=30)
    since: datetime | None = None
    alert: bool = False

    def update(self, asking: bool, running: bool | None, now: datetime) -> str | None:
        """`asking`: control on, thermostat reachable and its setpoint above the room."""
        if asking and running is False:
            if self.since is None:
                self.since = now
            if not self.alert and now - self.since >= self.after:
                self.alert = True
                return RAISE
            return None
        self.since = None
        if self.alert and (running or not asking):
            self.alert = False
            return CLEAR
        return None


MISSING, UNAVAILABLE, NO_VALUE = "missing", "unavailable", "no_value"
SENSOR_ALERT = timedelta(minutes=30)      # a problem is reported after this long
SENSOR_CLEAR = timedelta(minutes=30)      # and over after this long without it


@dataclass
class SensorWatch:
    """One `OutageWatch` per configured entity: a short dropout (a restart, a reload of an
    integration) is not reported, a sensor that comes and goes is reported once."""

    watches: dict[str, OutageWatch] = field(default_factory=dict)
    problems: dict[str, str] = field(default_factory=dict)    # wrong now: entity -> problem
    reported: dict[str, str] = field(default_factory=dict)    # wrong for long enough

    def update(self, found: Mapping[str, str | None], now: datetime,
               alert_after: Mapping[str, timedelta] | None = None) -> bool:
        """`found`: every watched entity with its problem (None = fine). Returns True when
        the reported entities or their problems changed."""
        before = dict(self.reported)
        for entity in set(self.watches) - set(found):   # no longer configured
            del self.watches[entity]
            self.reported.pop(entity, None)
        self.problems = {e: p for e, p in found.items() if p is not None}
        for entity, problem in found.items():
            watch = self.watches.setdefault(entity, OutageWatch(
                alert_after=(alert_after or {}).get(entity, SENSOR_ALERT), clear_after=SENSOR_CLEAR))
            event = watch.update(problem is None, now)
            if event == CLEAR:
                self.reported.pop(entity, None)
            elif watch.alert and problem is not None:
                self.reported[entity] = problem
        return self.reported != before

    def since(self, entity: str) -> datetime | None:
        watch = self.watches.get(entity)
        return watch.since if watch else None


def resting(batteries: Sequence[str], off: Collection[str], reserve_battery: str | None,
            held_back: Sequence[str]) -> set[str]:
    """The entities that may be silent because their battery is switched off on purpose
    (v0.14.1), such as for the winter: its power sensor, and the discharge limits that are
    held back during a reserve charge once no battery other than the reserve battery is in
    use. The reserve battery itself can never be marked as off."""
    others = [b for b in batteries if b != reserve_battery]
    out = {b for b in others if b in off}
    if others and len(out) == len(set(others)):
        out.update(held_back)
    return out


MAIN, BACKUP = "main", "backup"


@dataclass
class PowerSource:
    """The heat pump power: the sum of the main sensors, or of the backup sensors while not
    all of the main ones report. Back to the main sensors only after they have all been
    there for `back_after` (no hopping between a cloud and a local reading)."""

    back_after: timedelta = timedelta(minutes=5)
    source: str = MAIN
    main_since: datetime | None = None
    complete: bool = False      # every sensor of the chosen source reports

    def pick(self, main: Sequence[float | None], backup: Sequence[float | None],
             now: datetime) -> float | None:
        main_ok = bool(main) and None not in main
        backup_ok = bool(backup) and None not in backup
        if not main_ok:
            self.main_since = None
        elif self.main_since is None:
            self.main_since = now
        if self.source == MAIN:
            if not main_ok and backup_ok:
                self.source = BACKUP
        elif main_ok and (not backup_ok or now - self.main_since >= self.back_after):
            self.source = MAIN
        elif not main_ok and not backup_ok:
            self.source = MAIN   # neither is complete: what the main sensors still give
        values = backup if self.source == BACKUP else main
        self.complete = backup_ok if self.source == BACKUP else main_ok
        known = [v for v in values if v is not None]
        if not known:
            known = [v for v in backup if v is not None]
        return sum(known) if known else None
