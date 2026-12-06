"""Pump setpoint, ReefDoser programs, and last successful poll."""

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.const import PERCENTAGE, EntityCategory, UnitOfTime, UnitOfVolume

from .const import DC_RUNNER, REEFDOSER
from .entity import AquaMedicEntity


async def async_setup_entry(hass, entry, async_add_entities):
    coordinator = entry.runtime_data
    entities = [LastCommunicationSensor(coordinator, entry, "last_communication")]
    if coordinator.data.model == DC_RUNNER:
        entities.insert(0, SetpointSensor(coordinator, entry, "setpoint"))
    elif coordinator.data.model == REEFDOSER:
        entities.extend(DosingProgramSensor(coordinator, entry, channel) for channel in (1, 2, 3))
        entities.extend([
            CalibrationChannelSensor(coordinator, entry, "calibration_channel"),
            CalibrationVolumeSensor(coordinator, entry, "calibration_volume"),
            CalibrationDurationSensor(coordinator, entry, "calibration_duration"),
        ])
    async_add_entities(entities)


class SetpointSensor(AquaMedicEntity, SensorEntity):
    _attr_native_unit_of_measurement = PERCENTAGE

    @property
    def native_value(self):
        return self.coordinator.data.setpoint


class LastCommunicationSensor(AquaMedicEntity, SensorEntity):
    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    @property
    def available(self):
        return self.coordinator.data is not None

    @property
    def native_value(self):
        return self.coordinator.data.received_at


class DosingProgramSensor(AquaMedicEntity, SensorEntity):
    """Report the programmed sum and schedule for one channel."""

    _attr_device_class = SensorDeviceClass.VOLUME
    _attr_native_unit_of_measurement = UnitOfVolume.MILLILITERS

    def __init__(self, coordinator, entry, channel):
        super().__init__(coordinator, entry, f"dosing_program_{channel}")
        self._channel_index = channel - 1

    @property
    def native_value(self) -> int | None:
        return self.coordinator.data.dosing_programs[self._channel_index].total_ml

    @property
    def extra_state_attributes(self) -> dict:
        data = self.coordinator.data
        program = data.dosing_programs[self._channel_index]
        return {
            "timer_enabled": data.timers[self._channel_index],
            "interval": program.interval,
            "schedule": [
                {"slot": slot.slot, "time": slot.time, "amount_ml": slot.amount_ml}
                for slot in program.slots
            ],
            "invalid_slots": list(program.invalid_slots),
        }


class CalibrationChannelSensor(AquaMedicEntity, SensorEntity):
    @property
    def native_value(self) -> int | None:
        return self.coordinator.data.calibration.channel


class CalibrationVolumeSensor(AquaMedicEntity, SensorEntity):
    _attr_device_class = SensorDeviceClass.VOLUME
    _attr_native_unit_of_measurement = UnitOfVolume.MILLILITERS

    @property
    def native_value(self) -> int | None:
        return self.coordinator.data.calibration.amount_ml


class CalibrationDurationSensor(AquaMedicEntity, SensorEntity):
    _attr_device_class = SensorDeviceClass.DURATION
    _attr_native_unit_of_measurement = UnitOfTime.SECONDS

    @property
    def native_value(self) -> int | None:
        return self.coordinator.data.calibration.duration_seconds
