"""Tests for the pure protocol module."""

import json

import pytest

from custom_components.brizlabs_mqtt import protocol as p

PRODUCT = "CI9BbKosSSJaab"
DEVICE = "rn01A120ffe630B7"


def test_topics() -> None:
    assert p.report_topic(PRODUCT, DEVICE) == f"rlink/v2/{PRODUCT}/{DEVICE}/report"
    assert p.issue_topic(PRODUCT, DEVICE) == f"rlink/v2/{PRODUCT}/{DEVICE}/issue"
    assert p.parse_report_topic(f"rlink/v2/{PRODUCT}/{DEVICE}/report") == (
        PRODUCT,
        DEVICE,
    )


@pytest.mark.parametrize(
    "topic",
    [
        f"rlink/v2/{PRODUCT}/{DEVICE}/issue",
        f"rlink/v1/{PRODUCT}/{DEVICE}/report",
        f"rlink/v2/{PRODUCT}/report",
        "rlink/v2/bad id!/x/report",
    ],
)
def test_parse_report_topic_rejects(topic: str) -> None:
    assert p.parse_report_topic(topic) is None


def test_parse_property_report() -> None:
    # Captured from Front String 1.
    msg = p.parse_message(
        '{"id":"0ySiepnMua","ts":84,"code":"property_report","ack":0,'
        '"data":{"properties":{"switch_led":true}}}'
    )
    assert msg is not None
    assert msg.code == p.CODE_PROPERTY_REPORT
    assert msg.properties == {"switch_led": True}


def test_parse_info() -> None:
    msg = p.parse_message(
        '{"id":"HMQFBuRrKK","ts":29,"code":"info","ack":0,"data":{"checkPwd":0,'
        '"bindStatus":1,"version":"0.3.4","mcuVersion":"0.3.4"}}'
    )
    assert msg is not None
    assert msg.code == p.CODE_INFO
    assert msg.data["version"] == "0.3.4"
    assert msg.properties == {}


@pytest.mark.parametrize("payload", ["", "not json", "[]", '{"id":"x"}', b"\xff"])
def test_parse_bad_payload(payload: str | bytes) -> None:
    assert p.parse_message(payload) is None


def test_build_property_set() -> None:
    out = json.loads(p.build_property_set({"switch_led": False}, msg_id="abc", ts=5))
    assert out == {
        "id": "abc",
        "ts": 5,
        "code": "property_set",
        "ack": 0,
        "data": {"properties": {"switch_led": False}},
    }


def test_build_property_set_defaults() -> None:
    out = json.loads(p.build_property_set({}))
    assert len(out["id"]) == 10
    assert out["ts"] > 1_700_000_000


@pytest.mark.parametrize(("ha", "device"), [(1, 1), (3, 1), (128, 50), (255, 100)])
def test_brightness_to_device(ha: int, device: int) -> None:
    assert p.brightness_to_device(ha) == device


@pytest.mark.parametrize(("device", "ha"), [(0, 0), (20, 51), (100, 255)])
def test_brightness_from_device(device: int, ha: int) -> None:
    assert p.brightness_from_device(device) == ha


def test_colour_round_trip() -> None:
    # Values confirmed on the lights: red, and blue in paint data.
    assert p.encode_colour(0, 100) == "000003e803e8"
    assert p.encode_colour(240, 100) == "00f003e803e8"
    assert p.decode_colour("00f003e803e8") == (240.0, 100.0)
    assert p.decode_colour(p.encode_colour(123, 45.6)) == (123.0, 45.6)
    assert p.encode_colour(360, 0) == "0000000003e8"


@pytest.mark.parametrize("bad", ["", "00f003e8", "zzzz03e803e8", None])
def test_decode_colour_bad(bad: str | None) -> None:
    assert p.decode_colour(bad) is None  # type: ignore[arg-type]


def test_effects() -> None:
    assert len(p.EFFECT_LIST) == 28
    assert len(set(p.EFFECT_LIST)) == 28
    assert p.effect_to_properties("Rainbow") == {
        "work_mode": "scene",
        "fixed_scene_1": 9,
    }
    assert p.effect_to_properties("Music: Energy") == {
        "work_mode": "music",
        "device_music": 3,
    }
    assert p.effect_to_properties("Nope") is None
    assert p.effect_from_properties({"work_mode": "scene", "fixed_scene_1": 4}) == (
        "Chasing"
    )
    assert p.effect_from_properties({"work_mode": "music", "device_music": 0}) == (
        "Music: Rock & Roll"
    )
    assert p.effect_from_properties({"work_mode": "colour"}) is None
    assert p.effect_from_properties({"work_mode": "scene", "fixed_scene_1": 99}) is None


def test_music_mode_reports_strings() -> None:
    # Captured from Front String 1 after switching to a music effect.
    for payload, expected in (
        (
            '{"id":"3tqF80t4kz","ts":298,"code":"property_report","ack":0,'
            '"data":{"properties":{"bright_value":"100"}}}',
            {"bright_value": 100},
        ),
        (
            '{"id":"dLF470zrLj","ts":298,"code":"property_report","ack":0,'
            '"data":{"properties":{"sensitivity":"50"}}}',
            {"sensitivity": 50},
        ),
    ):
        msg = p.parse_message(payload)
        assert msg is not None
        assert msg.properties == expected


def test_normalize_properties() -> None:
    assert p.normalize_properties(
        {
            "switch_led": "true",
            "isForward": "False",
            "speed": " 80 ",
            "bright_value": "bad",
            "work_mode": "music",
            "colour_data": "000003e803e8",
        }
    ) == {
        "switch_led": True,
        "isForward": False,
        "speed": 80,
        "bright_value": "bad",
        "work_mode": "music",
        "colour_data": "000003e803e8",
    }


@pytest.mark.parametrize(
    ("value", "rgb"),
    [("ff0000", (255, 0, 0)), ("#00FF80", (0, 255, 128)), ([1, 2, 3], (1, 2, 3))],
)
def test_parse_rgb(value, rgb) -> None:
    assert p.parse_rgb(value) == rgb


@pytest.mark.parametrize(
    "bad", ["red", "ff00", [1, 2], [0, 0, 256], [True, 0, 0], 12, None]
)
def test_parse_rgb_bad(bad) -> None:
    with pytest.raises(ValueError):
        p.parse_rgb(bad)


def test_encode_scene_colors() -> None:
    # Confirmed on the lights: Chasing in red/green.
    assert p.encode_scene_colors([(255, 0, 0), (0, 255, 0)]) == "ff0000,00ff00"
    assert len(p.encode_scene_colors([(1, 2, 3)] * 36)) == 251
    with pytest.raises(ValueError):
        p.encode_scene_colors([(1, 2, 3)] * 37)
    with pytest.raises(ValueError):
        p.encode_scene_colors([])


def test_schemes() -> None:
    assert len(p.SCHEME_LIST) == 26
    assert p.SCHEME_LIST[0] == "Rainbow"
    # Tried on the lights: static white and red.
    assert p.SCHEMES["White/Red"] == "00030000000000000003e8000003e803e8"
    assert p.SCHEMES["White/Pink"].endswith("0144038603e8")


def test_scheme_to_properties() -> None:
    assert p.scheme_to_properties("White/Red") == {
        "work_mode": "colour",
        "paint_colour_data": p.SCHEMES["White/Red"],
    }
    assert p.scheme_to_properties("Plaid") is None


def test_scheme_from_properties() -> None:
    data = p.SCHEMES["Blue/Green"]
    props = {"work_mode": "colour", "paint_colour_data": data.upper()}
    assert p.scheme_from_properties(props) == "Blue/Green"
    assert p.scheme_from_properties({**props, "work_mode": "scene"}) is None
    assert (
        p.scheme_from_properties({**props, "paint_colour_data": "0001000000"}) is None
    )
    assert p.scheme_from_properties({"work_mode": "colour"}) is None


def test_colors() -> None:
    assert len(p.COLOR_LIST) == 9
    assert p.color_to_properties("Blue") == {
        "work_mode": "colour",
        "colour_data": p.encode_colour(240, 100),
    }
    assert p.color_to_properties("Teal") is None
    for name in p.COLOR_LIST:
        assert p.color_from_properties(p.color_to_properties(name)) == name


def test_color_from_properties() -> None:
    props = {"work_mode": "colour", "colour_data": "00F003E801F4"}  # dimmed blue
    assert p.color_from_properties(props) == "Blue"
    assert p.color_from_properties({**props, "work_mode": "scene"}) is None
    assert p.color_from_properties({**props, "colour_data": "00c803e803e8"}) is None
    assert p.color_from_properties({"work_mode": "colour"}) is None


BLUE = {"work_mode": "colour", "colour_data": "00f003e803e8"}


@pytest.mark.parametrize(
    ("props", "look"),
    [
        (
            {"switch_led": False, "speed": 80, "bright_value": 40, **BLUE},
            {**BLUE, "bright_value": 40},
        ),
        (
            {"work_mode": "colour", "paint_colour_data": "0003"},
            {"work_mode": "colour", "paint_colour_data": "0003"},
        ),
        (
            {
                "fixed_scene_1": 4,
                "fixed_scene_3": "ff0000",
                **BLUE,
                "work_mode": "scene",
            },
            {"work_mode": "scene", "fixed_scene_1": 4, "fixed_scene_3": "ff0000"},
        ),
        (
            {"work_mode": "music", "device_music": 3},
            {"work_mode": "music", "device_music": 3},
        ),
        ({"work_mode": "colour", "bright_value": 40}, {}),
        ({"work_mode": ["scene"], "fixed_scene_1": 4}, {}),
        ({"switch_led": True, "bright_value": 40}, {}),
    ],
)
def test_look_from_properties(props: dict, look: dict) -> None:
    assert p.look_from_properties(props) == look


@pytest.mark.parametrize(
    ("properties", "completed"),
    [
        # Switching on without a look carries the known one.
        ({"switch_led": True}, {"switch_led": True, "bright_value": 40, **BLUE}),
        (
            {"switch_led": True, "bright_value": 20},
            {"switch_led": True, "bright_value": 20, **BLUE},
        ),
        # Anything else goes as it is.
        ({"switch_led": True, "work_mode": "scene", "fixed_scene_1": 4}, None),
        ({"switch_led": False}, None),
        ({"speed": 50}, None),
    ],
)
def test_complete_properties(properties: dict, completed: dict | None) -> None:
    known = {"switch_led": False, "speed": 80, "bright_value": 40, **BLUE}
    assert p.complete_properties(properties, known) == (completed or properties)
    assert p.complete_properties(properties, {}) == properties


def test_looks_after_reboot() -> None:
    assert p.looks_after_reboot({"switch_led": True, "speed": 80, **BLUE}) == [BLUE]
    assert p.looks_after_reboot({"work_mode": "music", "device_music": 3}) == []
    assert p.looks_after_reboot({}) == []

    # A scene comes after the color or scheme it replaced.
    scene = {"work_mode": "scene", "fixed_scene_1": 4, "fixed_scene_3": "ff0000"}
    assert p.looks_after_reboot({**BLUE, **scene}) == [BLUE, scene]
    # Without that, or without its own colors, it is left out.
    assert p.looks_after_reboot(scene) == []
    assert (
        p.looks_after_reboot({**BLUE, "work_mode": "scene", "fixed_scene_1": 4}) == []
    )


def test_scene_colors_from_properties() -> None:
    scheme = p.scheme_to_properties("White/Red")
    assert p.scene_colors_from_properties(scheme) == "ffffff,ff0000"
    assert p.scene_colors_from_properties({**scheme, "work_mode": "scene"}) is None
    assert p.scene_colors_from_properties(BLUE) is None
    for name in p.SCHEME_LIST:
        colors = p.scene_colors_from_properties(p.scheme_to_properties(name))
        assert len(colors) <= p.FIXED_SCENE_3_MAX_LEN


def test_complete_properties_scene() -> None:
    """A scene that replaces a scheme takes that scheme's colors."""
    scene = {"switch_led": True, "work_mode": "scene", "fixed_scene_1": 4}
    scheme = p.scheme_to_properties("White/Red")
    assert p.complete_properties(scene, scheme) == {
        **scene,
        "fixed_scene_3": "ffffff,ff0000",
    }
    # Its own colors, or no scheme to take them from, leave it as it is.
    own = {**scene, "fixed_scene_3": "00ff00"}
    assert p.complete_properties(own, scheme) == own
    assert p.complete_properties(scene, BLUE) == scene
