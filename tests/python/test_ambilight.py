"""Tests for following a TV's Ambilight.

Run with: python -m unittest discover -s tests/python
"""

import asyncio
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

import test_hub  # noqa: F401 - puts the Home Assistant stubs in place
from test_hub import DID, OTHER_DID, _device, _hub

from custom_components.fastcon import hub as hub_module
from custom_components.fastcon.ambilight import (
    JOIN_DURATION,
    LOST_AFTER,
    REFRESH_INTERVAL,
    RESPONSES,
    SETTLE_AFTER,
    SETTLE_DURATION,
    STREAM_DURATION,
    AmbilightFollower,
    Target,
    _perceived,
    _pixels,
    differs,
    position_color,
    side_color,
    smooth,
)
from custom_components.fastcon.light import FastconAllLights, FastconGroupLight, FastconLight
from custom_components.fastcon.mgmt import (
    MGMT_OP_REMOVE_ADVERTISING,
    MgmtAdvertiser,
    MgmtStatusError,
)
from custom_components.fastcon.protocol import (
    LIGHT_CCT,
    LIGHT_RGBW,
    light_off,
    light_on,
    light_rgb,
)

THIRD_DID = "0A0B0C0D0E0F"


def frame(**sides) -> dict:
    """An Ambilight frame with two equal pixels per side."""
    return {
        "layer1": {
            side: {str(i): dict(zip("rgb", color)) for i in range(2)}
            for side, color in sides.items()
        }
    }


RED = frame(left=(255, 0, 0), top=(255, 0, 0), right=(255, 0, 0))
BLACK = frame(left=(0, 0, 0), top=(0, 0, 0), right=(0, 0, 0))


class ColorTest(unittest.TestCase):
    def test_one_colour_is_kept(self):
        self.assertEqual(side_color(RED, ("left",)), (255, 0, 0))

    def test_sides_are_told_apart(self):
        two = frame(left=(255, 0, 0), right=(0, 0, 200))
        self.assertEqual(side_color(two, ("left",)), (255, 0, 0))
        self.assertEqual(side_color(two, ("right",)), (0, 0, 200))

    def test_missing_side_falls_back_to_the_others(self):
        self.assertEqual(side_color(RED, ("bottom",)), (255, 0, 0))

    def test_vivid_pixels_win_over_grey(self):
        r, g, b = side_color(frame(left=(200, 0, 0), top=(200, 200, 200)), ("left", "top"))
        self.assertAlmostEqual(r, 200)
        self.assertLess(g, 20)
        self.assertLess(b, 20)

    def test_black_frame(self):
        self.assertEqual(side_color(BLACK, ("left",)), (0, 0, 0))

    def test_nonsense_from_the_tv_is_ignored(self):
        for bad in ({}, [], {"layer1": None}, {"layer1": {"left": [1]}},
                    {"layer1": {"left": {"0": {"r": "x", "g": 1, "b": 2}}}},
                    {"layer1": {"left": {"0": {"r": float("nan"), "g": 1, "b": 2}}}},
                    {"layer1": {"left": {"0": None}}}):
            self.assertIsNone(side_color(bad, ("left",)), bad)
        self.assertEqual(side_color(frame(left=(999, -5, 0)), ("left",)), (255, 0, 0))

    def test_a_hostile_tv_cannot_crash_or_hold_up_home_assistant(self):
        huge = 10**400
        for bad in (
            {"layer1": {"left": {"0": {"r": huge, "g": 0, "b": 0}}}},
            {"layer1": {"left": {"9" * 400: {"r": 1, "g": 2, "b": 3}}}},
            {"layer1": {"left": {"9" * 9999: {"r": 1, "g": 2, "b": 3}}}},
        ):
            self.assertIsNone(side_color(bad, ("left",)))
        side = {str(i): {"r": 9, "g": 9, "b": 9} for i in range(50000)}
        frame = {f"layer{i}": {"left": side} for i in range(50)}
        self.assertLessEqual(len(_pixels(frame)), 8 * 200)

    def test_position_picks_the_nearest_part_of_the_edge(self):
        # Pixels run clockwise: left upwards, top to the right, right downwards
        rainbow = {"layer1": {
            "left": {"0": dict(r=0, g=0, b=0), "1": dict(r=250, g=0, b=0)},
            "top": {str(i): dict(r=250 - 80 * i, g=0, b=80 * i) for i in range(4)},
            "right": {"0": dict(r=0, g=0, b=250), "1": dict(r=0, g=0, b=0)},
        }}
        left, middle, right = (position_color(rainbow, (x, 1)) for x in (-1, 0, 1))
        self.assertGreater(left[0], 4 * left[2])
        self.assertGreater(right[2], 4 * right[0])
        self.assertAlmostEqual(middle[0], middle[2], delta=30)
        self.assertLess(max(position_color(rainbow, (-1, -1))), max(left))
        self.assertIsNone(position_color({}, (0, 1)))

    def test_position_on_a_tv_without_lights_at_the_top(self):
        two = frame(left=(200, 0, 0), right=(0, 0, 200))
        self.assertGreater(position_color(two, (-0.5, 1))[0], 150)
        r, _, b = position_color(two, (0, 1))
        self.assertAlmostEqual(r, b)

    def test_smoothing_does_not_depend_on_the_frame_rate(self):
        once = smooth((0, 0, 0), (200, 0, 0), 0.5, 0.35)
        twice = smooth(smooth((0, 0, 0), (200, 0, 0), 0.25, 0.35), (200, 0, 0), 0.25, 0.35)
        self.assertAlmostEqual(once[0], twice[0])
        self.assertEqual(smooth((0, 0, 0), (200, 0, 0), 0.1, 0), (200, 0, 0))

    def test_a_cut_becomes_small_steps_that_look_equal(self):
        constant, speed = RESPONSES["gentle"]
        color, steps = (0.0, 0.0, 0.0), []
        for _ in range(40):
            new = smooth(color, (255, 128, 0), 0.25, constant, speed)
            steps.append(max(abs(n - c) for n, c in zip(_perceived(new), _perceived(color))))
            color = new
        self.assertLess(max(steps), 0.1)
        self.assertAlmostEqual(steps[0], steps[5])
        for got, wanted in zip(color, (255, 128, 0)):
            self.assertAlmostEqual(got, wanted, delta=3)
        # A late frame doesn't make up for it with a jump
        late = smooth((0, 0, 0), (255, 255, 255), 30, constant, speed)
        self.assertLess(max(_perceived(late)), 0.1)

    def test_invisible_changes_are_not_different(self):
        self.assertFalse(differs(light_rgb(200, 0, 55, 100), light_rgb(201, 0, 54, 101)))
        self.assertTrue(differs(light_rgb(200, 0, 55, 100), light_rgb(200, 0, 55, 90)))
        self.assertTrue(differs(light_rgb(255, 0, 0, 100), light_rgb(0, 255, 0, 100)))


class FollowerTest(unittest.TestCase):
    def setUp(self):
        self.lights = [_device(), _device(OTHER_DID), _device(THIRD_DID)]
        self.sent, self.once = [], []
        self.follower = AmbilightFollower(
            AsyncMock(),
            lambda *args: self.sent.append(args),
            lambda *args: self.once.append(args),
            lambda: self.lights,
            "fast",
        )

    def _follow(self, *lights, effect="Ambilight", level=127, **kwargs):
        self.follower.follow(lights, effect, level, light_on(50), **kwargs)

    def test_all_lights_get_one_command(self):
        self._follow(*self.lights)
        self.assertTrue(self.follower.process(RED, 0))
        dids = frozenset(d.did for d in self.lights)
        self.assertEqual(
            self.sent, [(Target(dids, 0), light_rgb(255, 0, 0, 127), STREAM_DURATION)]
        )

    def test_a_whole_group_gets_one_command_and_part_of_it_single_ones(self):
        self.lights[0].group = self.lights[1].group = 3
        self._follow(*self.lights[:2])
        self.follower.process(RED, 0)
        self.assertEqual([t.group for t, *_ in self.sent], [3])
        self.sent.clear()
        self.follower.release((OTHER_DID,))
        self.follower.process(RED, 1)
        self.assertEqual([t for t, *_ in self.sent], [Target(frozenset((DID,)))])

    def test_lights_on_different_sides_get_their_own_colour(self):
        self._follow(self.lights[0], effect="Ambilight left")
        self._follow(self.lights[1], effect="Ambilight right")
        self.follower.process(frame(left=(255, 0, 0), right=(0, 0, 255)), 0)
        self.assertEqual(
            {tuple(t.dids)[0]: c for t, c, _ in self.sent},
            {DID: light_rgb(255, 0, 0, 127), OTHER_DID: light_rgb(0, 0, 255, 127)},
        )

    def test_by_position_each_light_gets_its_own_colour(self):
        self.lights[0].position, self.lights[1].position = (-1, 1), (1, 1)
        for light in self.lights[:2]:
            light.group = 1
        self._follow(*self.lights, effect="Ambilight by position")
        self.follower.process(frame(left=(255, 0, 0), right=(0, 0, 255)), 0)
        self.assertEqual(self.sent.pop(0)[2], JOIN_DURATION)
        colors = {tuple(t.dids)[0]: c for t, c, _ in self.sent}
        self.assertEqual(len(colors), 3)
        self.assertGreater(colors[DID][2], colors[DID][1])  # red over blue
        self.assertGreater(colors[OTHER_DID][1], colors[OTHER_DID][2])
        self.assertLess(self.sent[0][2], STREAM_DURATION)

    def test_two_rows_of_lights_need_one_command_per_pair(self):
        self.lights[:] = [_device(f"{i:012X}") for i in range(1, 9)]
        for i, light in enumerate(self.lights):
            light.position = ((-1, -0.35, 0.35, 1)[i % 4], 1)
        self._follow(*self.lights, effect="Ambilight by position")
        picture = frame(left=(255, 0, 0), top=(0, 255, 0), right=(0, 0, 255))
        self.follower.process(picture, 0)
        self.assertEqual([d for *_, d in self.sent].count(JOIN_DURATION), 1)
        self.assertEqual(len(self.sent), 1 + 8)
        self.sent.clear()
        for i, light in enumerate(self.lights):
            light.group = i % 4 + 1  # front and back light of a pair
        self._follow(*self.lights, effect="Ambilight by position")
        self.follower.process(picture, 1)
        self.assertEqual([(t.group, len(t.dids)) for t, *_ in self.sent],
                         [(1, 2), (2, 2), (3, 2), (4, 2)])

    def test_lights_come_on_together_and_only_then_take_their_own_colours(self):
        self._follow(self.lights[0], effect="Ambilight left")
        self._follow(*self.lights[1:], effect="Ambilight right")
        picture = frame(left=(255, 0, 0), right=(255, 0, 0))
        self.follower.process(picture, 0)
        everyone = frozenset(light.did for light in self.lights)
        self.assertEqual(
            self.sent[0], (Target(everyone, 0), light_rgb(255, 0, 0, 127), JOIN_DURATION)
        )
        self.assertEqual(len(self.sent), 4)
        # Not again for a new brightness, but for lights that were off since
        self.sent.clear()
        self._follow(*self.lights[1:], effect="Ambilight right", level=60)
        self.follower.process(picture, 1)
        self.assertNotIn(JOIN_DURATION, [d for *_, d in self.sent])
        self.follower.release(everyone)
        self._follow(*self.lights, effect="Ambilight by position", restored=True)
        self.follower.process(picture, 2)
        self.assertNotIn(JOIN_DURATION, [d for *_, d in self.sent])

    def test_brightness_caps_the_level_and_black_dims_but_keeps_the_hue(self):
        self._follow(self.lights[0], level=60)
        self.follower.process(RED, 0)
        self.follower.process(BLACK, 1)
        self.assertEqual(
            [c for _, c, _ in self.sent], [light_rgb(255, 0, 0, 60), light_rgb(255, 0, 0, 5)]
        )

    def test_still_picture_is_sent_once_settled_once_then_rarely(self):
        self._follow(self.lights[0])
        now = 0.0
        while now < SETTLE_AFTER + REFRESH_INTERVAL - 1:
            self.follower.process(RED, now)
            now += 0.25
        self.assertEqual([d for *_, d in self.sent], [STREAM_DURATION, SETTLE_DURATION])
        self.follower.process(RED, now + 2)
        self.assertEqual(len(self.sent), 3)

    def test_tv_off_gives_lights_their_own_colour_once(self):
        self._follow(self.lights[0])
        self.follower.process(RED, 0)
        self.assertFalse(self.follower.process(None, LOST_AFTER - 1))
        self.assertEqual(self.once, [])
        self.follower.process(None, LOST_AFTER + 1)
        self.follower.process(None, LOST_AFTER + 9)
        self.assertEqual(self.once, [(Target(frozenset((DID,))), light_on(50))])
        self.sent.clear()
        self.follower.process(RED, 100)
        self.assertEqual(len(self.sent), 1)

    def test_restored_lights_are_left_alone_while_the_tv_is_off(self):
        self._follow(self.lights[0], restored=True)
        self.follower.process(None, 0)
        self.assertEqual(self.once, [])


class LoopTest(unittest.IsolatedAsyncioTestCase):
    async def test_errors_are_logged_once_and_without_the_tvs_answer(self):
        read = AsyncMock(side_effect=OSError("http://10.0.0.9 said: private"))
        follower = AmbilightFollower(
            read, lambda *a: None, lambda *a: None, lambda: [_device()], "fast"
        )
        task = asyncio.create_task(follower.run())
        with self.assertLogs("custom_components.fastcon.ambilight", "WARNING") as logs:
            for _ in range(3):
                follower.follow([_device()], "Ambilight", 127, light_on(9))
                await asyncio.sleep(0.02)
            read.side_effect, read.return_value = None, RED
            follower.process = MagicMock(side_effect=RuntimeError)
            for _ in range(3):
                follower.follow([_device()], "Ambilight", 127, light_on(9))
                await asyncio.sleep(0.02)
        task.cancel()
        self.assertEqual(len(logs.output), 2)
        self.assertNotIn("10.0.0.9", "".join(logs.output))

    async def test_reads_nothing_until_a_light_follows_and_survives_errors(self):
        read = AsyncMock(side_effect=[OSError("gone"), RED, RED, RED, RED, RED, RED])
        sent = []
        follower = AmbilightFollower(
            read, lambda *a: sent.append(a), lambda *a: None, lambda: [_device()], "fast"
        )
        task = asyncio.create_task(follower.run())
        await asyncio.sleep(0.05)
        read.assert_not_called()
        with self.assertLogs("custom_components.fastcon.ambilight", "WARNING"):
            follower.follow([_device()], "Ambilight", 127, light_on(9))
            await asyncio.sleep(0.05)
        follower.follow([_device()], "Ambilight", 127, light_on(9))
        await asyncio.sleep(0.1)
        self.assertEqual(sent[0][1], light_rgb(255, 0, 0, 127))
        follower.release((DID,))
        await asyncio.sleep(0.3)
        calls = read.call_count
        await asyncio.sleep(0.4)
        self.assertEqual(read.call_count, calls)
        task.cancel()


class HubTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.hub = _hub()
        self.hub.ambilight = AmbilightFollower(
            AsyncMock(return_value=None),
            self.hub._async_stream,
            self.hub._async_send_target,
            lambda: list(self.hub.devices.values()),
            "fast",
        )
        for did in (DID, OTHER_DID):
            device = _device(did)
            device.group = 1
            self.hub.devices[did] = device
        self.hub.groups[1] = "Spots"
        self.light = FastconLight(self.hub, self.hub.devices[DID])
        self.other = FastconLight(self.hub, self.hub.devices[OTHER_DID])

    def _entity(self, cls, *args):
        entity = cls(self.hub, *args)
        entity.hass = self.hub.hass
        return entity

    def _streams(self):
        return [c for c in self.hub._pending.values() if c.stream is not None]

    async def test_effects_are_only_offered_with_a_tv(self):
        self.assertIn("Ambilight left", self.light.effect_list)
        self.hub.ambilight = None
        self.assertNotIn("Ambilight left", self.light.effect_list)

    async def test_a_group_follows_and_a_colour_takes_one_light_out(self):
        await self._entity(FastconGroupLight, 1).async_turn_on(effect="Ambilight")
        self.hub.ambilight.process(RED, 0)
        self.assertEqual([len(c.targets) for c in self._streams()], [2])
        await self.light.async_turn_on(rgb_color=(0, 0, 255))
        self.assertEqual(self._streams(), [])
        self.assertIsNone(self.light._attr_effect)
        self.hub.ambilight.process(RED, 1)
        self.assertEqual([c.targets for c in self._streams()], [{OTHER_DID}])

    async def test_off_stops_following_and_on_goes_on(self):
        await self.light.async_turn_on(effect="Ambilight left", brightness=128)
        self.assertTrue(self.hub.ambilight.following(DID))
        await self.light.async_turn_off()
        self.assertFalse(self.hub.ambilight.following(DID))
        self.assertEqual(self.hub._pending[f"light:{DID}"].action(), "light off")
        await self.light.async_turn_on()
        self.assertTrue(self.hub.ambilight.following(DID))
        self.assertEqual(self.light._attr_effect, "Ambilight left")

    async def test_another_effect_all_off_and_removing_stop_following(self):
        for stop in (
            lambda: self.hub.async_send_effect([self.hub.devices[DID]], self.hub.effects[0]),
            lambda: self.hub.async_send_all(light_off()),
            lambda: self.hub.async_send_group(1, light_off()),
            lambda: self.hub.async_remove_device(DID),
        ):
            self.setUp()
            await self.light.async_turn_on(effect="Ambilight")
            stop()
            self.assertFalse(self.hub.ambilight.following(DID))

    async def test_lights_without_colour_just_come_on(self):
        self.hub.devices[OTHER_DID].device_type = LIGHT_CCT
        await self._entity(FastconAllLights).async_turn_on(effect="Ambilight")
        self.assertTrue(self.hub.ambilight.following(DID))
        self.assertFalse(self.hub.ambilight.following(OTHER_DID))
        self.assertIn(f"light:{OTHER_DID}", self.hub._pending)

    async def test_each_light_type_gets_its_own_update(self):
        self.hub.devices[OTHER_DID].device_type = LIGHT_RGBW
        await self._entity(FastconAllLights).async_turn_on(effect="Ambilight")
        self.hub.ambilight.process(RED, 0)
        self.assertEqual(len(self._streams()), 2)

    async def test_other_commands_are_not_starved_and_updates_are_not_logged(self):
        aired = []

        async def advertise(_manufacturer, payload, duration, interval_ms=None):
            aired.append(interval_ms)
            await asyncio.sleep(duration)

        self.hub._advertiser.advertise = advertise
        self.hub.duration = 0.6
        task = asyncio.create_task(self.hub._async_send_loop())

        async def stream():
            for i in range(60):
                self.hub._async_stream(
                    Target(frozenset((DID,))), light_rgb(i * 4, 255, 0, 100), 0.05
                )
                await asyncio.sleep(0.02)

        streaming = asyncio.create_task(stream())
        await asyncio.sleep(0.1)
        self.hub.async_send_light(self.hub.devices[OTHER_DID], light_off())
        await streaming
        task.cancel()
        self.assertEqual([r["action"] for r in self.hub.recent_broadcasts], ["light off"])
        self.assertIn(None, aired)
        self.assertGreater(aired.count(hub_module.STREAM_INTERVAL), 5)

    async def test_the_next_step_waits_until_all_lights_had_the_last(self):
        async def advertise(_manufacturer, _payload, duration, interval_ms=None):
            await asyncio.sleep(duration)

        self.hub._advertiser.advertise = advertise
        await self.hub._async_streams_sent()  # nothing to wait for
        task = asyncio.create_task(self.hub._async_send_loop())
        for did in (DID, OTHER_DID):
            self.hub._async_stream(Target(frozenset((did,))), light_on(9), 0.06)
        await self.hub._async_streams_sent()
        self.assertEqual(self._streams(), [])
        self.hub._async_stream(Target(frozenset((DID,))), light_on(9), SETTLE_DURATION)
        await self.hub._async_streams_sent()
        self.assertEqual(len(self._streams()), 1)
        task.cancel()

    async def test_failing_updates_are_logged_once(self):
        self.hub._advertiser.advertise = AsyncMock(side_effect=OSError("no adapter"))
        task = asyncio.create_task(self.hub._async_send_loop())
        with self.assertLogs("custom_components.fastcon.hub", "ERROR") as logs:
            for i in range(5):
                self.hub._async_stream(Target(frozenset((DID,))), light_on(i + 9), 0.05)
                await asyncio.sleep(0.08)
        task.cancel()
        self.assertEqual(len(logs.output), 1)


class StopAdvertisingTest(unittest.IsolatedAsyncioTestCase):
    async def test_a_lost_reply_is_asked_for_again(self):
        gone = MgmtStatusError(MGMT_OP_REMOVE_ADVERTISING, 0x0D)
        for replies, warns in (
            ([TimeoutError(), b""], False),
            ([TimeoutError(), gone], False),
            ([gone], False),
            ([TimeoutError(), TimeoutError()], True),
        ):
            advertiser = MgmtAdvertiser("hci0", 100)
            advertiser._request = AsyncMock(side_effect=replies)
            with patch("custom_components.fastcon.mgmt._LOGGER.warning") as warning:
                await advertiser._remove(5)
            self.assertEqual(advertiser._request.await_count, len(replies))
            self.assertEqual(warning.called, warns)


class RelayTest(unittest.TestCase):
    def test_a_light_passing_our_packet_on_is_not_an_echo(self):
        hub = _hub()
        hub.devices[DID] = _device()
        payload = hub._builder.light(1, hub.phone_key, light_on(9))
        hub._sent_payloads.append(payload)
        own = bytes.fromhex(DID)[::-1].hex(":")
        for address, direction in (
            ("6E400001-B5A3-F393-E0A9-E50E24DCCA9E", "echo"),  # as macOS names devices
            (own, "received"), ("11:22:33:44:55:66", "received"), ("02:00:00:00:00:01", "echo"),
        ):
            info = type("Info", (), {})()
            info.manufacturer_data, info.address, info.rssi = {0xFFF0: payload}, address, -60
            hub._record_broadcast(info, payload)
            self.assertEqual(hub.recent_broadcasts[-1]["direction"], direction)


class SaveTest(unittest.IsolatedAsyncioTestCase):
    async def test_changes_are_written_on_unload(self):
        hub = _hub()
        hub._store.async_save = AsyncMock()
        await hub.async_save_pending()
        hub._store.async_save.assert_not_called()
        hub.async_set_auto_bind(True)
        await hub.async_save_pending()
        self.assertTrue(hub._store.async_save.call_args.args[0]["auto_bind"])


class PairingTest(unittest.TestCase):
    """Announcements aren't authenticated, so only a scan opens the door."""

    def setUp(self):
        self.hub = _hub()
        self.hub._hubs = lambda: [self.hub]
        self.hub.async_add_device = lambda device: self.hub.devices.update({device.did: device})
        self.bound = []
        self.hub.async_bind = lambda device, pending=True: self.bound.append(device.did)

    def _announce(self, did: str = DID) -> None:
        payload = bytes(a ^ b for a, b in zip(b"\x10\x00\x00\x00", b"\x5e\x36\x7b\xc4"))
        payload += bytes.fromhex(did) + b"\xa1\xa8" + b"\x01\x02\x03\x04"
        info = type("Info", (), {})()
        info.manufacturer_data = {0xFFF0: payload}
        info.address, info.rssi = "11:22:33:44:55:66", -50
        self.hub._async_on_advertisement(info, None)

    def test_without_a_scan_nothing_is_added_or_sent_the_key(self):
        self.hub.auto_bind = True
        self._announce()
        self.assertEqual((self.hub.devices, self.bound), ({}, []))

    def test_imitating_a_known_light_does_not_get_the_key(self):
        self.hub.auto_bind = True
        self.hub.devices[DID] = _device()
        self._announce()
        self.assertEqual(self.bound, [])
        self.hub.async_scan()
        self.hub._last_auto_bind.clear()
        self._announce()
        self.assertEqual(self.bound, [DID])

    def test_after_a_scan_lights_are_added(self):
        self.hub.auto_bind = True
        self.hub.async_scan()
        self._announce()
        self.assertEqual((list(self.hub.devices), self.bound), ([DID], [DID]))
        self.hub.last_scan -= hub_module.PAIRING_WINDOW
        self._announce(OTHER_DID)
        self.assertEqual(list(self.hub.devices), [DID])

    def _receive(self, address: str, payload: str) -> None:
        info = type("Info", (), {})()
        info.manufacturer_data = {0xFFF0: bytes.fromhex(payload)}
        info.address, info.rssi = address, -70
        self.hub._async_on_advertisement(info, None)

    def test_lights_that_send_from_their_own_address(self):
        # Laid out like those of Dusktec TD3C001 downlights, with made-up IDs
        self.hub.async_scan()
        self._receive("01:C3:B2:A1:00:02", "4e367ac40200a1b2c301a1a85e367bc4")
        self._receive("02:C3:B2:A1:00:02", "4e367fc40200a1b2c302a1a85e367bc4")
        self.assertEqual(
            [(d.did, d.mesh_address, d.device_type) for d in self.hub.devices.values()],
            [("0200A1B2C301", 1, LIGHT_RGBW), ("0200A1B2C302", 4, LIGHT_RGBW)],
        )
        # The same message from somebody else's address doesn't count
        self._receive("03:C3:B2:A1:00:03", "4e3673c40200a1b2c303a1a85e367bc4")
        self.assertEqual(len(self.hub.devices), 2)

    def test_a_flood_of_made_up_lights_ends_at_the_address_range(self):
        self.hub.async_scan()
        for i in range(400):
            self._announce(f"{i:012X}")
        self.assertEqual(len(self.hub.devices), 239)


if __name__ == "__main__":
    unittest.main()
