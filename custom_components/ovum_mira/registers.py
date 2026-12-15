"""Holding registers used by the existing OVUM MIRA setup."""

from dataclasses import dataclass
import logging
import math
import struct
from typing import Final

from modbus_connection import ModbusError, ModbusUnit

HSM: Final = 110
WPM: Final = 111
_LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True, kw_only=True)
class Register:
    """Definition of one measured or reported value."""

    legacy_id: str
    name: str
    unit_id: int
    address: int
    interval: int
    precision: int | None = None
    device_class: str | None = None
    measurement: bool = False
    words: int = 2
    scale: int = 1
    diagnostic: bool = False


REGISTERS: Final = (
    Register(legacy_id="ovum_ww_oben",
             name="Warmwasser Speicher oben", unit_id=HSM, address=55007,
             interval=30, precision=1, device_class="temperature", measurement=True),
    Register(legacy_id="ovum_ww_unten",
             name="Warmwasser Speicher unten", unit_id=HSM, address=55009,
             interval=30, precision=1, device_class="temperature", measurement=True),
    Register(legacy_id="ovum_ww_soll_aktiv",
             name="Warmwasser Sollwert aktiv", unit_id=HSM, address=55004,
             interval=60, precision=1, device_class="temperature"),
    Register(legacy_id="ovum_ww_soll_param",
             name="Warmwasser Sollwert Einstellung", unit_id=HSM, address=55001,
             interval=300, precision=0, device_class="temperature", words=1,
             diagnostic=True),
    Register(legacy_id="ovum_ww_soll_pv",
             name="Warmwasser PV-Sollwert", unit_id=HSM, address=55002,
             interval=300, precision=0, device_class="temperature", words=1,
             diagnostic=True),
    Register(legacy_id="ovum_puffer_unten",
             name="Heizpuffer unten", unit_id=HSM, address=55028,
             interval=30, precision=1, device_class="temperature", measurement=True),
    Register(legacy_id="ovum_ems_pvstatus",
             name="PV-Status Vorgabe", unit_id=HSM, address=55070, interval=30, words=1,
             diagnostic=True),
    Register(legacy_id="ovum_aussentemp",
             name="Aussentemperatur", unit_id=HSM, address=56048,
             interval=60, precision=1, device_class="temperature", measurement=True),
    Register(legacy_id="ovum_hk1_soll",
             name="HK1 Vorlauf Sollwert", unit_id=HSM, address=56053,
             interval=30, precision=1, device_class="temperature"),
    Register(legacy_id="ovum_hk1_ist",
             name="HK1 Vorlauf Istwert", unit_id=HSM, address=56055,
             interval=30, precision=1, device_class="temperature", measurement=True),
    Register(legacy_id="ovum_wp_aufnahmeleistung",
             name="Aufnahmeleistung", unit_id=WPM, address=56021, interval=15,
             precision=0, device_class="power", measurement=True, scale=1000),
    Register(legacy_id="ovum_wp_heizleistung",
             name="Heizleistung", unit_id=WPM, address=56023, interval=15,
             precision=0, device_class="power", measurement=True, scale=1000),
    Register(legacy_id="ovum_wp_status_code",
             name="Status Code", unit_id=WPM, address=56025, interval=15, words=1,
             diagnostic=True),
    Register(legacy_id="ovum_wp_eintritt",
             name="Eintritt Kondensator", unit_id=WPM, address=56026,
             interval=30, precision=1, device_class="temperature", measurement=True),
    Register(legacy_id="ovum_wp_austritt",
             name="Austritt Kondensator", unit_id=WPM, address=56028,
             interval=30, precision=1, device_class="temperature", measurement=True),
)


def configure_unit(unit: ModbusUnit) -> None:
    """Apply the existing timeout and request spacing to the shared link."""
    unit.require_timeout(5)
    unit.set_message_spacing(0.1)


async def read_register(unit: ModbusUnit, register: Register) -> int | float | None:
    """Read an un-swapped signed word or IEEE 754 value."""
    words = await unit.read_holding_registers(register.address, register.words)
    if len(words) != register.words:
        return None
    if register.words == 1:
        return struct.unpack(">h", struct.pack(">H", words[0]))[0]
    value = struct.unpack(">f", struct.pack(">HH", *words))[0] * register.scale
    if not math.isfinite(value):
        return None
    return round(value, register.precision)


async def read_device_text(unit: ModbusUnit, address: int, count: int) -> str | None:
    """Read an optional OVUM text field from holding registers."""
    try:
        words = await unit.read_holding_registers(address, count)
    except (ModbusError, OSError) as err:
        _LOGGER.debug(
            "Reading OVUM device information at register %s failed: %s", address, err
        )
        return None

    if len(words) != count:
        return None
    try:
        raw = struct.pack(f">{count}H", *words).split(b"\0", 1)[0]
        value = raw.decode("ascii").strip()
    except UnicodeDecodeError:
        return None
    return value if value and value.isprintable() else None
