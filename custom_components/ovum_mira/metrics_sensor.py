"""Publish OVUM metrics and migrate the former YAML helpers."""

from datetime import datetime
import logging

from homeassistant.components.sensor import (
    SensorDeviceClass, SensorEntity, SensorStateClass,
)
from homeassistant.const import Platform, UnitOfEnergy
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er, issue_registry as ir, restore_state
from homeassistant.helpers.entity import entity_sources
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import CoordinatorEntity, DataUpdateCoordinator
from homeassistant.util import dt as dt_util

from . import (
    CONF_MIGRATE_METRICS,
    DOMAIN,
    OvumConfigEntry,
    ovum_device_info,
    sensor_unique_id,
)
from .metrics import (
    ENERGY_KEYS, METRICS, PERIOD_KEYS, POWER_KEYS, TOTAL_KEYS, EnergyLedger, Metric,
    derived_values, number, period_keys,
)

_LOGGER = logging.getLogger(__name__)
CONF_ENERGY_MIGRATED = "energy_migrated"


async def async_metrics(
    hass: HomeAssistant, entry: OvumConfigEntry, coordinators: dict
) -> list[MetricSensor]:
    """Load measurements and take over inactive entities from the former packages."""
    registry = er.async_get(hass)
    # Older entries used automatic helper migration without recording a choice.
    migrate_metrics = entry.data.get(CONF_MIGRATE_METRICS, True)
    legacy = {
        metric.key: entity_id
        for metric in METRICS
        if registry.async_get_entity_id(
            Platform.SENSOR, DOMAIN, sensor_unique_id(entry, metric.key)
        ) is None
        if (entity_id := registry.async_get_entity_id(
            Platform.SENSOR, metric.legacy_platform, metric.key
        )) is not None
    } if migrate_metrics else {}
    # These YAML utility meters originally had no unique ID and no registry entry.
    # Identify them only when the matching OVUM helpers identify the old package.
    if legacy and (
        len(hass.config_entries.async_entries(DOMAIN)) == 1
        or registry.async_get_entity_id(
            Platform.SENSOR, DOMAIN, sensor_unique_id(entry, POWER_KEYS[0])
        ) == "sensor.wp_aufnahmeleistung"
    ):
        restored = restore_state.async_get(hass)
        for metric in METRICS:
            if metric.legacy_entity_id and metric.key not in legacy:
                entity_id = metric.legacy_entity_id
                source = entity_sources(hass).get(entity_id)
                if registry.async_get(entity_id) is None and (
                    source is not None
                    or restored.async_get_stored_state(entity_id) is not None
                ):
                    legacy[metric.key] = entity_id
        if any(entity_id in entity_sources(hass) for entity_id in legacy.values()):
            _LOGGER.warning(
                "OVUM metrics are still provided by YAML; remove the former OVUM "
                "helper definitions and restart to migrate their entities"
            )
            return []
    else:
        legacy = {}

    now = dt_util.now()
    store = Store[dict](hass, 1, f"{DOMAIN}.{entry.entry_id}.energy", atomic_writes=True)
    migrating_energy = ENERGY_KEYS.intersection(legacy)
    storage_issue = f"{entry.entry_id}_energy_storage"
    blocked = frozenset()
    if (saved := await store.async_load()) is not None:
        ledger = EnergyLedger(now, saved["totals"], saved["subtotals"], tuple(saved["keys"]))
        ir.async_delete_issue(hass, DOMAIN, storage_issue)
    elif entry.data.get(CONF_ENERGY_MIGRATED) and not migrating_energy:
        ledger = EnergyLedger(now, [None, None], [[None] * 3, [None] * 3], period_keys(now))
        ir.async_create_issue(
            hass, DOMAIN, storage_issue, is_fixable=False,
            severity=ir.IssueSeverity.ERROR, translation_key="energy_storage",
        )
    else:
        ledger = restore_ledger(hass, legacy, now)
        if migrating_energy:
            snapshot = ledger.as_dict()
            await store.async_save(snapshot)
            # Store logs write failures rather than raising. Check the on-disk copy
            # before changing the registry entries the old counters restore from.
            if await store.async_load() != snapshot:
                blocked = ENERGY_KEYS
                _LOGGER.error("OVUM energy counters could not be saved; their entities were not migrated")
                ir.async_create_issue(
                    hass, DOMAIN, storage_issue, is_fixable=False,
                    severity=ir.IssueSeverity.ERROR, translation_key="energy_storage",
                )
            else:
                ir.async_delete_issue(hass, DOMAIN, storage_issue)

    if migrating_energy and not blocked and not entry.data.get(CONF_ENERGY_MIGRATED):
        hass.config_entries.async_update_entry(
            entry, data={**entry.data, CONF_ENERGY_MIGRATED: True}
        )

    for metric in METRICS:
        if metric.key in blocked or (entity_id := legacy.get(metric.key)) is None:
            continue
        unique_id = sensor_unique_id(entry, metric.key)
        if registry.async_get(entity_id) is None:
            registry.async_get_or_create(
                Platform.SENSOR, DOMAIN, unique_id,
                config_entry=entry, suggested_object_id=entity_id.split(".", 1)[1],
            )
        else:
            registry.async_update_entity_platform(
                entity_id, DOMAIN, new_config_entry_id=entry.entry_id,
                new_unique_id=unique_id,
            )

    metrics = MetricsCoordinator(hass, entry, coordinators, None if blocked else store, ledger)
    metrics.start()
    return [MetricSensor(metrics, entry, metric) for metric in METRICS if metric.key not in blocked]


def restore_ledger(
    hass: HomeAssistant, legacy: dict[str, str], now: datetime
) -> EnergyLedger:
    """Seed lifetime counters and still-current periods from restored helper data."""
    restored = restore_state.async_get(hass)
    keys = period_keys(now)

    def value(key: str, period: int | None = None) -> float | None:
        if not (entity_id := legacy.get(key)):
            return 0.0
        if (state := restored.async_get_stored_state(entity_id)) is None:
            return None
        if period is not None:
            last_reset = state.state.attributes.get("last_reset")
            reset_at = dt_util.parse_datetime(str(last_reset)) if last_reset else None
            if period_keys(dt_util.as_local(reset_at or state.last_seen))[period] != keys[period]:
                return 0.0
        extra = state.extra_data.as_dict() if state.extra_data is not None else {}
        candidates = [extra.get("native_value"), state.state.state]
        if period is None:
            candidates.append(extra.get("last_valid_state"))
        for candidate in candidates:
            if (energy := number(candidate)) is not None:
                return energy
        return None

    return EnergyLedger(
        now, [value(key) for key in TOTAL_KEYS],
        [[value(key, index) for index, key in enumerate(channel)] for channel in PERIOD_KEYS],
        keys,
    )


class MetricsCoordinator(DataUpdateCoordinator[dict]):
    """Derive all metrics from the same raw polling snapshots."""

    def __init__(self, hass, entry, coordinators, store, ledger) -> None:
        super().__init__(hass, _LOGGER, config_entry=entry, name="OVUM MIRA metrics", always_update=False)
        self.power = coordinators[15]
        self.temperatures = coordinators[30]
        self.store = store
        self.ledger = ledger
        self.save_pending = False
        self.missing_counters: tuple[str, ...] | None = None

    @callback
    def start(self) -> None:
        self.config_entry.async_on_unload(self.power.async_add_listener(self.sample_power))
        self.config_entry.async_on_unload(self.temperatures.async_add_listener(self.publish))
        if self.store is not None:
            self.config_entry.async_on_unload(self.save)
        self.sample_power()

    async def save(self) -> None:
        await self.store.async_save(self.storage_snapshot())

    @callback
    def sample_power(self) -> None:
        raw = current_readings(self.power)
        self.ledger.advance(dt_util.now(), (raw.get(POWER_KEYS[0]), raw.get(POWER_KEYS[1])))
        self.publish()
        if self.store is not None and not self.save_pending:
            self.save_pending = True
            self.store.async_delay_save(self.storage_snapshot, 60)

    @callback
    def storage_snapshot(self) -> dict:
        self.save_pending = False
        return self.ledger.as_dict()

    @callback
    def publish(self) -> None:
        values = self.current_values()
        missing = tuple(metric.name for metric in METRICS if metric.key in ENERGY_KEYS and values[metric.key] is None)
        if missing != self.missing_counters:
            self.missing_counters = missing
            issue_id = f"{self.config_entry.entry_id}_energy_restore"
            if missing:
                ir.async_create_issue(
                    self.hass, DOMAIN, issue_id, is_fixable=False,
                    severity=ir.IssueSeverity.ERROR, translation_key="energy_restore",
                    translation_placeholders={"counters": ", ".join(missing)},
                )
            else:
                ir.async_delete_issue(self.hass, DOMAIN, issue_id)
        if values != self.data:
            self.async_set_updated_data(values)

    def current_values(self) -> dict:
        if self.store is None:
            # An unconfirmed seed must not be used for COP or JAZ based on it.
            readings = derived_values(
                {**current_readings(self.power), **current_readings(self.temperatures)}, self.ledger
            )
            return {**readings, "ovum_cop_taeglich": None, "ovum_jaz_jahr": None}
        return derived_values(
            {**current_readings(self.power), **current_readings(self.temperatures)}, self.ledger
        )

    async def _async_update_data(self) -> dict:
        return self.current_values()


def current_readings(coordinator: DataUpdateCoordinator) -> dict:
    """Drop the cached reading when the underlying refresh failed."""
    return (coordinator.data or {}) if coordinator.last_update_success else {}


class MetricSensor(CoordinatorEntity[MetricsCoordinator], SensorEntity):
    """One energy, efficiency, or status reading from the OVUM device."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: MetricsCoordinator, entry: OvumConfigEntry, metric: Metric) -> None:
        super().__init__(coordinator)
        self.key = metric.key
        self._attr_unique_id = sensor_unique_id(entry, metric.key)
        self._attr_name = metric.name
        self._attr_device_info = ovum_device_info(entry)
        match metric.kind:
            case "total" | "period":
                self._attr_device_class = SensorDeviceClass.ENERGY
                self._attr_native_unit_of_measurement = UnitOfEnergy.KILO_WATT_HOUR
                self._attr_state_class = (
                    SensorStateClass.TOTAL if metric.kind == "total"
                    else SensorStateClass.TOTAL_INCREASING
                )
                self._attr_suggested_display_precision = 3
            case "difference":
                self._attr_native_unit_of_measurement = "K"
                self._attr_state_class = SensorStateClass.MEASUREMENT
                self._attr_suggested_display_precision = 1
            case "ratio":
                self._attr_state_class = SensorStateClass.MEASUREMENT
                self._attr_suggested_display_precision = 2
            case "status":
                self._attr_icon = "mdi:heat-pump" if self.key == "ovum_wp_status_text" else "mdi:solar-power"

    @property
    def available(self) -> bool:
        return super().available and self.native_value is not None

    @property
    def native_value(self) -> float | str | None:
        return self.coordinator.data.get(self.key)
