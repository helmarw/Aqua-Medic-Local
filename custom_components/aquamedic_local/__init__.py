"""Set up Aqua Medic Local."""

import asyncio
from datetime import timedelta
import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST, Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .const import DC_RUNNER, POLL_INTERVAL
from .protocol import Client, DoseSlot, ProtocolError, Snapshot
from .schedule_editor import ScheduleDraft
from .services import async_setup_actions

_LOGGER = logging.getLogger(__name__)
PLATFORMS = (
    Platform.SENSOR, Platform.BINARY_SENSOR, Platform.SWITCH, Platform.NUMBER,
    Platform.TIME, Platform.BUTTON,
)


class Coordinator(DataUpdateCoordinator[Snapshot]):
    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name="Aqua Medic Local",
            update_interval=timedelta(seconds=POLL_INTERVAL),
        )
        self.client = Client(entry.data[CONF_HOST])
        self.client.model = entry.data.get("model", DC_RUNNER)
        self._operation_lock = asyncio.Lock()
        self._closing = False
        self.schedule_drafts = {channel: ScheduleDraft() for channel in (1, 2, 3)}

    async def close(self) -> None:
        self._closing = True
        await self.async_shutdown()
        async with self._operation_lock:
            await self.client.close()

    async def _async_update_data(self) -> Snapshot:
        try:
            async with self._operation_lock:
                if self._closing:
                    raise UpdateFailed("Controller is being unloaded")
                return await self.client.poll()
        except (OSError, EOFError, ProtocolError) as err:
            raise UpdateFailed(f"Controller poll failed ({type(err).__name__})") from err


    async def async_control(
        self, *, power: bool | None = None, speed: int | None = None,
        channel: int | None = None, interval: int | None = None,
        schedule_entry: DoseSlot | None = None,
        calibration_channel: int | None = None, calibration_ml: int | None = None,
        calibration_run: bool | None = None,
    ) -> None:
        async with self._operation_lock:
            if self._closing:
                raise HomeAssistantError("Der Integrationseintrag wird entladen.")
            try:
                expected_program = await self.client.write_control(
                    power=power, speed=speed, channel=channel, interval=interval,
                    schedule_entry=schedule_entry,
                    calibration_channel=calibration_channel, calibration_ml=calibration_ml,
                    calibration_run=calibration_run,
                )
            except (OSError, EOFError, ProtocolError) as err:
                raise HomeAssistantError(
                    "Befehl konnte nicht sicher übertragen werden. "
                    "Bitte den Controllerstatus prüfen."
                ) from err

            snapshot = None
            last_error = None
            for _ in range(3):
                await asyncio.sleep(1)
                try:
                    snapshot = await self.client.poll()
                except (OSError, EOFError, ProtocolError) as err:
                    last_error = err
                    continue
                reported_power = (
                    snapshot.manual_channels[channel - 1]
                    if channel is not None else snapshot.power_on
                )
                if (
                    (power is None or reported_power == power)
                    and (speed is None or snapshot.setpoint == speed)
                    and (
                        interval is None
                        or snapshot.dosing_programs[channel - 1].interval == interval
                    )
                    and (
                        expected_program is None
                        or snapshot.dosing_programs[channel - 1].raw == expected_program
                    )
                    and (
                        calibration_run is None
                        or (snapshot.calibration is not None and snapshot.calibration.active == calibration_run)
                    )
                    and (
                        calibration_channel is None
                        or (
                            snapshot.calibration is not None
                            and snapshot.calibration.channel == calibration_channel
                            and (calibration_ml is None or snapshot.calibration.amount_ml == calibration_ml)
                        )
                    )
                ):
                    self.async_set_updated_data(snapshot)
                    return
                await self.client.close()

            if snapshot is None:
                self.async_set_update_error(
                    UpdateFailed("Controllerstatus nach dem Befehl nicht erreichbar")
                )
            else:
                self.async_set_updated_data(snapshot)
            raise HomeAssistantError(
                "Der Controllerstatus hat die Änderung noch nicht bestätigt. "
                "Bitte die Anzeige am Controller prüfen."
            ) from last_error


async def async_setup(hass: HomeAssistant, config: dict) -> bool:
    await async_setup_actions(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    coordinator = Coordinator(hass, entry)
    try:
        await coordinator.async_config_entry_first_refresh()
        entry.runtime_data = coordinator
        await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    except BaseException:
        await coordinator.close()
        raise
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    if not await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        return False
    await entry.runtime_data.close()
    return True
