"""Configure an OVUM MIRA connection and validate it with read requests."""

from contextlib import AsyncExitStack
from typing import Any

from modbus_connection import ModbusError, ModbusTcpParams
import voluptuous as vol

from homeassistant.components.modbus import async_get_temporary_unit
from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity import entity_sources

from . import CONF_MIGRATE, CONF_MIGRATE_METRICS, DOMAIN, legacy_entity_ids
from .registers import HSM, REGISTERS, WPM, configure_unit, read_register

PROBES = (
    next(register for register in REGISTERS if register.unit_id == HSM),
    next(register for register in REGISTERS if register.unit_id == WPM),
)


class OvumConfigFlow(ConfigFlow, domain=DOMAIN):
    """Add an OVUM MIRA heat pump."""

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Validate both units and offer migration of the existing sensors."""
        errors: dict[str, str] = {}
        legacy = legacy_entity_ids(self.hass)
        if user_input is not None:
            host = user_input[CONF_HOST].strip().lower()
            port = user_input[CONF_PORT]
            if not host or any(char.isspace() for char in host) or "/" in host:
                errors[CONF_HOST] = "invalid_host"
            elif user_input[CONF_MIGRATE] and any(
                entity_id in entity_sources(self.hass) for entity_id in legacy.values()
            ):
                errors["base"] = "legacy_active"
            else:
                await self.async_set_unique_id(f"{host}:{port}")
                self._abort_if_unique_id_configured()
                params = ModbusTcpParams(host=host, port=port)
                async with AsyncExitStack() as stack:
                    for probe in PROBES:
                        try:
                            unit = await stack.enter_async_context(
                                async_get_temporary_unit(self.hass, params, probe.unit_id)
                            )
                            configure_unit(unit)
                            if await read_register(unit, probe) is None:
                                errors["base"] = f"cannot_read_{probe.unit_id}"
                        except (ModbusError, HomeAssistantError):
                            errors["base"] = f"cannot_read_{probe.unit_id}"
                        if errors:
                            break
                if not errors:
                    return self.async_create_entry(
                        title=f"OVUM MIRA ({host})",
                        data={
                            **user_input,
                            CONF_HOST: host,
                            CONF_MIGRATE_METRICS: user_input[CONF_MIGRATE],
                        },
                    )

        schema = vol.Schema(
            {
                vol.Required(CONF_HOST): str,
                vol.Required(CONF_PORT, default=502): vol.All(
                    vol.Coerce(int), vol.Range(min=1, max=65535)
                ),
                vol.Required(CONF_MIGRATE, default=False): bool,
            }
        )
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(schema, user_input),
            errors=errors,
        )
