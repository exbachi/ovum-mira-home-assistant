"""OVUM MIRA integration using Home Assistant's shared Modbus TCP link."""

from modbus_connection import ModbusTcpParams, ModbusUnit

from homeassistant.components.modbus import async_get_unit
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST, CONF_PORT, Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity import entity_sources

from .registers import HSM, REGISTERS, WPM, configure_unit, read_device_text

DOMAIN = "ovum_mira"
CONF_MIGRATE = "migrate_yaml"
CONF_MIGRATE_METRICS = "migrate_metrics"
PLATFORMS = (Platform.SENSOR,)

type OvumConfigEntry = ConfigEntry[dict[int, ModbusUnit]]


def legacy_entity_ids(hass: HomeAssistant) -> dict[str, str]:
    """Find the YAML entities by their original unique IDs."""
    registry = er.async_get(hass)
    return {
        register.legacy_id: entity_id
        for register in REGISTERS
        if (entity_id := registry.async_get_entity_id(
            Platform.SENSOR, "modbus", register.legacy_id
        )) is not None
    }


def sensor_unique_id(entry: OvumConfigEntry, legacy_id: str) -> str:
    """Namespace the IDs so installations with multiple pumps can coexist."""
    return f"{entry.entry_id}_{legacy_id}"


def ovum_device_info(entry: OvumConfigEntry) -> dr.DeviceInfo:
    """Describe the device shared by Modbus and derived sensors."""
    return dr.DeviceInfo(
        identifiers={(DOMAIN, entry.entry_id)},
        name="OVUM MIRA",
        manufacturer="OVUM",
        model="MIRA",
    )


async def async_update_device_info(hass: HomeAssistant, entry: OvumConfigEntry) -> None:
    """Read the optional identity registers once per config-entry load."""
    registry = dr.async_get(hass)
    parent = registry.async_get_or_create_from_info(
        config_entry_id=entry.entry_id, device_info=ovum_device_info(entry)
    )
    for unit_id in (HSM, WPM):
        unit = entry.runtime_data[unit_id]
        # SYS_TYPE, SYS_SNRKEY and software version use null-padded ASCII words.
        model_id = await read_device_text(unit, 56000, 10)
        serial_number = await read_device_text(unit, 56010, 10)
        sw_version = await read_device_text(unit, 20, 4)
        if not (model_id or serial_number or sw_version):
            continue

        if unit_id == HSM:
            info = ovum_device_info(entry)
        else:
            info = dr.DeviceInfo(
                identifiers={(DOMAIN, f"{entry.entry_id}_wpm")},
                name="OVUM MIRA WPM",
                manufacturer="OVUM",
                model="WPM",
                via_device_id=parent.id,
            )
        if model_id is not None:
            info.model_id = model_id
        if serial_number is not None:
            info.serial_number = serial_number
        if sw_version is not None:
            info.sw_version = sw_version
        registry.async_get_or_create_from_info(
            config_entry_id=entry.entry_id, device_info=info
        )


async def async_setup_entry(hass: HomeAssistant, entry: OvumConfigEntry) -> bool:
    """Acquire both units and migrate the requested inactive YAML entities."""
    legacy = {}
    if entry.data.get(CONF_MIGRATE):
        legacy = legacy_entity_ids(hass)
        if any(entity_id in entity_sources(hass) for entity_id in legacy.values()):
            raise ConfigEntryError(
                translation_domain=DOMAIN, translation_key="legacy_active"
            )

    params = ModbusTcpParams(host=entry.data[CONF_HOST], port=entry.data[CONF_PORT])
    entry.runtime_data = {}
    for unit_id in (HSM, WPM):
        unit = async_get_unit(hass, entry, params, unit_id)
        configure_unit(unit)
        entry.runtime_data[unit_id] = unit

    registry = er.async_get(hass)
    for legacy_id, entity_id in legacy.items():
        registry.async_update_entity_platform(
            entity_id,
            DOMAIN,
            new_config_entry_id=entry.entry_id,
            new_unique_id=sensor_unique_id(entry, legacy_id),
        )

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    if entry.data.get(CONF_MIGRATE):
        hass.config_entries.async_update_entry(
            entry, data={**entry.data, CONF_MIGRATE: False}
        )
    entry.async_create_background_task(
        hass, async_update_device_info(hass, entry), "OVUM MIRA device information"
    )
    return True


async def async_unload_entry(hass: HomeAssistant, entry: OvumConfigEntry) -> bool:
    """Unload sensors before Home Assistant releases the shared units."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
