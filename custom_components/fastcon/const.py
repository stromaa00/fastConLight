"""Constants for the BRMesh / Fastcon integration."""

DOMAIN = "fastcon"

CONF_ADAPTER = "adapter"
CONF_PHONE_KEY = "phone_key"
CONF_ADVERTISE_DURATION = "advertise_duration"
CONF_ADVERTISE_INTERVAL = "advertise_interval"
CONF_RELAY_SCAN = "relay_scan"
CONF_TRANSMITTERS = "transmitters"
CONF_USE_LOCAL_ADAPTER = "use_local_adapter"
CONF_DEVICE_ID = "device_id"
CONF_DEVICE_TYPE = "device_type"
CONF_DEVICE_KEY = "device_key"
CONF_MESH_ADDRESS = "mesh_address"

CONF_AMBILIGHT_TV = "ambilight_tv"  # config entry id of a Philips TV
CONF_AMBILIGHT_RESPONSE = "ambilight_response"

PHILIPS_TV_DOMAIN = "philips_js"

# The key the firmware and the app start with. It is public, so a new mesh gets
# a random one offered instead.
DEFAULT_PHONE_KEY = "A1A2A3A4"
# The firmware advertises each command for 3 s; lights usually react much sooner.
DEFAULT_ADVERTISE_DURATION = 3.0
# With several commands waiting, each gets this long on air in turn until it had
# its full duration, so a new command starts at the latest after this time.
ADVERTISE_SLOT = 0.3  # seconds
# Time between advertising packets. Connectable advertising (used first)
# allows down to 20 ms; more packets give weak lights more chances.
DEFAULT_ADVERTISE_INTERVAL = 100  # ms
# Ambilight updates are on air for a moment only, so they are sent faster
STREAM_INTERVAL = 20  # ms
STREAM_SLOT = 0.1  # seconds; their ADVERTISE_SLOT
# Send scan requests with the forward bit so lights relay them to lights
# out of the adapter's range. Untested, off by default.
DEFAULT_RELAY_SCAN = False
# ESPHome devices running the brmesh_tx component expose this action;
# Home Assistant names it esphome.<device>_send_brmesh.
TRANSMITTER_ACTION_SUFFIX = "send_brmesh"

# Most BRMesh lights broadcast from addresses starting with 11:22; for the
# others see protocol.sent_by_light
DEVICE_ADDRESS_PREFIX = "11:22:"


# A light is marked unavailable after missing several heartbeats. The interval
# is learned per light; until enough heartbeats were seen, it stays available.
UNAVAILABLE_AFTER = 300  # seconds, minimum
MISSED_HEARTBEATS = 4
MIN_HEARTBEAT_SAMPLES = 3
# Lights send heartbeats in bursts (several within a second, after activity).
# Gaps shorter than this belong to one burst and don't count as an interval.
HEARTBEAT_BURST_GAP = 60  # seconds
# A learned heartbeat interval is stored again once it changed by this share,
# so regular heartbeats don't keep writing to disk.
INTERVAL_SAVE_CHANGE = 0.2

# A light repeats its discovery broadcast many times a second after a scan;
# bind it at most once per this many seconds.
AUTO_BIND_COOLDOWN = 60  # seconds
# With several meshes, lights discovered this long after a mesh's scan go to
# that mesh.
SCAN_ADOPT_WINDOW = 120
# New lights are only added this long after a scan. Announcements aren't
# authenticated: anyone in range could otherwise add devices at any time and,
# with auto-bind on, be sent the phone key. Auto-bind keeps to it as well.
PAIRING_WINDOW = 600  # seconds
# A mesh address a light reports when it announces itself counts as its real
# one if a heartbeat decoded with the mesh's phone key comes from it within
# this time (before or after the announcement)
REPORTED_ADDRESS_WINDOW = 900  # seconds
AVAILABILITY_CHECK_INTERVAL = 30  # seconds


def signal_availability(entry_id: str) -> str:
    """Dispatcher signal sent when a device's availability changes."""
    return f"{DOMAIN}_availability_{entry_id}"


# Effects every mesh starts with (Configure -> Effects): the BRMesh app's 21
# predefined effects (Mod1-Mod21) with their colours. Colours are names from
# protocol.EFFECT_COLORS; mode "fade" or "jump" (the app's mode 0 / 1, "flash");
# speed 1-100.
DEFAULT_EFFECTS = [
    {"name": "Full color fade", "mode": "fade", "speed": 50, "colors": ["red", "magenta", "blue", "cyan", "green", "yellow"]},
    {"name": "Romantic", "mode": "fade", "speed": 50, "colors": ["magenta", "red"]},
    {"name": "Fresh", "mode": "fade", "speed": 50, "colors": ["cyan", "blue", "green"]},
    {"name": "Cozy", "mode": "fade", "speed": 50, "colors": ["yellow", "red"]},
    {"name": "Full color flash", "mode": "jump", "speed": 50, "colors": ["red", "magenta", "blue", "cyan", "green", "yellow"]},
    {"name": "Three color flash", "mode": "jump", "speed": 50, "colors": ["red", "green", "blue"]},
    {"name": "Yellow and green flash", "mode": "jump", "speed": 50, "colors": ["yellow", "green"]},
    {"name": "Purple and green flash", "mode": "jump", "speed": 50, "colors": ["magenta", "green"]},
    {"name": "Purple and blue flash", "mode": "jump", "speed": 50, "colors": ["magenta", "blue"]},
    {"name": "Yellow and purple flash", "mode": "jump", "speed": 50, "colors": ["yellow", "magenta"]},
    {"name": "Red and green flash", "mode": "jump", "speed": 50, "colors": ["red", "green"]},
    {"name": "Red and blue flash", "mode": "jump", "speed": 50, "colors": ["red", "blue"]},
    {"name": "Green and blue flash", "mode": "jump", "speed": 50, "colors": ["green", "blue"]},
    {"name": "Red flash", "mode": "jump", "speed": 50, "colors": ["red", "off"]},
    {"name": "Green flash", "mode": "jump", "speed": 50, "colors": ["green", "off"]},
    {"name": "Blue flash", "mode": "jump", "speed": 50, "colors": ["blue", "off"]},
    {"name": "White flash", "mode": "jump", "speed": 50, "colors": ["white", "off"]},
    {"name": "Christmas", "mode": "fade", "speed": 50, "colors": ["red", "green"]},
    {"name": "Winter", "mode": "fade", "speed": 50, "colors": ["blue", "white"]},
    {"name": "Halloween", "mode": "fade", "speed": 50, "colors": ["green", "white"]},
    {"name": "Valentines day", "mode": "fade", "speed": 50, "colors": ["red", "white"]},
]


def signal_effects_changed(entry_id: str) -> str:
    """Dispatcher signal sent when effects are added, changed or deleted."""
    return f"{DOMAIN}_effects_changed_{entry_id}"


def group_device_name(name: str) -> str:
    """Name of a group's device: the prefix sorts groups first in the hub's
    connected devices (Home Assistant sorts them by name)."""
    return f"[Group] {name}"


def group_device_id(entry_id: str, group_id: int) -> str:
    """Device registry identifier of a group (its own device under the hub)."""
    return f"{entry_id}_group_{group_id}"


def signal_groups_changed(entry_id: str) -> str:
    """Dispatcher signal sent when groups are added, renamed or deleted."""
    return f"{DOMAIN}_groups_changed_{entry_id}"


def signal_all_lights(entry_id: str) -> str:
    """Dispatcher signal sent when a command goes to all lights or a group of a hub."""
    return f"{DOMAIN}_all_lights_{entry_id}"


def signal_device_updated(entry_id: str) -> str:
    """Dispatcher signal sent when a device's settings (e.g. mesh address) change."""
    return f"{DOMAIN}_device_updated_{entry_id}"


def signal_new_device(entry_id: str) -> str:
    """Dispatcher signal sent when a device is added to a hub."""
    return f"{DOMAIN}_new_device_{entry_id}"
