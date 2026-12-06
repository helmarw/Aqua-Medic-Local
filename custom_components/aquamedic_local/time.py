"""Editable time for the selected ReefDoser program slot."""

from dataclasses import replace
from datetime import time

from homeassistant.components.time import TimeEntity
from homeassistant.exceptions import HomeAssistantError

from .const import REEFDOSER
from .entity import ScheduleEditorEntity


async def async_setup_entry(hass, entry, async_add_entities):
    coordinator = entry.runtime_data
    if coordinator.data.model == REEFDOSER:
        async_add_entities([ScheduleTime(coordinator, entry, channel, "time") for channel in (1, 2, 3)])


class ScheduleTime(ScheduleEditorEntity, TimeEntity):
    @property
    def native_value(self) -> time:
        slot = self.draft.effective(self.program)
        return time(slot.hour, slot.minute)

    async def async_set_value(self, value: time) -> None:
        if value.second or value.microsecond or value.tzinfo is not None:
            raise HomeAssistantError("Bitte eine Uhrzeit in ganzen Minuten eingeben.")
        self.async_set_draft(replace(self.draft, at=value))
