"""When to switch a battery off for the winter and on again in spring (v0.14.1, pure logic).

A plug-in battery without solar to store only costs standby power. What counts is the solar
left to store per day: what goes to the grid plus what the batteries charged, at most the
solar production (so charging from the grid does not look like sun). Averaged over two weeks,
because one sunny day says nothing about the season.

Advice, at most twice a year:

- switch off: October to January, below `off_below` kWh a day;
- switch on: February to August, from `on_above` kWh a day.

Anti-flap: the band between the two levels, the two seasons that do not overlap, and an
advice that has been given stays until the battery is switched or the other season starts.
"""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .overview import Usage

FINE, TURN_ON, TURN_OFF = "fine", "turn_on", "turn_off"
ADVICES = [FINE, TURN_ON, TURN_OFF]
OFF_MONTHS = frozenset({10, 11, 12, 1})
ON_MONTHS = frozenset(range(2, 9))


@dataclass(frozen=True)
class SeasonSettings:
    """Levels for batteries of about 5 kWh, next to one that stays on all year."""

    on_above: float = 5.0      # kWh a day
    off_below: float = 3.0
    window: int = 14           # days in the average
    min_days: int = 10         # of these days must have data


def solar_to_store(days: Mapping[date, Usage], today: date,
                   s: SeasonSettings = SeasonSettings()) -> float | None:
    """Average solar left to store (kWh a day) over the last full days; None without enough
    data. A day without any grid energy is a day without a meter, not a day without sun."""
    values = []
    for back in range(1, s.window + 1):
        u = days.get(today - timedelta(days=back))
        if u is None or (u.import_kwh <= 0 and u.export_kwh <= 0):
            continue
        values.append(max(u.export_kwh, 0.0) + min(max(u.bat_in_kwh, 0.0), max(u.pv_kwh, 0.0)))
    return sum(values) / len(values) if len(values) >= s.min_days else None


@dataclass
class SeasonAdvice:
    """The advice per battery; `given` survives a restart, so it is reported once."""

    given: dict[str, str] = field(default_factory=dict)   # battery -> TURN_ON or TURN_OFF
    surplus: float | None = None

    def update(self, in_use: Mapping[str, bool], surplus: float | None, today: date,
               s: SeasonSettings = SeasonSettings()) -> dict[str, str]:
        """`in_use`: every battery that may be switched off. Returns the new advice."""
        self.surplus = surplus
        self.settle(in_use, today)
        new: dict[str, str] = {}
        if surplus is None:
            return new
        for battery, on in in_use.items():
            if battery in self.given:
                continue
            if on and today.month in OFF_MONTHS and surplus < s.off_below:
                new[battery] = TURN_OFF
            elif not on and today.month in ON_MONTHS and surplus >= s.on_above:
                new[battery] = TURN_ON
        self.given.update(new)
        return new

    def settle(self, in_use: Mapping[str, bool], today: date) -> None:
        """Drop advice that was followed, that is out of season or for a battery that is gone."""
        for battery, advice in list(self.given.items()):
            months, wanted = (ON_MONTHS, True) if advice == TURN_ON else (OFF_MONTHS, False)
            if (battery not in in_use or in_use[battery] is wanted
                    or today.month not in months):
                del self.given[battery]

    @property
    def state(self) -> str:
        """One state for all batteries: the seasons do not overlap, so they never differ."""
        return next(iter(self.given.values()), FINE)

    def to_dict(self) -> dict[str, str]:
        return dict(self.given)

    @classmethod
    def from_dict(cls, data: object) -> SeasonAdvice:
        if not isinstance(data, Mapping):
            return cls()
        return cls(given={str(k): v for k, v in data.items() if v in (TURN_ON, TURN_OFF)})
