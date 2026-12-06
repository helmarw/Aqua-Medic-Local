"""Local Gizwits TCP client for the Aqua Medic DC Runner."""

import asyncio
from dataclasses import dataclass
from datetime import UTC, datetime
from secrets import randbelow

from .const import DC_RUNNER, DOSER_KEY, PORT, PRODUCT_KEY, REEFDOSER

HEADER = bytes.fromhex("00000003")
MAX_BODY = 16384
POLL_TIMEOUT = 7


class ProtocolError(Exception):
    """Unexpected or unsupported controller response."""


class LoginError(ProtocolError):
    """Controller rejected the login."""


class UnsupportedController(ProtocolError):
    """Controller product key differs from the verified product key."""


@dataclass(frozen=True)
class DoseSlot:
    hour: int
    minute: int
    amount_ml: int
    slot: int

    @property
    def time(self) -> str:
        return f"{self.hour:02d}:{self.minute:02d}"


@dataclass(frozen=True)
class DosingProgram:
    interval: int
    slots: tuple[DoseSlot, ...]
    invalid_slots: tuple[int, ...]
    raw: bytes

    @property
    def total_ml(self) -> int | None:
        if self.invalid_slots:
            return None
        return sum(slot.amount_ml for slot in self.slots)


@dataclass(frozen=True)
class CalibrationStatus:
    channel: int | None
    amount_ml: int | None
    duration_seconds: int | None
    active: bool = False


@dataclass(frozen=True)
class Snapshot:
    setpoint: int | None
    received_at: datetime
    power_on: bool
    model: str = DC_RUNNER
    timers: tuple[bool, ...] = ()
    manual_channels: tuple[bool, ...] = ()
    dosing_programs: tuple[DosingProgram, ...] = ()
    calibration: CalibrationStatus | None = None


def decode_dosing_program(status: bytes, channel_index: int) -> DosingProgram:
    # status[0] is the action byte. The schema offsets start after that byte.
    interval = status[3 + channel_index]
    start = 7 + channel_index * 96
    raw = bytes(status[start : start + 96])
    slots = []
    invalid_slots = []
    for offset in range(0, 96, 4):
        hour, minute, amount_hi, amount_lo = raw[offset : offset + 4]
        amount_ml = (amount_hi << 8) | amount_lo
        if not amount_ml:
            continue
        if hour > 23 or minute > 59:
            invalid_slots.append(offset // 4 + 1)
            continue
        slots.append(DoseSlot(hour, minute, amount_ml, offset // 4 + 1))
    return DosingProgram(interval, tuple(slots), tuple(invalid_slots), raw)


def decode_calibration(status: bytes) -> CalibrationStatus:
    # CALSet is a two-bit enum starting at bit 8 in the two-byte flag block.
    channel = (status[1] & 0x03) + 1
    amount = status[6]       # Calib1, status offset 5
    duration = status[303]   # time1, status offset 302
    return CalibrationStatus(
        channel=channel if channel <= 3 else None,
        amount_ml=amount if 10 <= amount <= 100 else None,
        duration_seconds=duration if 10 <= duration <= 250 else None,
        active=bool(status[2] & 0x80),
    )


def encode_frame(command: int, payload: bytes = b"") -> bytes:
    body = b"\x00" + command.to_bytes(2, "big") + payload
    if len(body) > MAX_BODY:
        raise ProtocolError("Frame body too large")
    length = len(body)
    encoded_length = bytearray()
    while length >= 128:
        encoded_length.append((length & 0x7F) | 0x80)
        length >>= 7
    encoded_length.append(length)
    return HEADER + encoded_length + body


async def read_frame(reader: asyncio.StreamReader) -> tuple[int, bytes]:
    if await reader.readexactly(4) != HEADER:
        raise ProtocolError("Unexpected frame header")

    length = 0
    for shift in range(0, 21, 7):
        part = (await reader.readexactly(1))[0]
        length |= (part & 0x7F) << shift
        if not part & 0x80:
            break
    else:
        raise ProtocolError("Unterminated frame length")

    if not 3 <= length <= MAX_BODY:
        raise ProtocolError("Invalid frame length")
    body = await reader.readexactly(length)
    if body[0] != 0:
        raise ProtocolError("Unexpected frame flags")
    return int.from_bytes(body[1:3], "big"), body[3:]


def control_frame(*, power: bool | None = None, speed: int | None = None) -> bytes:
    """Encode exactly one of the two supported writable datapoints."""
    if (power is None) == (speed is None):
        raise ValueError("Select exactly one control")
    values = bytearray(301)
    if speed is None:
        flag = 1  # SwitchON, writable ID 0
        values[0] = int(power)
    else:
        if type(speed) is not int or not 30 <= speed <= 100:
            raise ValueError("Speed must be a whole percentage from 30 to 100")
        flag = 1 << 5  # Motor_Speed, writable ID 5
        values[1] = speed
    return encode_frame(0x0093, b"\x00\x00\x00\x01\x01" + flag.to_bytes(8, "big") + values)


def doser_switch_frame(
    enabled: bool, *, channel: int | None, sequence: int
) -> bytes:
    # Writable IDs 0–17 use three flag bytes. The two-byte value bitfield
    # stores the least significant bits in its second byte.
    mask = 1 << (channel if channel is not None else 0)
    flags = mask.to_bytes(3, "big")
    values = bytes([0, mask if enabled else 0]) + bytes(300)
    return encode_frame(0x0093, sequence.to_bytes(4, "big") + b"\x01" + flags + values)


def doser_interval_frame(interval: int, *, channel: int, sequence: int) -> bytes:
    # IntervalT1–3 are IDs 9–11 at byte offsets 2–4.
    flags = (1 << (channel + 8)).to_bytes(3, "big")
    values = bytearray(302)
    values[channel + 1] = interval
    return encode_frame(0x0093, sequence.to_bytes(4, "big") + b"\x01" + flags + values)


def replace_dosing_slot(raw: bytes, entry: DoseSlot) -> bytes:
    """Preserve all other records verbatim, including unknown fields."""
    start = (entry.slot - 1) * 4
    encoded = (
        bytes([entry.hour, entry.minute]) + entry.amount_ml.to_bytes(2, "big")
        if entry.amount_ml else bytes(4)
    )
    return raw[:start] + encoded + raw[start + 4 :]


def doser_schedule_frame(raw: bytes, *, channel: int, sequence: int) -> bytes:
    # CH1SWTime through CH3SWTime are IDs 13–15 and 96 bytes each.
    flags = (1 << (channel + 12)).to_bytes(3, "big")
    start = 6 + (channel - 1) * 96
    values = bytes(start) + raw + bytes(302 - start - 96)
    return encode_frame(0x0093, sequence.to_bytes(4, "big") + b"\x01" + flags + values)


def doser_calibration_frame(channel: int, amount_ml: int | None, sequence: int) -> bytes:
    values = bytearray(302)
    if amount_ml is None:
        flag = 1 << 8  # CALSet, in the high byte of the writable state bits.
        values[0] = channel - 1
    else:
        flag = 1 << 12  # Calib1, reference volume.
        values[5] = amount_ml
    return encode_frame(
        0x0093, sequence.to_bytes(4, "big") + b"\x01" + flag.to_bytes(3, "big") + values
    )


def doser_calibration_run_frame(enabled: bool, sequence: int) -> bytes:
    # CALSW is writable ID 7, bit 7 of the low values byte.
    flags = bytes.fromhex("000080")
    values = bytes([0, 0x80 if enabled else 0]) + bytes(300)
    return encode_frame(0x0093, sequence.to_bytes(4, "big") + b"\x01" + flags + values)


class Client:
    def __init__(self, host: str, port: int = PORT) -> None:
        self.host = host
        self.port = port
        self.model: str | None = None
        self._stream: tuple[asyncio.StreamReader, asyncio.StreamWriter] | None = None

    async def close(self) -> None:
        if self._stream is None:
            return
        _, writer = self._stream
        self._stream = None
        writer.close()
        try:
            async with asyncio.timeout(1):
                await writer.wait_closed()
        except (OSError, TimeoutError):
            writer.transport.abort()
        except asyncio.CancelledError:
            writer.transport.abort()
            raise

    async def _exchange(
        self, command: int, response: int, payload: bytes = b""
    ) -> bytes:
        assert self._stream is not None
        reader, writer = self._stream
        writer.write(encode_frame(command, payload))
        await writer.drain()
        while True:
            received, data = await read_frame(reader)
            if received == 0x0091 and data[:1] == b"\x04":
                continue  # Unsolicited status, not the reply to this request.
            if received == response:
                return data
            if received in (0x0009, 0x0062):
                continue
            raise ProtocolError(f"Unexpected response 0x{received:04x}")

    async def _login(self) -> None:
        self._stream = await asyncio.open_connection(self.host, self.port)
        passcode = await self._exchange(0x0006, 0x0007)
        if len(passcode) < 3 or int.from_bytes(passcode[:2], "big") != len(passcode) - 2:
            raise ProtocolError("Invalid passcode length")
        if await self._exchange(0x0008, 0x0009, passcode) != b"\x00":
            raise LoginError("Controller rejected the login")

    async def _verify_module(self) -> None:
        module = await self._exchange(0x0013, 0x0014)
        key = module.rstrip(b"\x00 ").split(b" ")[-1]
        models = {PRODUCT_KEY: DC_RUNNER, DOSER_KEY: REEFDOSER}
        if key not in models:
            raise UnsupportedController("Unknown controller product key")
        model = models[key]
        if self.model is not None and model != self.model:
            raise UnsupportedController("Controller model changed at this address")
        self.model = model

    async def write_control(
        self, *, power: bool | None = None, speed: int | None = None,
        channel: int | None = None, interval: int | None = None,
        schedule_entry: DoseSlot | None = None,
        calibration_channel: int | None = None, calibration_ml: int | None = None,
        calibration_run: bool | None = None,
    ) -> bytes | None:
        if channel is not None and channel not in (1, 2, 3):
            raise ValueError("Select a valid ReefDoser channel")
        calibration_edit = calibration_channel is not None or calibration_ml is not None
        if calibration_run is not None:
            if any(value is not None for value in (power, speed, channel, interval, schedule_entry)):
                raise ValueError("Select exactly one calibration command")
            if calibration_run and (
                calibration_channel not in (1, 2, 3) or calibration_ml not in range(10, 101, 10)
            ):
                raise ValueError("Calibration start requires its expected channel and volume")
            if not calibration_run and calibration_edit:
                raise ValueError("Calibration stop does not require settings")
        elif calibration_edit:
            if calibration_channel not in (1, 2, 3) or any(
                value is not None for value in (power, speed, channel, interval, schedule_entry)
            ):
                raise ValueError("Select exactly one calibration setting")
            if calibration_ml is not None and (
                type(calibration_ml) is not int or calibration_ml not in range(10, 101, 10)
            ):
                raise ValueError("Calibration volume must be 10–100 ml in steps of 10")
        elif schedule_entry is not None:
            if channel is None or any(value is not None for value in (power, speed, interval)):
                raise ValueError("Select exactly one channel schedule entry")
            if not (
                1 <= schedule_entry.slot <= 24
                and 0 <= schedule_entry.hour <= 23
                and 0 <= schedule_entry.minute <= 59
                and 0 <= schedule_entry.amount_ml <= 65535
            ):
                raise ValueError("Invalid dosing slot")
        elif interval is not None:
            if channel is None or power is not None or speed is not None:
                raise ValueError("Select exactly one channel interval")
            if type(interval) is not int or not 0 <= interval <= 30:
                raise ValueError("Interval must be a whole number from 0 to 30")
        elif channel is not None and power is None:
            raise ValueError("Select one manual channel and its switch state")

        frame = None
        expected_program = None
        if interval is None and schedule_entry is None and not calibration_edit and calibration_run is None:
            frame = control_frame(power=power, speed=speed)
        try:
            async with asyncio.timeout(POLL_TIMEOUT):
                await self.close()
                await self._login()
                await self._exchange(0x0015, 0x0016)
                await self._verify_module()
                sequence = None
                if self.model == REEFDOSER:
                    sequence = 2 + randbelow(0x7ffffffd)
                    if calibration_run is not None:
                        if calibration_run:
                            before = await self._read_doser_status()
                            calibration = before.calibration
                            assert calibration is not None and calibration_channel is not None
                            if calibration.channel != calibration_channel or calibration.amount_ml != calibration_ml:
                                raise ProtocolError("Calibration channel or volume has changed")
                            if calibration.active:
                                return None
                            if not before.power_on or before.manual_channels[calibration_channel - 1]:
                                raise ProtocolError("The selected channel is not ready to calibrate")
                        else:
                            # Keep STOP available even if a status response is lost.
                            try:
                                async with asyncio.timeout(1):
                                    await self._read_doser_status()
                            except (OSError, EOFError, ProtocolError):
                                pass
                        frame = doser_calibration_run_frame(calibration_run, sequence)
                    elif calibration_edit and calibration_channel is not None:
                        before = await self._read_doser_status()
                        calibration = before.calibration
                        assert calibration is not None
                        if calibration.active:
                            raise ProtocolError("Calibration is active")
                        if calibration_ml is not None and calibration.channel != calibration_channel:
                            raise ProtocolError("The selected calibration channel has changed")
                        frame = doser_calibration_frame(calibration_channel, calibration_ml, sequence)
                    elif schedule_entry is not None and channel is not None:
                        # The write uses the latest program, read on this very session.
                        before = await self._read_doser_status()
                        current = before.dosing_programs[channel - 1].raw
                        expected_program = replace_dosing_slot(current, schedule_entry)
                        if current == expected_program:
                            return expected_program
                        frame = doser_schedule_frame(expected_program, channel=channel, sequence=sequence)
                    elif interval is not None and channel is not None:
                        frame = doser_interval_frame(interval, channel=channel, sequence=sequence)
                    elif power is not None:
                        frame = doser_switch_frame(power, channel=channel, sequence=sequence)
                    else:
                        raise ProtocolError("ReefDoser has no pump output control")
                    # Follow the on-device test: preflight, write, and allow time for ACK.
                    if schedule_entry is None and not calibration_edit and calibration_run is None:
                        try:
                            async with asyncio.timeout(1):
                                await self._read_doser_status()
                        except (TimeoutError, EOFError, ProtocolError):
                            if power is not False:
                                raise
                            # Allow explicit OFF on an already verified device.
                elif channel is not None or calibration_edit or calibration_run is not None:
                    raise ProtocolError("Channel controls are only supported on the ReefDoser")

                assert self._stream is not None and frame is not None
                reader, writer = self._stream
                writer.write(frame)
                await writer.drain()
                if sequence is not None:
                    await self._await_control_reply(reader, sequence)
                return expected_program
        finally:
            # Read back the state on a new socket, independent of the write response.
            await self.close()

    async def _await_control_reply(
        self, reader: asyncio.StreamReader, sequence: int
    ) -> None:
        expected = sequence.to_bytes(4, "big")
        try:
            async with asyncio.timeout(1):
                while True:
                    command, payload = await read_frame(reader)
                    if command == 0x0094 and payload[:4] == expected:
                        return
        except (OSError, EOFError, ProtocolError):
            # A missing or unreadable acknowledgement does not tell us
            # whether the write took effect. The coordinator reads back state.
            return

    async def poll(self) -> Snapshot:
        try:
            try:
                return await self._poll_once()
            except (OSError, EOFError, ProtocolError):
                if self.model != REEFDOSER:
                    raise
                # A failed read is safe to repeat. The first attempt has
                # already closed its socket, so retry on a new session.
                await asyncio.sleep(0.5)
                return await self._poll_once()
        finally:
            # The ReefDoser sometimes stops answering on a lingering TCP
            # connection. Keep its LAN sessions scoped to one operation.
            if self.model == REEFDOSER:
                await self.close()

    async def _poll_once(self) -> Snapshot:
        try:
            async with asyncio.timeout(POLL_TIMEOUT):
                new_session = self._stream is None
                if new_session:
                    await self._login()
                await self._exchange(0x0015, 0x0016)
                if new_session:
                    await self._verify_module()
                if self.model == REEFDOSER:
                    return await self._read_doser_status()
                status = await self._exchange(0x0090, 0x0091, b"\x02")
                # The byte after the status action contains writable state bits.
                if len(status) < 3 or status[0] != 3 or status[2] > 100:
                    raise ProtocolError("Unsupported status payload")
                return Snapshot(status[2], datetime.now(UTC), bool(status[1] & 1))
        except (OSError, EOFError, ProtocolError, asyncio.CancelledError):
            await self.close()
            raise


    async def _read_doser_status(self) -> Snapshot:
        status = await self._exchange(0x0090, 0x0091, b"\x02")
        if len(status) != 306 or status[0] != 3:
            raise ProtocolError("Unsupported ReefDoser status payload")
        # Live channel 3 test toggled this byte from 0x31 to 0x39.
        flags = status[2]
        return Snapshot(
            setpoint=None,
            received_at=datetime.now(UTC),
            power_on=bool(flags & 1),
            model=REEFDOSER,
            timers=tuple(bool(flags & (1 << bit)) for bit in (4, 5, 6)),
            manual_channels=tuple(bool(flags & (1 << bit)) for bit in (1, 2, 3)),
            dosing_programs=tuple(decode_dosing_program(status, index) for index in range(3)),
            calibration=decode_calibration(status),
        )
