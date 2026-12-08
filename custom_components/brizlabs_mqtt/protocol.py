"""The lights' MQTT protocol: topics, messages and value conversions.

Pure Python with no Home Assistant imports, so it can be tested on its own.

The lights run the Rino "rlink" firmware. Each set publishes JSON reports to
``rlink/v2/<productId>/<deviceId>/report`` and takes commands on ``.../issue``::

    {"id": "<random>", "ts": <int>, "code": "property_set", "ack": 0,
     "data": {"properties": {"switch_led": true}}}

A set answers a ``property_set`` that includes ``switch_led`` with a
``property_report`` of ``switch_led``; other commands may get no answer. There
is no command to read state: after a reboot a set sends an ``info`` message and
``switch_led`` only.

A set keeps no look of its own. Told to switch on, it restarts its stock
pattern unless the same command says what to show; see ``complete_properties``.
"""

from __future__ import annotations

import colorsys
import json
import re
import secrets
import string
import time
from dataclasses import dataclass, field
from typing import Any

TOPIC_PREFIX = "rlink/v2"
REPORT = "report"
ISSUE = "issue"

# The manifest's MQTT discovery filter.
DISCOVERY_TOPIC = f"{TOPIC_PREFIX}/+/+/{REPORT}"

CODE_PROPERTY_SET = "property_set"
CODE_PROPERTY_REPORT = "property_report"
CODE_INFO = "info"

# Data point keys (product CI9BbKosSSJaab).
SWITCH_LED = "switch_led"
WORK_MODE = "work_mode"
BRIGHT_VALUE = "bright_value"
COLOUR_DATA = "colour_data"
PAINT_COLOUR_DATA = "paint_colour_data"
COUNTDOWN = "countdown"
SENSITIVITY = "sensitivity"
DEVICE_MUSIC = "device_music"
FIXED_SCENE_1 = "fixed_scene_1"
FIXED_SCENE_3 = "fixed_scene_3"
SPEED = "speed"
IS_FORWARD = "isForward"

MODE_COLOUR = "colour"
MODE_SCENE = "scene"
MODE_MUSIC = "music"

# fixed_scene_1 values, as named in the BrizLabs app.
SCENES: dict[int, str] = {
    1: "Dual Flowing",
    2: "Filling",
    3: "Flash",
    4: "Chasing",
    5: "UpDown",
    6: "Flowing",
    7: "White Flash",
    8: "Pile Up",
    9: "Rainbow",
    10: "Twinkle",
    11: "Gradient",
    12: "Breath",
    13: "Alternate Flashing",
    14: "Alternate Flowing",
    15: "Random Flash",
    16: "Sparkle",
    17: "Random Flow",
    18: "Stripe Flow",
    19: "Wave",
    20: "Color Chasing",
}

# device_music values. Shown with a "Music: " prefix so they can't clash with
# scene names.
MUSIC: dict[int, str] = {
    0: "Rock & Roll",
    1: "Jazz",
    2: "Classical",
    3: "Energy",
    4: "Roll",
    5: "Pop",
    6: "Rock",
    7: "Kpop",
}
MUSIC_PREFIX = "Music: "

_ID_RE = re.compile(r"^[A-Za-z0-9]{4,64}$")
_COLOUR_RE = re.compile(r"^[0-9a-fA-F]{12}$")
_MSG_ID_CHARS = string.ascii_letters + string.digits


def valid_id(value: str) -> bool:
    """Return True if value looks like a product or device ID."""
    return bool(_ID_RE.match(value))


def base_topic(product_id: str, device_id: str) -> str:
    """Return ``rlink/v2/<productId>/<deviceId>``."""
    return f"{TOPIC_PREFIX}/{product_id}/{device_id}"


def report_topic(product_id: str, device_id: str) -> str:
    """Topic a set publishes its reports to."""
    return f"{base_topic(product_id, device_id)}/{REPORT}"


def issue_topic(product_id: str, device_id: str) -> str:
    """Topic a set takes commands on."""
    return f"{base_topic(product_id, device_id)}/{ISSUE}"


def parse_report_topic(topic: str) -> tuple[str, str] | None:
    """Return (product_id, device_id) from a report topic, or None."""
    parts = topic.split("/")
    if (
        len(parts) == 5
        and "/".join(parts[:2]) == TOPIC_PREFIX
        and parts[4] == REPORT
        and valid_id(parts[2])
        and valid_id(parts[3])
    ):
        return parts[2], parts[3]
    return None


@dataclass(frozen=True)
class Message:
    """A decoded message from a set."""

    code: str
    data: dict[str, Any] = field(default_factory=dict)

    @property
    def properties(self) -> dict[str, Any]:
        """Properties of a property_report (normalized), else an empty dict."""
        props = self.data.get("properties")
        return normalize_properties(props) if isinstance(props, dict) else {}


# Data points the lights sometimes report as strings. In music mode a set sends
# {"bright_value": "100"} and {"sensitivity": "50"}.
_INT_KEYS = frozenset(
    {
        BRIGHT_VALUE,
        COUNTDOWN,
        SENSITIVITY,
        DEVICE_MUSIC,
        FIXED_SCENE_1,
        SPEED,
        "fixed_scene_2",
        "light_pixel",
        "lightpixel_number_set",
    }
)
_BOOL_KEYS = frozenset({SWITCH_LED, IS_FORWARD})


def normalize_properties(props: dict[str, Any]) -> dict[str, Any]:
    """Coerce numeric and boolean strings to the types the schema says."""
    out: dict[str, Any] = {}
    for key, value in props.items():
        if key in _INT_KEYS and isinstance(value, str):
            try:
                value = int(value.strip())
            except ValueError:
                pass
        elif key in _BOOL_KEYS and isinstance(value, str):
            value = {"true": True, "false": False}.get(value.strip().lower(), value)
        out[key] = value
    return out


def parse_message(payload: str | bytes) -> Message | None:
    """Decode a report payload; None if it isn't a valid message."""
    try:
        obj = json.loads(payload)
    except ValueError:
        return None
    if not isinstance(obj, dict) or not isinstance(obj.get("code"), str):
        return None
    data = obj.get("data")
    return Message(code=obj["code"], data=data if isinstance(data, dict) else {})


def new_message_id() -> str:
    """A random 10-character ID, like the ones the lights use."""
    return "".join(secrets.choice(_MSG_ID_CHARS) for _ in range(10))


def build_property_set(
    properties: dict[str, Any],
    *,
    msg_id: str | None = None,
    ts: int | None = None,
) -> str:
    """Encode a property_set command."""
    return json.dumps(
        {
            "id": msg_id or new_message_id(),
            "ts": int(time.time()) if ts is None else ts,
            "code": CODE_PROPERTY_SET,
            "ack": 0,
            "data": {"properties": properties},
        },
        separators=(",", ":"),
    )


# Brightness: Home Assistant uses 1-255, the lights 0-100.


def brightness_to_device(brightness: int) -> int:
    """Home Assistant brightness (1-255) to bright_value (1-100)."""
    return max(1, min(100, round(brightness * 100 / 255)))


def brightness_from_device(value: int) -> int:
    """bright_value (0-100) to Home Assistant brightness (0-255)."""
    return max(0, min(255, round(value * 255 / 100)))


# Colour: colour_data is HHHHSSSSVVVV hex, H 0-360, S and V 0-1000.


def encode_colour(hue: float, saturation: float, value: int = 1000) -> str:
    """Home Assistant hue (0-360) and saturation (0-100) to colour_data.

    Value stays at full: brightness is set separately with bright_value.
    """
    h = round(hue) % 360
    s = max(0, min(1000, round(saturation * 10)))
    v = max(0, min(1000, value))
    return f"{h:04x}{s:04x}{v:04x}"


def decode_colour(colour_data: str) -> tuple[float, float] | None:
    """colour_data to Home Assistant (hue, saturation); None if malformed."""
    if not isinstance(colour_data, str) or not _COLOUR_RE.match(colour_data):
        return None
    h = int(colour_data[0:4], 16)
    s = int(colour_data[4:8], 16)
    return float(min(h, 360) % 360), min(s, 1000) / 10


# Effects: the 20 scenes and the 8 music modes.

EFFECT_LIST: list[str] = [*SCENES.values(), *(MUSIC_PREFIX + n for n in MUSIC.values())]


SCENE_LIST: list[str] = list(SCENES.values())


def scene_to_properties(scene: str) -> dict[str, Any] | None:
    """Properties that start a scene; None if the name is unknown."""
    for number, name in SCENES.items():
        if scene == name:
            return {WORK_MODE: MODE_SCENE, FIXED_SCENE_1: number}
    return None


def scene_from_properties(props: dict[str, Any]) -> str | None:
    """The running scene's name, or None when no scene is running."""
    if props.get(WORK_MODE) != MODE_SCENE:
        return None
    return SCENES.get(props.get(FIXED_SCENE_1))  # type: ignore[arg-type]


def effect_to_properties(effect: str) -> dict[str, Any] | None:
    """Properties that start an effect; None if the name is unknown."""
    for number, name in SCENES.items():
        if effect == name:
            return {WORK_MODE: MODE_SCENE, FIXED_SCENE_1: number}
    for number, name in MUSIC.items():
        if effect == MUSIC_PREFIX + name:
            return {WORK_MODE: MODE_MUSIC, DEVICE_MUSIC: number}
    return None


def effect_from_properties(props: dict[str, Any]) -> str | None:
    """The running effect's name, or None in colour (or unknown) mode."""
    mode = props.get(WORK_MODE)
    if mode == MODE_SCENE:
        return SCENES.get(props.get(FIXED_SCENE_1))  # type: ignore[arg-type]
    if mode == MODE_MUSIC:
        name = MUSIC.get(props.get(DEVICE_MUSIC))  # type: ignore[arg-type]
        return MUSIC_PREFIX + name if name else None
    return None


# Custom scene colours: fixed_scene_3 is comma-separated rrggbb, at most 255
# characters (so up to 36 colours).

FIXED_SCENE_3_MAX_LEN = 255
_HEX_COLOUR_RE = re.compile(r"^#?([0-9a-fA-F]{6})$")


def parse_rgb(value: Any) -> tuple[int, int, int]:
    """An RGB colour from "rrggbb", "#rrggbb" or [r, g, b]; ValueError if not."""
    if isinstance(value, str):
        match = _HEX_COLOUR_RE.match(value.strip())
        if not match:
            raise ValueError(f"not a hex colour: {value!r}")
        hex_ = match.group(1)
        return int(hex_[0:2], 16), int(hex_[2:4], 16), int(hex_[4:6], 16)
    if (
        isinstance(value, (list, tuple))
        and len(value) == 3
        and all(isinstance(c, int) and not isinstance(c, bool) for c in value)
        and all(0 <= c <= 255 for c in value)
    ):
        return value[0], value[1], value[2]
    raise ValueError(f"not an RGB colour: {value!r}")


def encode_scene_colors(colors: list[tuple[int, int, int]]) -> str:
    """RGB colours to fixed_scene_3; ValueError if empty or too long."""
    if not colors:
        raise ValueError("at least one colour is needed")
    out = ",".join(f"{r:02x}{g:02x}{b:02x}" for r, g, b in colors)
    if len(out) > FIXED_SCENE_3_MAX_LEN:
        raise ValueError("too many colours (36 at most)")
    return out


# Colour schemes: the app's 26 static multicolour patterns (Control > Schemes).
# A scheme is work_mode colour plus paint_colour_data:
#   "00" version, "03" adjust mode (scheme), "00" effect, "00" segment count,
#   "00" action, then each colour as HHHHSSSSVVVV hex (H 0-360, S and V 0-1000).
# The app keeps V at 1000; its brightness slider rewrites V for every colour.

_COLOUR_NAMES = {
    "FF0000": "Red",
    "FF8000": "Orange",
    "FFFF00": "Yellow",
    "00FF00": "Green",
    "00FFFF": "Cyan",
    "0000FF": "Blue",
    "CC00FF": "Purple",
    "FFFFFF": "White",
    "FF19A3": "Pink",
}

# In the app's order.
_SCHEME_COLOURS: tuple[tuple[str, ...], ...] = (
    ("FF0000", "FF8000", "FFFF00", "00FF00", "00FFFF", "0000FF", "CC00FF"),
    ("FFFFFF", "FF0000"),
    ("FFFFFF", "00FF00"),
    ("FFFFFF", "0000FF"),
    ("FFFFFF", "CC00FF"),
    ("FFFFFF", "FFFF00"),
    ("FFFFFF", "FF8000"),
    ("FFFFFF", "FF19A3"),
    ("CC00FF", "FF8000"),
    ("CC00FF", "00FF00"),
    ("CC00FF", "0000FF"),
    ("0000FF", "00FF00"),
    ("0000FF", "FF0000"),
    ("0000FF", "FFFF00"),
    ("FF0000", "00FF00"),
    ("FF0000", "FFFF00"),
    ("FFFFFF", "FF0000", "00FF00"),
    ("FF0000", "FFFFFF", "0000FF"),
    ("FF0000", "FFFF00", "FF8000"),
    ("FF0000", "00FF00", "0000FF"),
    ("CC00FF", "00FF00", "FF8000"),
    ("CC00FF", "00FF00", "0000FF"),
    ("FFFF00", "00FF00", "CC00FF"),
    ("FF8000", "FF0000", "00FF00", "FFFF00", "0000FF"),
    ("CC00FF", "FF0000", "00FF00", "FFFF00", "0000FF"),
    ("FF8000", "FF0000", "00FF00", "CC00FF", "0000FF"),
)

_SCHEME_PREFIX = "000300" + "00" + "00"


def _scheme_name(colours: tuple[str, ...]) -> str:
    if len(colours) == 7:
        return "Rainbow"
    return "/".join(_COLOUR_NAMES[c] for c in colours)


def rgb_to_hsv_hex(rgb: tuple[int, int, int], value: int = 1000) -> str:
    """An RGB colour as HHHHSSSSVVVV hex, with V set to value (0-1000)."""
    h, s, _v = colorsys.rgb_to_hsv(*(c / 255 for c in rgb))
    v = max(0, min(1000, value))
    return f"{round(h * 360) % 360:04x}{round(s * 1000):04x}{v:04x}"


def encode_scheme(colors: list[tuple[int, int, int]]) -> str:
    """RGB colours to a static scheme's paint_colour_data."""
    if not colors:
        raise ValueError("at least one colour is needed")
    return _SCHEME_PREFIX + "".join(rgb_to_hsv_hex(c) for c in colors)


SCHEMES: dict[str, str] = {
    _scheme_name(colours): encode_scheme([parse_rgb(c) for c in colours])
    for colours in _SCHEME_COLOURS
}
SCHEME_LIST: list[str] = list(SCHEMES)
# A scene has colors of its own, in fixed_scene_3. These are each scheme's.
_SCENE_COLORS_BY_SCHEME: dict[str, str] = {
    _scheme_name(colours): ",".join(colours).lower() for colours in _SCHEME_COLOURS
}


def scheme_to_properties(scheme: str) -> dict[str, Any] | None:
    """Properties that show a color scheme; None if the name is unknown."""
    if (data := SCHEMES.get(scheme)) is None:
        return None
    return {WORK_MODE: MODE_COLOUR, PAINT_COLOUR_DATA: data}


def scheme_from_properties(props: dict[str, Any]) -> str | None:
    """The showing scheme's name, or None if no known scheme is showing."""
    if props.get(WORK_MODE) != MODE_COLOUR:
        return None
    data = props.get(PAINT_COLOUR_DATA)
    if not isinstance(data, str):
        return None
    data = data.lower()
    for name, encoded in SCHEMES.items():
        if data == encoded:
            return name
    return None


def scene_colors_from_properties(props: dict[str, Any]) -> str | None:
    """The showing scheme's colors as fixed_scene_3; None if none is showing."""
    scheme = scheme_from_properties(props)
    return _SCENE_COLORS_BY_SCHEME[scheme] if scheme else None


# Named single colors: the nine the schemes above are built from.
COLORS: dict[str, str] = {
    name: rgb_to_hsv_hex(parse_rgb(rgb)) for rgb, name in _COLOUR_NAMES.items()
}
COLOR_LIST: list[str] = list(COLORS)
_COLOR_BY_HS = {decode_colour(data): name for name, data in COLORS.items()}


def color_to_properties(color: str) -> dict[str, Any] | None:
    """Properties that show a named color; None if the name is unknown."""
    if (data := COLORS.get(color)) is None:
        return None
    return {WORK_MODE: MODE_COLOUR, COLOUR_DATA: data}


def color_from_properties(props: dict[str, Any]) -> str | None:
    """The showing color's name, or None if no named color is showing."""
    if props.get(WORK_MODE) != MODE_COLOUR:
        return None
    hs = decode_colour(props.get(COLOUR_DATA))
    return _COLOR_BY_HS.get(hs) if hs else None


# The look: what a set shows, as its work mode, that mode's data points and
# its brightness.
_LOOK_KEYS: dict[str, tuple[str, ...]] = {
    MODE_COLOUR: (COLOUR_DATA, PAINT_COLOUR_DATA),
    MODE_SCENE: (FIXED_SCENE_1, FIXED_SCENE_3),
    MODE_MUSIC: (DEVICE_MUSIC,),
}


def _look(props: dict[str, Any], mode: Any) -> dict[str, Any]:
    """The look props holds for a work mode; empty if it holds none."""
    keys = _LOOK_KEYS.get(mode, ()) if isinstance(mode, str) else ()
    look = {key: props[key] for key in keys if key in props}
    if not look:
        return {}
    if BRIGHT_VALUE in props:
        look[BRIGHT_VALUE] = props[BRIGHT_VALUE]
    return {WORK_MODE: mode, **look}


def look_from_properties(props: dict[str, Any]) -> dict[str, Any]:
    """The properties that say what props shows; empty if that isn't known."""
    return _look(props, props.get(WORK_MODE))


def complete_properties(
    properties: dict[str, Any], known: dict[str, Any]
) -> dict[str, Any]:
    """A command's properties as a set needs them, given what is known of it.

    switch_led without a look restarts the stock pattern, so a command that
    switches on and names no look carries the known one.

    A scene has colors of its own, which a scheme does not set, so a scene
    that replaces a scheme takes that scheme's colors.
    """
    if properties.get(SWITCH_LED) is True and WORK_MODE not in properties:
        return {**look_from_properties(known), **properties}
    if properties.get(WORK_MODE) == MODE_SCENE and FIXED_SCENE_3 not in properties:
        if (colors := scene_colors_from_properties(known)) is not None:
            return {**properties, FIXED_SCENE_3: colors}
    return properties


def looks_after_reboot(props: dict[str, Any]) -> list[dict[str, Any]]:
    """The looks to send a rebooted set, in order, to show what props shows.

    A rebooted set shows a scene only once it has shown a color or scheme, so
    a scene follows the one it replaced. Without that, or without its own
    colors, the set would show nothing, so the scene is left out. So are
    music modes.
    """
    look = look_from_properties(props)
    if look.get(WORK_MODE) == MODE_COLOUR:
        return [look]
    replaced = _look(props, MODE_COLOUR)
    if replaced and FIXED_SCENE_3 in look:
        return [replaced, look]
    return []
