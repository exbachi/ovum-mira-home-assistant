"""Expose the OVUM MIRA holding registers as Home Assistant sensors."""

import asyncio
from datetime import timedelta
import logging

from modbus_connection import ModbusError

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.const import EntityCategory, UnitOfPower, UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity, DataUpdateCoordinator

from . import OvumConfigEntry, ovum_device_info, sensor_unique_id
from .metrics_sensor import async_metrics
from .registers import REGISTERS, Register, read_register

_LOGGER = logging.getLogger(__name__)
PARALLEL_UPDATES = 0

type Readings = dict[str, int | float | None]


async def async_setup_entry(
    hass: HomeAssistant, entry: OvumConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    """Group reads by the polling intervals from the YAML setup."""
    coordinators = {
        interval: OvumCoordinator(hass, entry, interval)
        for interval in sorted({register.interval for register in REGISTERS})
    }
    await asyncio.gather(
        *(coordinator.async_refresh() for coordinator in coordinators.values())
    )
    entities = [
        OvumSensor(coordinators[register.interval], entry, register)
        for register in REGISTERS
    ]
    async_add_entities([*entities, *await async_metrics(hass, entry, coordinators)])


class OvumCoordinator(DataUpdateCoordinator[Readings]):
    """Poll a group without letting one unavailable register hide its peers."""

    def __init__(
        self, hass: HomeAssistant, entry: OvumConfigEntry, interval: int
    ) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"OVUM MIRA ({interval} s)",
            update_interval=timedelta(seconds=interval),
            always_update=interval == 15,
        )
        self.units = entry.runtime_data
        self.registers = tuple(
            register for register in REGISTERS if register.interval == interval
        )

    async def _async_update_data(self) -> Readings:
        values: Readings = {}
        for register in self.registers:
            try:
                value = await read_register(self.units[register.unit_id], register)
            except ModbusError as err:
                _LOGGER.debug(
                    "Reading OVUM unit %s register %s failed: %s",
                    register.unit_id,
                    register.address,
                    err,
                )
                value = None
            values[register.legacy_id] = value
        return values


class OvumSensor(CoordinatorEntity[OvumCoordinator], SensorEntity):
    """One read-only OVUM measurement or status value."""

    _attr_has_entity_name = True

    def __init__(
        self, coordinator: OvumCoordinator, entry: OvumConfigEntry, register: Register
    ) -> None:
        super().__init__(coordinator)
        self._key = register.legacy_id
        self._attr_unique_id = sensor_unique_id(entry, self._key)
        self._attr_name = register.name
        self._attr_device_info = ovum_device_info(entry)
        if register.diagnostic:
            self._attr_entity_category = EntityCategory.DIAGNOSTIC
        if register.device_class == "temperature":
            self._attr_device_class = SensorDeviceClass.TEMPERATURE
            self._attr_native_unit_of_measurement = UnitOfTemperature.CELSIUS
        elif register.device_class == "power":
            self._attr_device_class = SensorDeviceClass.POWER
            self._attr_native_unit_of_measurement = UnitOfPower.WATT
        if register.measurement:
            self._attr_state_class = SensorStateClass.MEASUREMENT
        self._attr_suggested_display_precision = register.precision

    @property
    def available(self) -> bool:
        return super().available and self.native_value is not None

    @property
    def native_value(self) -> int | float | None:
        if self.coordinator.data is None:
            return None
        return self.coordinator.data.get(self._key)
