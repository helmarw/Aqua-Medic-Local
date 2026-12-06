"""Home Assistant action to edit one ReefDoser schedule entry."""

from datetime import time

import voluptuous as vol

from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr

from .const import DOMAIN, REEFDOSER
from .protocol import DoseSlot


def whole_number(minimum: int, maximum: int):
    def validate(value):
        if type(value) not in (int, float) or not minimum <= value <= maximum or int(value) != value:
            raise vol.Invalid(f"Expected a whole number from {minimum} to {maximum}")
        return int(value)
    return validate


def dosing_time(value: str) -> time:
    if not isinstance(value, str):
        raise vol.Invalid("Expected a time in HH:MM format")
    try:
        parsed = time.fromisoformat(value)
    except ValueError as err:
        raise vol.Invalid("Expected a time in HH:MM format") from err
    if parsed.second or parsed.microsecond or parsed.tzinfo is not None:
        raise vol.Invalid("Time must use whole minutes without a time zone")
    return parsed


SERVICE_SCHEMA = vol.Schema(
    {
        vol.Required("device_id"): str,
        vol.Required("channel"): whole_number(1, 3),
        vol.Required("slot"): whole_number(1, 24),
        vol.Required("time"): dosing_time,
        vol.Required("amount_ml"): whole_number(0, 65535),
    }
)


async def async_setup_actions(hass: HomeAssistant) -> None:
    async def set_dosing_slot(call: ServiceCall) -> None:
        device = dr.async_get(hass).async_get(call.data["device_id"])
        if device is not None:
            for domain, entry_id in device.identifiers:
                if domain != DOMAIN:
                    continue
                entry = hass.config_entries.async_get_entry(entry_id)
                if (
                    entry is not None
                    and entry.domain == DOMAIN
                    and entry.state is ConfigEntryState.LOADED
                    and entry.runtime_data.data.model == REEFDOSER
                ):
                    at = call.data["time"]
                    await entry.runtime_data.async_control(
                        channel=call.data["channel"],
                        schedule_entry=DoseSlot(at.hour, at.minute, call.data["amount_ml"], call.data["slot"]),
                    )
                    return
        raise HomeAssistantError("Bitte einen verbundenen Aqua Medic ReefDoser EVO 3 auswählen.")

    hass.services.async_register(DOMAIN, "set_dosing_slot", set_dosing_slot, schema=SERVICE_SCHEMA)
