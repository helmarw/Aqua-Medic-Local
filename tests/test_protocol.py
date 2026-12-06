"""Run with python3 -m unittest discover -s tests -v."""

import asyncio
from collections import deque
from datetime import UTC, time
from pathlib import Path
import sys
import types
import unittest

# Load the protocol as a package without running Home Assistant's entry point.
package = types.ModuleType("aquamedic_local")
package.__path__ = [
    str(Path(__file__).resolve().parents[1] / "custom_components" / "aquamedic_local")
]
sys.modules[package.__name__] = package

from aquamedic_local import protocol
from aquamedic_local.schedule_editor import ScheduleDraft
from aquamedic_local.protocol import Client, LoginError, ProtocolError, UnsupportedController


PASSCODE = bytes.fromhex("0004 11223344")
MODULE = (
    b"0ESP32C304D30Q33030000010303000000000002"
    + bytes(11)
    + b" 00276aa006684c05805c297f60058c3d"
)


def response(command, payload=b""):
    body = bytes.fromhex("00 " + command) + payload
    size = len(body)
    length = bytes([size]) if size < 128 else bytes([0x80 | (size & 127), size >> 7])
    return bytes.fromhex("00000003") + length + body


class ControllerTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.sessions = 0
        self.controls = {}
        self.power_on = True
        self.doser = False
        self.manual_flags = 0
        self.calibration_channel = 3
        self.calibration_ml = 50
        self.calibration_active = False
        self.calibration_duration = 77
        self.intervals = [4, 3, 0]
        self.programs = [bytes(96) for _ in range(3)]
        self.control_sequences = set()
        self.errors = []
        self.handlers = set()
        self.statuses = deque([30, 40])
        self.login_status = b"\x00"
        self.module = MODULE
        self.server = await asyncio.start_server(self.controller, "127.0.0.1", 0)
        self.client = Client("127.0.0.1", self.server.sockets[0].getsockname()[1])

    async def asyncTearDown(self):
        await self.client.close()
        self.server.close()
        await self.server.wait_closed()
        if self.handlers:
            await asyncio.wait_for(asyncio.gather(*self.handlers), 2)
        self.assertEqual(self.errors, [])

    def doser_payload(self):
        flags = 0x30 | self.power_on | self.manual_flags | (0x80 if self.calibration_active else 0)
        prefix = bytes([3, self.calibration_channel - 1, flags, *self.intervals, self.calibration_ml])
        return prefix + b"".join(self.programs) + bytes(8) + bytes([self.calibration_duration, 0, 0])

    async def controller(self, reader, writer):
        task = asyncio.current_task()
        self.handlers.add(task)
        self.sessions += 1
        session = self.sessions

        async def expect(hex_request):
            expected = bytes.fromhex(hex_request)
            self.assertEqual(await reader.readexactly(len(expected)), expected)

        try:
            await expect("00000003 03 00 0006")
            writer.write(response("0007", PASSCODE))
            await expect("00000003 09 00 0008 0004 11223344")
            writer.write(
                response("0009", self.login_status)
                + response("0009", self.login_status)
                + response("0062", b"\x01")
            )
            first = True
            while True:
                await expect("00000003 03 00 0015")
                writer.write(response("0016"))
                if first:
                    await expect("00000003 03 00 0013")
                    writer.write(response("0014", self.module))
                    first = False
                    if session in self.controls:
                        flag, values = self.controls.pop(session)
                        if self.doser:
                            await expect("00000003 04 00 0090 02")
                            writer.write(response("0091", self.doser_payload()))
                            await writer.drain()
                            await expect("00000003 b902 00 0093")
                            sequence = await reader.readexactly(4)
                            self.assertGreater(int.from_bytes(sequence, "big"), 1)
                            self.assertNotIn(sequence, self.control_sequences)
                            self.control_sequences.add(sequence)
                            payload = b'\x01' + flag.to_bytes(3, 'big') + values
                            self.assertEqual(await reader.readexactly(len(payload)), payload)
                            if flag == 1:
                                self.power_on = bool(values[1])
                            elif flag in (2, 4, 8):
                                self.manual_flags = (self.manual_flags & ~flag) | values[1]
                            elif flag in (512, 1024, 2048):
                                index = (512, 1024, 2048).index(flag)
                                self.intervals[index] = values[index + 2]
                            elif flag == 128:
                                self.calibration_active = bool(values[1] & 0x80)
                                if not self.calibration_active:
                                    self.calibration_duration = 83
                            elif flag == 256:
                                self.calibration_channel = values[0] + 1
                            elif flag == 4096:
                                self.calibration_ml = values[5]
                            else:
                                index = (8192, 16384, 32768).index(flag)
                                start = 6 + index * 96
                                self.programs[index] = values[start : start + 96]
                            writer.write(response("0094", sequence))
                            await writer.drain()
                            return
                        expected = (
                            bytes.fromhex("00000003 bd02 00 0093 00000001 01")
                            + bytes(7) + bytes([flag]) + values
                        )
                        self.assertEqual(await reader.readexactly(len(expected)), expected)
                        if flag == 1:
                            self.power_on = bool(values[0])
                        # The actual pump may emit a nonzero flags byte after writes.
                        writer.write(bytes.fromhex("00000003 07 01 0094 00000001"))
                        await writer.drain()
                        return
                await expect("00000003 04 00 0090 02")
                status = self.statuses.popleft()
                if status is None:
                    return
                if status == "timeout":
                    await reader.read()
                    return
                if self.doser:
                    payload = self.doser_payload()
                else:
                    payload = bytes([3, 0x10 | self.power_on, status]) + b"\xee" * 250
                packet = response("0091", payload)
                # Split the header, two-byte variable length and body.
                for start, end in [(0, 2), (2, 5), (5, 6), (6, 9), (9, len(packet))]:
                    writer.write(packet[start:end])
                    await writer.drain()
                    await asyncio.sleep(0.005)
        except (ConnectionError, asyncio.IncompleteReadError):
            pass
        except Exception as err:
            self.errors.append(err)
        finally:
            writer.close()
            try:
                await writer.wait_closed()
            except ConnectionError:
                pass
            finally:
                self.handlers.remove(task)

    async def test_fragmentation_combined_frames_and_reused_session(self):
        first = await self.client.poll()
        second = await self.client.poll()
        self.assertEqual((first.setpoint, second.setpoint), (30, 40))
        self.assertIs(first.received_at.tzinfo, UTC)
        self.assertGreater(second.received_at, first.received_at)
        self.assertEqual(self.sessions, 1)

    async def test_reconnect_after_eof(self):
        self.statuses = deque([30, None, 40])
        self.assertEqual((await self.client.poll()).setpoint, 30)
        with self.assertRaises(asyncio.IncompleteReadError):
            await self.client.poll()
        self.assertEqual((await self.client.poll()).setpoint, 40)
        self.assertEqual(self.sessions, 2)

    async def test_reconnect_after_timeout(self):
        self.statuses = deque(["timeout", 40])
        from unittest.mock import patch

        with patch.object(protocol, "POLL_TIMEOUT", 0.3):
            with self.assertRaises(TimeoutError):
                await self.client.poll()
        self.assertEqual((await self.client.poll()).setpoint, 40)
        self.assertEqual(self.sessions, 2)

    async def test_speed_write_and_readback_use_separate_connections(self):
        self.controls[2] = (32, bytes([0, 40]) + bytes(299))
        self.assertEqual((await self.client.poll()).setpoint, 30)
        await self.client.write_control(speed=40)
        self.assertEqual((await self.client.poll()).setpoint, 40)
        self.assertEqual(self.sessions, 3)
        self.assertFalse(self.controls)

    async def test_power_off_and_on_preserve_speed(self):
        self.controls = {2: (1, bytes(301)), 4: (1, bytes([1]) + bytes(300))}
        self.statuses = deque([40, 40, 40])
        self.assertTrue((await self.client.poll()).power_on)
        await self.client.write_control(power=False)
        after_off = await self.client.poll()
        self.assertFalse(after_off.power_on)
        self.assertEqual(after_off.setpoint, 40)
        await self.client.write_control(power=True)
        after_on = await self.client.poll()
        self.assertTrue(after_on.power_on)
        self.assertEqual(after_on.setpoint, 40)
        self.assertEqual(self.sessions, 5)
        self.assertFalse(self.controls)

    async def test_doser_power_frame_and_timer_status(self):
        self.doser = True
        self.module = b"demo 87c15434fa4b4f18a83e79e8890f2843"
        self.controls = {2: (1, bytes(302)), 4: (1, bytes([0, 1]) + bytes(300))}
        self.statuses = deque([0, 0, 0])
        before = await self.client.poll()
        self.assertEqual(before.model, "reefdoser_evo3")
        self.assertEqual(before.timers, (True, True, False))
        self.assertIsNone(before.setpoint)
        await self.client.write_control(power=False)
        after = await self.client.poll()
        self.assertFalse(after.power_on)
        self.assertEqual(after.timers, before.timers)
        await self.client.write_control(power=True)
        self.assertTrue((await self.client.poll()).power_on)
        self.assertFalse(self.controls)

    async def test_doser_channels_are_written_independently(self):
        self.doser = True
        self.module = b"demo 87c15434fa4b4f18a83e79e8890f2843"
        self.statuses = deque([0] * 7)
        before = await self.client.poll()
        self.assertEqual(before.manual_channels, (False, False, False))
        for channel in (1, 2, 3):
            flag = 1 << channel
            first_write = 2 + (channel - 1) * 4
            self.controls[first_write] = (flag, bytes([0, flag]) + bytes(300))
            self.controls[first_write + 2] = (flag, bytes(302))

            await self.client.write_control(power=True, channel=channel)
            after_on = await self.client.poll()
            self.assertEqual(
                after_on.manual_channels,
                tuple(index == channel for index in (1, 2, 3)),
            )
            self.assertEqual(after_on.timers, before.timers)
            self.assertEqual(after_on.power_on, before.power_on)
            await self.client.write_control(power=False, channel=channel)
            self.assertEqual((await self.client.poll()).manual_channels, before.manual_channels)
        self.assertFalse(self.controls)
        self.assertEqual(len(self.control_sequences), 6)

    async def test_doser_fresh_session_per_poll_and_retry_after_eof(self):
        self.doser = True
        self.module = b"demo 87c15434fa4b4f18a83e79e8890f2843"
        self.statuses = deque([0, None, 0])

        self.assertTrue((await self.client.poll()).power_on)
        self.assertEqual(self.sessions, 1)
        self.assertTrue((await self.client.poll()).power_on)
        self.assertEqual(self.sessions, 3)

    async def test_doser_failed_retry_is_reported(self):
        self.doser = True
        self.module = b"demo 87c15434fa4b4f18a83e79e8890f2843"
        self.statuses = deque([None, None])

        with self.assertRaises(asyncio.IncompleteReadError):
            await self.client.poll()
        self.assertEqual(self.sessions, 2)

    async def test_doser_intervals_are_written_independently(self):
        self.doser = True
        self.module = b"demo 87c15434fa4b4f18a83e79e8890f2843"
        self.statuses = deque([0] * 4)
        before = await self.client.poll()
        self.assertEqual(tuple(p.interval for p in before.dosing_programs), (4, 3, 0))
        values = [4, 3, 0]
        for channel, interval in ((1, 0), (2, 30), (3, 17)):
            expected = bytearray(302)
            expected[channel + 1] = interval
            self.controls[channel * 2] = (1 << (channel + 8), bytes(expected))
            await self.client.write_control(channel=channel, interval=interval)
            after = await self.client.poll()
            values[channel - 1] = interval
            self.assertEqual([p.interval for p in after.dosing_programs], values)
            self.assertEqual(after.timers, before.timers)
            self.assertEqual(after.manual_channels, before.manual_channels)
            self.assertEqual([p.slots for p in after.dosing_programs], [p.slots for p in before.dosing_programs])
        self.assertFalse(self.controls)

    async def test_doser_schedule_edits_only_one_slot_and_can_clear_it(self):
        self.doser = True
        self.module = b"demo 87c15434fa4b4f18a83e79e8890f2843"
        self.statuses = deque([0] * 3)
        self.programs[0] = bytes.fromhex("0d 0b 00 02") + bytes(92)
        existing = bytes.fromhex("0b 00 00 01") + bytes(88) + bytes.fromhex("16 00 00 04")
        self.programs[1] = existing
        before = await self.client.poll()

        updated = existing[:4] + bytes.fromhex("0a 1e 00 03") + existing[8:]
        self.controls[2] = (16384, bytes(102) + updated + bytes(104))
        result = await self.client.write_control(
            channel=2, schedule_entry=protocol.DoseSlot(10, 30, 3, 2)
        )
        self.assertEqual(result, updated)
        after = await self.client.poll()
        self.assertEqual(after.dosing_programs[1].raw, updated)
        self.assertEqual([slot.slot for slot in after.dosing_programs[1].slots], [1, 2, 24])
        self.assertEqual(after.dosing_programs[::2], before.dosing_programs[::2])
        self.assertEqual(after.timers, before.timers)
        self.assertEqual(after.manual_channels, before.manual_channels)

        self.controls[4] = (16384, bytes(102) + existing + bytes(104))
        result = await self.client.write_control(
            channel=2, schedule_entry=protocol.DoseSlot(0, 0, 0, 2)
        )
        self.assertEqual(result, existing)
        self.assertEqual((await self.client.poll()).dosing_programs, before.dosing_programs)
        self.assertFalse(self.controls)

    async def test_calibration_writes_only_selection_or_reference_volume(self):
        self.doser = True
        self.module = b"demo 87c15434fa4b4f18a83e79e8890f2843"
        self.statuses = deque([0] * 5)
        self.controls = {
            2: (256, bytes(302)),
            4: (256, bytes([1]) + bytes(301)),
            6: (4096, bytes(5) + bytes([40]) + bytes(296)),
        }
        original = await self.client.poll()
        self.assertEqual(original.calibration, protocol.CalibrationStatus(3, 50, 77))
        for channel in (1, 2):
            await self.client.write_control(calibration_channel=channel)
            self.assertEqual((await self.client.poll()).calibration.channel, channel)
        await self.client.write_control(calibration_channel=2, calibration_ml=40)
        updated = await self.client.poll()
        self.assertEqual(updated.calibration, protocol.CalibrationStatus(2, 40, 77))
        self.assertEqual(updated.dosing_programs, original.dosing_programs)
        self.assertEqual(updated.manual_channels, original.manual_channels)
        self.assertEqual(updated.timers, original.timers)
        self.assertFalse(self.controls)

    async def test_calibration_rejects_stale_channel_or_active_session(self):
        self.doser = True
        self.module = b"demo 87c15434fa4b4f18a83e79e8890f2843"
        self.statuses = deque([0, 0])
        with self.assertRaisesRegex(ProtocolError, "channel has changed"):
            await self.client.write_control(calibration_channel=1, calibration_ml=40)
        self.calibration_active = True
        with self.assertRaisesRegex(ProtocolError, "Calibration is active"):
            await self.client.write_control(calibration_channel=1)

    async def test_calibration_start_and_stop_for_each_channel(self):
        self.doser = True
        self.module = b"demo 87c15434fa4b4f18a83e79e8890f2843"
        self.statuses = deque([0] * 7)
        before = await self.client.poll()
        for channel in (1, 2, 3):
            self.calibration_channel = channel
            start_session = 2 + (channel - 1) * 4
            self.controls[start_session] = (128, bytes([0, 128]) + bytes(300))
            self.controls[start_session + 2] = (128, bytes(302))

            await self.client.write_control(
                calibration_run=True, calibration_channel=channel, calibration_ml=50
            )
            on = await self.client.poll()
            self.assertEqual(on.calibration.channel, channel)
            self.assertTrue(on.calibration.active)

            await self.client.write_control(calibration_run=False)
            off = await self.client.poll()
            self.assertFalse(off.calibration.active)
            self.assertEqual(off.calibration.duration_seconds, 83)
            self.assertEqual(off.dosing_programs, before.dosing_programs)
            self.assertEqual(off.manual_channels, before.manual_channels)
            self.assertEqual(off.timers, before.timers)
        self.assertFalse(self.controls)

    async def test_calibration_start_rejects_stale_channel_or_amount(self):
        self.doser = True
        self.module = b"demo 87c15434fa4b4f18a83e79e8890f2843"
        self.statuses = deque([0, 0])
        for channel, amount in ((1, 50), (3, 60)):
            with self.assertRaisesRegex(ProtocolError, "channel or volume has changed"):
                await self.client.write_control(
                    calibration_run=True, calibration_channel=channel, calibration_ml=amount
                )
        self.assertFalse(self.calibration_active)

    async def test_invalid_controls_do_not_connect(self):
        for kwargs in ({}, {"speed": 0}, {"speed": 101}, {"speed": 40.5},
                       {"power": True, "speed": 40}, {"power": True, "channel": 4},
                       {"interval": 31, "channel": 1}, {"interval": 1.5, "channel": 1},
                       {"interval": 0}, {"interval": 0, "power": True, "channel": 1}):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                await self.client.write_control(**kwargs)
        self.assertEqual(self.sessions, 0)

    async def test_login_rejected(self):
        self.login_status = b"\x01"
        with self.assertRaises(LoginError):
            await self.client.poll()

    async def test_unknown_module_rejected(self):
        self.module = b"other controller"
        with self.assertRaises(UnsupportedController):
            await self.client.poll()

    async def test_invalid_setpoint_rejected(self):
        self.statuses = deque([101])
        with self.assertRaises(ProtocolError):
            await self.client.poll()


class DosingProgramTests(unittest.TestCase):
    def test_schedule_draft_retains_the_other_value(self):
        status = bytearray(306)
        status[7:11] = bytes.fromhex("0d 0b 00 02")
        program = protocol.decode_dosing_program(status, 0)
        self.assertEqual(ScheduleDraft().effective(program), protocol.DoseSlot(13, 11, 2, 1))
        self.assertEqual(
            ScheduleDraft(at=time(14, 30)).effective(program), protocol.DoseSlot(14, 30, 2, 1)
        )
        self.assertEqual(
            ScheduleDraft(amount_ml=0).effective(program), protocol.DoseSlot(13, 11, 0, 1)
        )
        self.assertEqual(ScheduleDraft(slot=2).effective(program), protocol.DoseSlot(0, 0, 0, 2))

    def test_device_program_offsets_and_totals(self):
        status = bytearray(306)
        status[:11] = bytes.fromhex("03 00 31 04 03 00 32 0d 0b 00 02")
        status[103:107] = bytes.fromhex("0b 00 00 01")
        programs = [protocol.decode_dosing_program(status, index) for index in range(3)]

        self.assertEqual([program.interval for program in programs], [4, 3, 0])
        self.assertEqual([program.total_ml for program in programs], [2, 1, 0])
        self.assertEqual([slot.time for slot in programs[0].slots], ["13:11"])
        self.assertEqual([slot.time for slot in programs[1].slots], ["11:00"])
        self.assertEqual(programs[2].slots, ())

    def test_midnight_and_last_slot_with_multibyte_amount(self):
        status = bytearray(306)
        status[7:11] = bytes.fromhex("00 00 00 02")
        status[99:103] = bytes.fromhex("17 3b 01 02")
        program = protocol.decode_dosing_program(status, 0)

        self.assertEqual([slot.time for slot in program.slots], ["00:00", "23:59"])
        self.assertEqual(program.total_ml, 260)
        self.assertEqual(protocol.decode_dosing_program(status, 1).total_ml, 0)

    def test_invalid_time_does_not_produce_a_misleading_total(self):
        status = bytearray(306)
        status[7:11] = bytes.fromhex("18 00 00 01")
        program = protocol.decode_dosing_program(status, 0)

        self.assertEqual(program.invalid_slots, (1,))
        self.assertIsNone(program.total_ml)


class CalibrationTests(unittest.TestCase):
    def test_device_calibration_status(self):
        status = bytearray(306)
        status[1] = 1
        status[6] = 50
        status[303] = 77
        self.assertEqual(
            protocol.decode_calibration(status), protocol.CalibrationStatus(2, 50, 77)
        )

    def test_out_of_range_fields_are_unknown(self):
        status = bytearray(306)
        status[1] = 3
        status[303] = 255
        self.assertEqual(
            protocol.decode_calibration(status), protocol.CalibrationStatus(None, None, None)
        )


class FrameTests(unittest.IsolatedAsyncioTestCase):
    async def test_malformed_headers_lengths_and_flags(self):
        for packet in (
            "00000004",
            "00000003 80 80 80",
            "00000003 82 80 01",
            "00000003 02",
            "00000003 03 01 0091",
        ):
            with self.subTest(packet=packet):
                reader = asyncio.StreamReader()
                reader.feed_data(bytes.fromhex(packet))
                reader.feed_eof()
                with self.assertRaises(ProtocolError):
                    await protocol.read_frame(reader)
