"""Derived OVUM MIRA readings and energy accounting."""

from dataclasses import dataclass
from datetime import datetime, time
import math
from typing import Final

WATT_SECONDS_PER_KWH: Final = 3_600_000
MAX_SAMPLE_GAP: Final = 60

POWER_KEYS: Final = ("ovum_wp_aufnahmeleistung", "ovum_wp_heizleistung")
TOTAL_KEYS: Final = ("ovum_wp_energie_el", "ovum_wp_energie_th")
PERIOD_KEYS: Final = (
    ("ovum_strom_taeglich", "ovum_strom_monatlich", "ovum_strom_jaehrlich"),
    ("ovum_waerme_taeglich", "ovum_waerme_monatlich", "ovum_waerme_jaehrlich"),
)
ENERGY_KEYS: Final = frozenset((*TOTAL_KEYS, *PERIOD_KEYS[0], *PERIOD_KEYS[1]))

STATUS: Final = {
    0: "Störung", 1: "Inverter offline", 3: "Sperrzeit", 4: "Ölvorwärmung",
    5: "Bereit", 6: "Start", 7: "Warmwasser", 8: "Heizen", 9: "Kühlen",
    10: "Abtauen", 11: "Manuelles Abtauen", 12: "Stop",
    13: "Unter Einsatzgrenze", 14: "Inverter-Reset",
}
PV_MODES: Final = {0: "Neutral", 1: "Erhoehen", 2: "Reduzieren"}


@dataclass(frozen=True)
class Metric:
    key: str
    name: str
    legacy_platform: str
    legacy_entity_id: str | None = None
    kind: str = "ratio"


METRICS: Final = (
    Metric("ovum_wp_status_text", "Status", "template", kind="status"),
    Metric("ovum_pv_modus", "PV-Modus", "template", kind="status"),
    Metric("ovum_spreizung", "Spreizung", "template", kind="difference"),
    Metric("ovum_cop_aktuell", "COP aktuell", "template"),
    Metric("ovum_cop_taeglich", "COP täglich", "template"),
    Metric("ovum_jaz_jahr", "JAZ laufendes Jahr", "template"),
    Metric(TOTAL_KEYS[0], "Stromverbrauch", "integration", kind="total"),
    Metric(TOTAL_KEYS[1], "Wärmemenge", "integration", kind="total"),
    Metric(PERIOD_KEYS[0][0], "Strom täglich", "utility_meter", "sensor.wp_strom_taeglich", "period"),
    Metric(PERIOD_KEYS[0][1], "Strom monatlich", "utility_meter", "sensor.wp_strom_monatlich", "period"),
    Metric(PERIOD_KEYS[0][2], "Strom jährlich", "utility_meter", "sensor.wp_strom_jaehrlich", "period"),
    Metric(PERIOD_KEYS[1][0], "Wärme täglich", "utility_meter", "sensor.wp_waerme_taeglich", "period"),
    Metric(PERIOD_KEYS[1][1], "Wärme monatlich", "utility_meter", "sensor.wp_waerme_monatlich", "period"),
    Metric(PERIOD_KEYS[1][2], "Wärme jährlich", "utility_meter", "sensor.wp_waerme_jaehrlich", "period"),
)


def period_keys(now: datetime) -> tuple[str, str, str]:
    """Return dates in Home Assistant's local calendar."""
    day = now.date().isoformat()
    return day, day[:7], day[:4]


def number(value: object) -> float | None:
    """Return a finite value from restore data."""
    try:
        numeric = float(str(value))
    except ValueError:
        return None
    return numeric if math.isfinite(numeric) else None


class EnergyLedger:
    """Integrate measured power and keep totals for local calendar periods."""

    def __init__(
        self,
        now: datetime,
        totals: list[float | None],
        subtotals: list[list[float | None]],
        keys: tuple[str, str, str],
    ) -> None:
        self.totals = totals
        self.subtotals = subtotals
        self.keys = keys
        self.last_sample: tuple[datetime, tuple[float | None, float | None]] | None = None
        self.advance(now, (None, None))

    def advance(
        self, now: datetime, power: tuple[float | None, float | None]
    ) -> None:
        """Integrate the previous sample without extrapolating across outages."""
        keys = period_keys(now)
        seconds = new_period_seconds = 0.0
        previous_power: tuple[float | None, float | None] = (None, None)
        if self.last_sample is not None:
            previous, previous_power = self.last_sample
            elapsed = now.timestamp() - previous.timestamp()
            if 0 < elapsed <= MAX_SAMPLE_GAP:
                seconds = elapsed
                midnight = datetime.combine(now.date(), time.min, tzinfo=now.tzinfo)
                new_period_seconds = min(seconds, max(0.0, now.timestamp() - midnight.timestamp()))

        for channel, watts in enumerate(previous_power):
            valid = watts is not None and power[channel] is not None
            total = self.totals[channel]
            if valid and total is not None:
                self.totals[channel] = total + watts * seconds / WATT_SECONDS_PER_KWH
            for index, key in enumerate(keys):
                changed = key != self.keys[index]
                subtotal = 0.0 if changed else self.subtotals[channel][index]
                if valid and watts > 0 and subtotal is not None:
                    duration = new_period_seconds if changed else seconds
                    subtotal += watts * duration / WATT_SECONDS_PER_KWH
                self.subtotals[channel][index] = subtotal
        self.keys = keys
        self.last_sample = now, power

    def as_dict(self) -> dict:
        """Serialize energy independently of entity names and availability."""
        return {
            "totals": self.totals.copy(),
            "subtotals": [values.copy() for values in self.subtotals],
            "keys": list(self.keys),
        }


def ratio(heat: float | None, electricity: float | None, minimum: float) -> float | None:
    if heat is None or electricity is None:
        return None
    return round(heat / electricity, 2) if electricity > minimum else 0


def derived_values(readings: dict, ledger: EnergyLedger) -> dict:
    """Build the published snapshot from raw values and the ledger."""
    status = readings.get("ovum_wp_status_code")
    pv = readings.get("ovum_ems_pvstatus")
    inlet = readings.get("ovum_wp_eintritt")
    outlet = readings.get("ovum_wp_austritt")
    electricity, heat = (readings.get(key) for key in POWER_KEYS)
    electric_periods, heat_periods = ledger.subtotals
    values = {
        "ovum_wp_status_text": STATUS.get(status, f"Unbekannt ({status})") if status is not None else None,
        "ovum_pv_modus": PV_MODES.get(pv, "Unbekannt") if pv is not None else None,
        "ovum_spreizung": round(outlet - inlet, 1) if inlet is not None and outlet is not None else None,
        "ovum_cop_aktuell": ratio(heat, electricity, 200),
        "ovum_cop_taeglich": ratio(heat_periods[0], electric_periods[0], 0.2),
        "ovum_jaz_jahr": ratio(heat_periods[2], electric_periods[2], 10),
    }
    values.update(zip(TOTAL_KEYS, ledger.totals, strict=True))
    for keys, values_for_period in zip(PERIOD_KEYS, ledger.subtotals, strict=True):
        values.update(zip(keys, values_for_period, strict=True))
    for key in ENERGY_KEYS:
        if values[key] is not None:
            values[key] = round(values[key], 3)
    return values
