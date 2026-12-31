"""Follow a Philips TV's Ambilight with colour lights.

The TV's colours are read through Home Assistant's Philips TV integration
(philips_js), so there is nothing extra to pair. Lights follow while one of
AMBILIGHT_EFFECTS is their effect.

No Home Assistant imports, so all of it can be unit tested on its own.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass
from itertools import islice
import logging
import math
import time
from typing import Protocol

from .protocol import light_rgb

_LOGGER = logging.getLogger(__name__)

SIDES = ("left", "top", "right", "bottom")
# Effect name -> TV sides whose colours it follows
AMBILIGHT_EFFECTS: dict[str, tuple[str, ...]] = {
    "Ambilight": SIDES,
    "Ambilight left": ("left",),
    "Ambilight top": ("top",),
    "Ambilight right": ("right",),
    "Ambilight bottom": ("bottom",),
    # Each light shows the part of the picture it is nearest to (see position_color)
    "Ambilight by position": SIDES,
}
POSITION_EFFECT = "Ambilight by position"
# How far around a light's position the picture counts; the screen is 2 x 2
POSITION_SPREAD = 0.45
# Response setting -> time constant of the smoothing in seconds, and the most a
# colour may move per second as a share of the way from black to full. Lights
# get their updates one after the other, so with several colours a jump shows as
# a ripple through the room; "gentle" only moves in steps too small to notice.
RESPONSES = {
    "fast": (0.0, math.inf),
    "balanced": (0.35, math.inf),
    "calm": (1.2, math.inf),
    "gentle": (0.5, 0.3),
}
DEFAULT_RESPONSE = "balanced"
MAX_ELAPSED = 0.27  # a late frame doesn't allow a bigger step than this many seconds
GAMMA = 2.2  # equal steps should look equal, also in the dark

POLL_INTERVAL = 0.25  # seconds between reads while the TV shows a picture
IDLE_INTERVAL = 5.0  # the same while it doesn't
READ_TIMEOUT = 2.0
# Short read errors keep the last colour; after this the lights go back to
# the colour or white they had before
LOST_AFTER = 5.0
# Time on air per update. Longer ones once the colour stands still and now and
# then after, so a light that missed an update catches up
STREAM_DURATION = 0.15
# With several colours at once each gets less, down to MIN_STREAM_DURATION, so
# that a round of all of them takes about STREAM_ROUND
MIN_STREAM_DURATION = 0.06
STREAM_ROUND = 0.25
# The one update that brings lights on together
JOIN_DURATION = 0.3
SETTLE_AFTER = 0.8
SETTLE_DURATION = 0.6
REFRESH_INTERVAL = 15.0

# More than any TV has. What it answers isn't trusted: a huge picture would hold
# up Home Assistant
MAX_LAYERS = 8
MAX_PIXELS = 200  # per side

MIN_LEVEL = 5
# Below this (0-255) the picture counts as black. Some TVs show 11 for black
BLACK = 14
# Smaller changes than these aren't visible and aren't sent
COLOR_STEP = 6
LEVEL_STEP = 0.04  # of the last level

type Color = tuple[float, float, float]
# Left to right and bottom to top, both -1 to 1
type Position = tuple[float, float]
# What a light looks at: its effect, and its position if the effect uses it
type View = tuple[str, Position | None]
type Reader = Callable[[], Awaitable[dict | None]]


class Device(Protocol):
    """The part of FastconDevice used here."""

    did: str
    group: int
    position: Position | None


def _channel(value: object) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError(f"not a colour value: {value!r}")
    return min(255.0, max(0.0, float(value)))


def side_color(frame: dict, sides: Iterable[str]) -> Color | None:
    """Colour of the given sides of an Ambilight frame, None if it has none.

    Frame: layer -> side -> pixel number -> {"r", "g", "b"}. Vivid pixels count
    more for the hue, as a plain mean of different colours turns grey; the
    brightness is the mean over all pixels. A TV without lights on the wanted
    sides (many have none at the bottom) gives the colour of all it has.
    """
    pixels = _pixels(frame)
    chosen = [color for side, _, color in pixels if side in sides] or [
        color for _, _, color in pixels
    ]
    return _mix([(1.0, color) for color in chosen])


def position_color(frame: dict, position: Position) -> Color | None:
    """Colour of the picture's edge around a position, None if the frame has none.

    Near pixels count most and it fades out with the distance, so lights next to
    each other differ a little and nothing jumps. A light in the middle of the
    ceiling gets the middle of the top edge, or of both sides on a TV that has
    no lights at the top.
    """
    pixels = _pixels(frame)
    if not pixels:
        return None
    distances = [
        (x - position[0]) ** 2 + (y - position[1]) ** 2 for _, (x, y), _ in pixels
    ]
    nearest = min(distances)
    return _mix(
        [
            (math.exp((nearest - distance) / (2 * POSITION_SPREAD**2)), color)
            for distance, (_, _, color) in zip(distances, pixels)
        ]
    )


def _pixels(frame: dict) -> list[tuple[str, Position, Color]]:
    """Side, place on the edge of the screen and colour of every pixel."""
    result = []
    for layer in islice(frame.values(), MAX_LAYERS) if isinstance(frame, dict) else ():
        if not isinstance(layer, dict):
            continue
        for side in SIDES:
            if not isinstance(leds := layer.get(side), dict):
                continue
            for number, led in islice(leds.items(), MAX_PIXELS):
                try:
                    color = tuple(_channel(led[c]) for c in "rgb")
                    along = (int(number) + 0.5) / len(leds) * 2 - 1
                except (KeyError, OverflowError, TypeError, ValueError):
                    continue
                if not -1 <= along <= 1:
                    continue
                # Numbered clockwise as seen by the viewer
                place = {
                    "left": (-1.0, along),
                    "top": (along, 1.0),
                    "right": (1.0, -along),
                    "bottom": (-along, -1.0),
                }[side]
                result.append((side, place, color))
    return result


def _mix(weighted: list[tuple[float, Color]]) -> Color | None:
    if not weighted:
        return None
    brightness = sum(w * max(c) for w, c in weighted) / sum(w for w, _ in weighted)
    vivid = [(w * (max(c) - min(c) + 0.05 * max(c)), c) for w, c in weighted]
    if not (total := sum(w for w, _ in vivid)):
        return 0.0, 0.0, 0.0
    mean = [sum(w * c[i] for w, c in vivid) / total for i in range(3)]
    scale = brightness / max(mean)
    return mean[0] * scale, mean[1] * scale, mean[2] * scale


def smooth(
    old: Color | None, new: Color, elapsed: float, constant: float, speed: float = math.inf
) -> Color:
    """Exponential smoothing, independent of how often frames arrive.

    With a `speed` no channel moves faster than that. The limit works on the
    light that comes out, as it is perceived, and slows all channels alike, so
    the hue goes straight from one to the other.
    """
    if old is None:
        return new
    if math.isinf(speed):
        share = 1 - math.exp(-elapsed / constant) if constant > 0 else 1.0
        return tuple(o + (n - o) * share for o, n in zip(old, new))
    elapsed = min(elapsed, MAX_ELAPSED)
    share = 1 - math.exp(-elapsed / constant) if constant > 0 else 1.0
    start = _perceived(old)
    way = [n - s for n, s in zip(_perceived(new), start)]
    if (longest := max(abs(w) for w in way)) > 0:
        share = min(share, speed * elapsed / longest)
    if share >= 1:
        return new
    light = [max(0.0, s + w * share) ** GAMMA for s, w in zip(start, way)]
    if not (brightest := max(light)):
        return 0.0, 0.0, 0.0
    return tuple(255 * sum(light) * c / brightest for c in light)


def _perceived(color: Color) -> list[float]:
    """How bright each channel looks, 0-1.

    The lights share their output between the channels: `light_rgb` scales them
    to a fixed sum, and the level (the brightest channel) sets the total.
    """
    total = sum(color)
    return [(max(color) * c / total / 255) ** (1 / GAMMA) if total else 0.0 for c in color]


def _light_command(color: Color, hue: Color | None, level: int) -> bytes:
    """A light's command: as bright as `color`, with the hue of `hue` (None: white)."""
    if not hue or not (value := max(hue)):
        hue, value = (255.0, 255.0, 255.0), 255.0
    return light_rgb(
        *(round(c * 255 / value) for c in hue),
        max(MIN_LEVEL, min(level, round(level * max(color) / 255))),
    )


def differs(command: bytes, last: bytes) -> bool:
    """Whether a colour command is visibly different from the last one."""
    if len(command) != len(last):
        return True
    level, last_level = command[0] & 0x7F, last[0] & 0x7F
    return abs(level - last_level) >= max(1, LEVEL_STEP * last_level) or any(
        abs(a - b) >= COLOR_STEP for a, b in zip(command[1:4], last[1:4])
    )


@dataclass
class _Followed:
    device: Device
    effect: str
    level: int  # brightest it may get, 5-127
    fallback: bytes  # command for its own colour, while the TV shows nothing
    fallback_sent: bool = False
    joining: bool = False  # hasn't had an update yet

    @property
    def view(self) -> View:
        """The part of the picture it shows; without a position, the whole."""
        position = self.device.position if self.effect == POSITION_EFFECT else None
        return self.effect, tuple(position) if position else None


@dataclass
class _Sent:
    command: bytes
    changed: float
    aired: float
    settled: bool = False


@dataclass(frozen=True)
class Target:
    """Who one update goes to: a light, a whole group, or all lights."""

    dids: frozenset[str]
    group: int | None = None  # group id; 0 = every light of the mesh


class AmbilightFollower:
    """Turns the TV's colours into light commands."""

    def __init__(
        self,
        read: Reader,
        send: Callable[[Target, bytes, float], None],
        send_once: Callable[[Target, bytes], None],
        lights: Callable[[], Iterable[Device]],
        response: str = DEFAULT_RESPONSE,
        sent: Callable[[], Awaitable[None]] | None = None,
    ) -> None:
        # Waits until all updates were on air
        self._wait_sent = sent
        self._read = read
        self._send = send
        self._send_once = send_once
        self._lights = lights
        self._constant, self._speed = RESPONSES.get(response, RESPONSES[DEFAULT_RESPONSE])
        self._followed: dict[str, _Followed] = {}
        self._changed = asyncio.Event()
        self._smoothed: dict[View, Color] = {}
        self._hue: dict[View, Color] = {}
        self._sent: dict[Target, _Sent] = {}
        self._last_frame: float | None = None
        self._failing = False
        self._broken = False
        self.frames = 0
        self.updates = 0

    def follow(
        self,
        devices: Iterable[Device],
        effect: str,
        level: int,
        fallback: bytes,
        restored: bool = False,
    ) -> None:
        """Let lights follow; `restored` ones keep what they show until the TV is on."""
        for device in devices:
            joining = not restored and device.did not in self._followed
            self._followed[device.did] = _Followed(
                device, effect, level, fallback, restored, joining
            )
        self._sent.clear()
        self._changed.set()

    def release(self, dids: Iterable[str]) -> None:
        """Stop following, e.g. because the light got another command."""
        for did in dids:
            if self._followed.pop(did, None) is not None:
                self._sent.clear()

    def following(self, did: str) -> bool:
        """Whether a light follows the TV."""
        return did in self._followed

    def status(self) -> dict:
        """For the diagnostics download."""
        return {
            "following": len(self._followed),
            "frames": self.frames,
            "updates": self.updates,
            "last_frame_age": (
                None if self._last_frame is None else round(time.monotonic() - self._last_frame, 1)
            ),
        }

    async def run(self) -> None:
        """Read and send until cancelled; does nothing while no light follows."""
        while True:
            self._changed.clear()
            if not self._followed:
                self._smoothed.clear()
                self._last_frame = None
                await self._changed.wait()
                continue
            started = time.monotonic()
            shown = False
            try:
                shown = self.process(await self._async_frame(), time.monotonic())
            except Exception:  # noqa: BLE001 - one bad frame must not end following
                # Once, as it may happen with every frame
                if not self._broken:
                    _LOGGER.exception("Could not follow the Ambilight")
                self._broken = True
            if shown and self._wait_sent is not None:
                # The next step starts from what the lights really got, and they
                # all get every step
                await self._wait_sent()
            wait = POLL_INTERVAL - (time.monotonic() - started) if shown else IDLE_INTERVAL
            if self._last_frame is not None and not shown:
                wait = 1.0  # a short dropout
            try:
                await asyncio.wait_for(self._changed.wait(), max(wait, 0.02))
            except TimeoutError:
                pass

    async def _async_frame(self) -> dict | None:
        try:
            async with asyncio.timeout(READ_TIMEOUT):
                frame = await self._read()
        except Exception as err:  # noqa: BLE001 - whatever the TV's library raises
            if not self._failing:
                # Not the message: it can hold the TV's address or its whole answer
                _LOGGER.warning(
                    "Could not read the TV's Ambilight colours (%s)", type(err).__name__
                )
            self._failing = True
            return None
        self._failing = False
        return frame

    def process(self, frame: dict | None, now: float) -> bool:
        """Send what a frame changes; returns whether it held a picture."""
        colors = {
            view: (
                position_color(frame, view[1])
                if view[1]
                else side_color(frame, AMBILIGHT_EFFECTS[view[0]])
            )
            for view in ({f.view for f in self._followed.values()} if frame else ())
        }
        if not colors or None in colors.values():
            if self._last_frame is None or now - self._last_frame > LOST_AFTER:
                self._last_frame = None
                self._fall_back()
            return False
        elapsed = 0.0 if self._last_frame is None else now - self._last_frame
        self._last_frame = now
        self.frames += 1
        self._smoothed = {
            view: smooth(self._smoothed.get(view), color, elapsed, self._constant, self._speed)
            for view, color in colors.items()
        }
        self._hue = {view: hue for view, hue in self._hue.items() if view in colors}
        for followed in self._followed.values():
            followed.fallback_sent = False
        targets = self._targets(lambda f: (f.view, f.level))
        self._sent = {t: s for t, s in self._sent.items() if t in targets}
        self._join(frame, len(targets))
        duration = max(MIN_STREAM_DURATION, min(STREAM_DURATION, STREAM_ROUND / len(targets)))
        for target, (view, level) in targets.items():
            self._update(target, self._command(view, level), now, duration)
        return True

    def _join(self, frame: dict, commands: int) -> None:
        """Bring lights that start following on together.

        If they need several commands they would come on one after the other, so
        the whole picture's colour goes to all of them first.
        """
        joining = {did for did, f in self._followed.items() if f.joining}
        for did in joining:
            self._followed[did].joining = False
        if len(joining) < 2 or commands < 2 or (color := side_color(frame, SIDES)) is None:
            return
        for target, level in self._targets(lambda f: f.level, joining).items():
            self._send(target, _light_command(color, color, level), JOIN_DURATION)

    def _fall_back(self) -> None:
        """Give lights their own colour while the TV shows nothing."""
        self._smoothed.clear()
        self._sent.clear()
        waiting = {did for did, f in self._followed.items() if not f.fallback_sent}
        if not waiting:
            return
        for target, command in self._targets(lambda f: f.fallback, waiting).items():
            self._send_once(target, command)
        for did in waiting:
            self._followed[did].fallback_sent = True

    def _command(self, view: View, level: int) -> bytes:
        color = self._smoothed[view]
        # In black scenes the light dims but keeps its hue instead of going off
        if max(color) >= BLACK:
            self._hue[view] = color
        return _light_command(color, self._hue.get(view), level)

    def _update(self, target: Target, command: bytes, now: float, duration: float) -> None:
        last = self._sent.get(target)
        if last is None or differs(command, last.command):
            self._sent[target] = _Sent(command, now, now)
        elif not last.settled and now - last.changed >= SETTLE_AFTER:
            last.settled = True
            last.command, last.aired = command, now
            duration = SETTLE_DURATION
        elif last.settled and now - last.aired >= REFRESH_INTERVAL:
            last.aired = now
            command, duration = last.command, SETTLE_DURATION
        else:
            return
        self.updates += 1
        self._send(target, command, duration)

    def _targets[T](
        self, wanted: Callable[[_Followed], T], only: set[str] | None = None
    ) -> dict[Target, T]:
        """As few targets as possible: all lights, else whole groups, else single lights.

        A group command reaches every light in the group, so it is only used if
        they all follow the same way.
        """
        want = {
            did: wanted(f) for did, f in self._followed.items() if only is None or did in only
        }
        lights = list(self._lights())
        everyone = {light.did for light in lights}
        if len(everyone) > 1 and everyone == want.keys() and len(set(want.values())) == 1:
            return {Target(frozenset(everyone), 0): next(iter(want.values()))}
        targets: dict[Target, T] = {}
        for group in sorted({light.group for light in lights if light.group}):
            members = {light.did for light in lights if light.group == group}
            if (
                len(members) > 1
                and members <= want.keys()
                and len({want[did] for did in members}) == 1
            ):
                targets[Target(frozenset(members), group)] = want[next(iter(members))]
                want = {did: value for did, value in want.items() if did not in members}
        targets.update({Target(frozenset((did,))): value for did, value in want.items()})
        return targets
