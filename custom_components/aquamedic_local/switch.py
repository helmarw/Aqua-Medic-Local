"""Power, manual dosing, and calibration switches."""

from homeassistant.components.switch import SwitchEntity
from homeassistant.exceptions import HomeAssistantError

from .const import REEFDOSER
from .entity import AquaMedicEntity


async def async_setup_entry(hass, entry, async_add_entities):
    coordinator = entry.runtime_data
    key = "device_power" if coordinator.data.model == REEFDOSER else "power"
    entities = [PumpSwitch(coordinator, entry, key)]
    if coordinator.data.model == REEFDOSER:
        entities.extend(ManualChannelSwitch(coordinator, entry, channel) for channel in (1, 2, 3))
        entities.append(CalibrationSwitch(coordinator, entry, "calibration_run"))
    async_add_entities(entities)


class PumpSwitch(AquaMedicEntity, SwitchEntity):
    @property
    def is_on(self) -> bool:
        return self.coordinator.data.power_on

    async def async_turn_on(self, **kwargs) -> None:
        await self.coordinator.async_control(power=True)

    async def async_turn_off(self, **kwargs) -> None:
        await self.coordinator.async_control(power=False)


class ManualChannelSwitch(AquaMedicEntity, SwitchEntity):
    """Report and set manual dosing for one ReefDoser channel."""

    def __init__(self, coordinator, entry, channel):
        super().__init__(coordinator, entry, f"manual_channel_{channel}")
        self._channel = channel

    @property
    def is_on(self) -> bool:
        return self.coordinator.data.manual_channels[self._channel - 1]

    async def async_turn_on(self, **kwargs) -> None:
        await self.coordinator.async_control(power=True, channel=self._channel)

    async def async_turn_off(self, **kwargs) -> None:
        await self.coordinator.async_control(power=False, channel=self._channel)


class CalibrationSwitch(AquaMedicEntity, SwitchEntity):
    """Start or stop calibration on the selected ReefDoser channel."""

    @property
    def is_on(self) -> bool:
        return self.coordinator.data.calibration.active

    async def async_turn_on(self, **kwargs) -> None:
        calibration = self.coordinator.data.calibration
        if calibration.channel is None or calibration.amount_ml not in range(10, 101, 10):
            raise HomeAssistantError("Bitte zuerst Kalibrierkanal und Referenzmenge einstellen.")
        await self.coordinator.async_control(
            calibration_run=True,
            calibration_channel=calibration.channel,
            calibration_ml=calibration.amount_ml,
        )

    async def async_turn_off(self, **kwargs) -> None:
        await self.coordinator.async_control(calibration_run=False)
