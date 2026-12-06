"""Save a staged ReefDoser program-slot edit."""

from homeassistant.components.button import ButtonEntity
from homeassistant.exceptions import HomeAssistantError

from .const import REEFDOSER
from .entity import ScheduleEditorEntity
from .schedule_editor import ScheduleDraft


async def async_setup_entry(hass, entry, async_add_entities):
    coordinator = entry.runtime_data
    if coordinator.data.model == REEFDOSER:
        async_add_entities([ScheduleSave(coordinator, entry, channel, "save") for channel in (1, 2, 3)])


class ScheduleSave(ScheduleEditorEntity, ButtonEntity):
    async def async_press(self) -> None:
        draft = self.draft
        if draft.at is None and draft.amount_ml is None:
            return
        if draft.slot in self.program.invalid_slots and (draft.at is None or draft.amount_ml is None):
            raise HomeAssistantError("Bitte Zeit und Menge für diesen Programmeintrag eingeben.")
        await self.coordinator.async_control(
            channel=self._channel, schedule_entry=draft.effective(self.program)
        )
        if self.draft is draft:
            self.async_set_draft(ScheduleDraft(slot=draft.slot))
