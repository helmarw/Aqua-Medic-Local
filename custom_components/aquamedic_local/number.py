"""Aqua Medic output setpoint and ReefDoser intervals."""

from dataclasses import replace

from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.const import PERCENTAGE, EntityCategory, UnitOfVolume
from homeassistant.exceptions import HomeAssistantError

from .const import DC_RUNNER, REEFDOSER
from .entity import AquaMedicEntity, ScheduleEditorEntity
from .schedule_editor import ScheduleDraft


async def async_setup_entry(hass, entry, async_add_entities):
    coordinator = entry.runtime_data
    if coordinator.data.model == DC_RUNNER:
        async_add_entities([OutputNumber(coordinator, entry, "output")])
    elif coordinator.data.model == REEFDOSER:
        entities = [
            CalibrationChannelNumber(coordinator, entry, "calibration_channel_setting"),
            CalibrationVolumeNumber(coordinator, entry, "calibration_volume_setting"),
        ]
        for channel in (1, 2, 3):
            entities.extend([
                IntervalNumber(coordinator, entry, channel),
                ScheduleSlotNumber(coordinator, entry, channel, "slot"),
                ScheduleAmountNumber(coordinator, entry, channel, "amount"),
            ])
        async_add_entities(entities)


class OutputNumber(AquaMedicEntity, NumberEntity):
    _attr_native_min_value = 30
    _attr_native_max_value = 100
    _attr_native_step = 1
    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_mode = NumberMode.SLIDER

    @property
    def native_value(self) -> int | None:
        value = self.coordinator.data.setpoint
        return value if self.native_min_value <= value <= self.native_max_value else None

    async def async_set_native_value(self, value: float) -> None:
        if not self.native_min_value <= value <= self.native_max_value or int(value) != value:
            raise HomeAssistantError("Die Leistung muss eine ganze Zahl von 30 bis 100 sein.")
        await self.coordinator.async_control(speed=int(value))


class IntervalNumber(AquaMedicEntity, NumberEntity):
    _attr_native_min_value = 0
    _attr_native_max_value = 30
    _attr_native_step = 1
    _attr_mode = NumberMode.BOX
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator, entry, channel):
        super().__init__(coordinator, entry, f"interval_{channel}")
        self._channel = channel

    @property
    def native_value(self) -> int:
        return self.coordinator.data.dosing_programs[self._channel - 1].interval

    async def async_set_native_value(self, value: float) -> None:
        if not self.native_min_value <= value <= self.native_max_value or int(value) != value:
            raise HomeAssistantError("Das Intervall muss eine ganze Zahl von 0 bis 30 sein.")
        await self.coordinator.async_control(interval=int(value), channel=self._channel)


class ScheduleSlotNumber(ScheduleEditorEntity, NumberEntity):
    _attr_native_min_value = 1
    _attr_native_max_value = 24
    _attr_native_step = 1
    _attr_mode = NumberMode.BOX

    @property
    def native_value(self) -> int:
        return self.draft.slot

    async def async_set_native_value(self, value: float) -> None:
        if not 1 <= value <= 24 or int(value) != value:
            raise HomeAssistantError("Bitte einen Programmplatz von 1 bis 24 wählen.")
        if self.draft.slot != int(value):
            self.async_set_draft(ScheduleDraft(slot=int(value)))


class ScheduleAmountNumber(ScheduleEditorEntity, NumberEntity):
    _attr_native_min_value = 0
    _attr_native_max_value = 65535
    _attr_native_step = 1
    _attr_mode = NumberMode.BOX
    _attr_native_unit_of_measurement = UnitOfVolume.MILLILITERS

    @property
    def native_value(self) -> int:
        return self.draft.effective(self.program).amount_ml

    async def async_set_native_value(self, value: float) -> None:
        if not 0 <= value <= 65535 or int(value) != value:
            raise HomeAssistantError("Bitte die Dosiermenge in ganzen Millilitern eingeben.")
        self.async_set_draft(replace(self.draft, amount_ml=int(value)))


class CalibrationChannelNumber(AquaMedicEntity, NumberEntity):
    _attr_native_min_value = 1
    _attr_native_max_value = 3
    _attr_native_step = 1
    _attr_mode = NumberMode.BOX
    _attr_entity_category = EntityCategory.CONFIG

    @property
    def native_value(self) -> int | None:
        return self.coordinator.data.calibration.channel

    async def async_set_native_value(self, value: float) -> None:
        if value not in (1, 2, 3):
            raise HomeAssistantError("Bitte einen Kalibrierkanal von 1 bis 3 wählen.")
        await self.coordinator.async_control(calibration_channel=int(value))


class CalibrationVolumeNumber(AquaMedicEntity, NumberEntity):
    _attr_native_min_value = 10
    _attr_native_max_value = 100
    _attr_native_step = 10
    _attr_mode = NumberMode.BOX
    _attr_native_unit_of_measurement = UnitOfVolume.MILLILITERS
    _attr_entity_category = EntityCategory.CONFIG

    @property
    def native_value(self) -> int | None:
        return self.coordinator.data.calibration.amount_ml

    async def async_set_native_value(self, value: float) -> None:
        if value not in range(10, 101, 10):
            raise HomeAssistantError("Bitte eine Kalibriermenge von 10 bis 100 ml in 10-ml-Schritten wählen.")
        channel = self.coordinator.data.calibration.channel
        if channel is None:
            raise HomeAssistantError("Bitte zuerst einen Kalibrierkanal von 1 bis 3 auswählen.")
        await self.coordinator.async_control(calibration_channel=channel, calibration_ml=int(value))
