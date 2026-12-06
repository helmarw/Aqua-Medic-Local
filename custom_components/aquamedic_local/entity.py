"""Shared entity metadata."""

from homeassistant.const import EntityCategory
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .protocol import DosingProgram
from .schedule_editor import ScheduleDraft


class AquaMedicEntity(CoordinatorEntity):
    _attr_has_entity_name = True

    def __init__(self, coordinator, entry, key):
        super().__init__(coordinator)
        self._attr_translation_key = key
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            manufacturer="Aqua Medic",
            name=entry.title,
        )


class ScheduleEditorEntity(AquaMedicEntity):
    """Provide one part of a channel's staged schedule editor."""

    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator, entry, channel, field):
        super().__init__(coordinator, entry, f"schedule_{field}_{channel}")
        self._channel = channel

    @property
    def draft(self) -> ScheduleDraft:
        return self.coordinator.schedule_drafts[self._channel]

    @property
    def program(self) -> DosingProgram:
        return self.coordinator.data.dosing_programs[self._channel - 1]

    def async_set_draft(self, draft: ScheduleDraft) -> None:
        self.coordinator.schedule_drafts[self._channel] = draft
        self.coordinator.async_update_listeners()
