"""Controller connectivity based on the latest poll."""

from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity
from homeassistant.const import EntityCategory

from .const import REEFDOSER
from .entity import AquaMedicEntity


async def async_setup_entry(hass, entry, async_add_entities):
    coordinator = entry.runtime_data
    entities = [ConnectivitySensor(coordinator, entry, "connectivity")]
    if coordinator.data.model == REEFDOSER:
        entities.extend(TimerSensor(coordinator, entry, channel) for channel in (1, 2, 3))
        entities.extend(ManualChannelSensor(coordinator, entry, channel) for channel in (1, 2, 3))
    async_add_entities(entities)


class ConnectivitySensor(AquaMedicEntity, BinarySensorEntity):
    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    @property
    def available(self):
        return True

    @property
    def is_on(self):
        return self.coordinator.last_update_success


class TimerSensor(AquaMedicEntity, BinarySensorEntity):
    """Report a channel's timer enable bit."""

    def __init__(self, coordinator, entry, channel):
        super().__init__(coordinator, entry, f"timer_{channel}")
        self._channel = channel

    @property
    def is_on(self) -> bool:
        return self.coordinator.data.timers[self._channel - 1]


class ManualChannelSensor(AquaMedicEntity, BinarySensorEntity):
    """Report manual dosing separately from timer enable state."""

    def __init__(self, coordinator, entry, channel):
        super().__init__(coordinator, entry, f"manual_channel_{channel}")
        self._channel = channel

    @property
    def is_on(self) -> bool:
        return self.coordinator.data.manual_channels[self._channel - 1]
