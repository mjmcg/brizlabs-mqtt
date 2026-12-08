"""Light entity tests against a mocked MQTT broker."""

import json

import pytest
from homeassistant.components.light import (
    ATTR_BRIGHTNESS,
    ATTR_EFFECT,
    ATTR_EFFECT_LIST,
    ATTR_HS_COLOR,
    EFFECT_OFF,
)
from homeassistant.components.light import (
    DOMAIN as LIGHT_DOMAIN,
)
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import ATTR_ENTITY_ID, STATE_OFF, STATE_ON, STATE_UNKNOWN
from homeassistant.core import HomeAssistant, State
from homeassistant.helpers import device_registry as dr
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_mqtt_message,
    mock_restore_cache_with_extra_data,
)
from pytest_homeassistant_custom_component.typing import MqttMockHAClient

from custom_components.brizlabs_mqtt.const import DOMAIN

from .conftest import DEVICE, ISSUE, REPORT

ENTITY = "light.front_string_1"

# The mocked MQTT client leaves its housekeeping timer running after each test.
pytestmark = pytest.mark.parametrize("expected_lingering_timers", [True])


def _report(**props) -> str:
    return json.dumps(
        {
            "id": "r",
            "ts": 1,
            "code": "property_report",
            "ack": 0,
            "data": {"properties": props},
        }
    )


def _sent(mqtt_mock: MqttMockHAClient) -> dict:
    """Properties of the last command published to the set."""
    topic, payload, qos, _retain = mqtt_mock.async_publish.call_args.args
    assert topic == ISSUE
    assert qos == 1
    msg = json.loads(payload)
    assert msg["code"] == "property_set"
    return msg["data"]["properties"]


@pytest.fixture
async def setup(
    hass: HomeAssistant, mqtt_mock: MqttMockHAClient, config_entry: MockConfigEntry
) -> MqttMockHAClient:
    config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    return mqtt_mock


async def test_unknown_until_report(hass: HomeAssistant, setup) -> None:
    state = hass.states.get(ENTITY)
    assert state.state == STATE_UNKNOWN
    assert EFFECT_OFF in state.attributes[ATTR_EFFECT_LIST]
    assert "Rainbow" in state.attributes[ATTR_EFFECT_LIST]


async def test_reports_update_state(hass: HomeAssistant, setup) -> None:
    async_fire_mqtt_message(
        hass,
        REPORT,
        _report(
            switch_led=True,
            bright_value=20,
            work_mode="colour",
            colour_data="00f003e803e8",
        ),
    )
    await hass.async_block_till_done()
    state = hass.states.get(ENTITY)
    assert state.state == STATE_ON
    assert state.attributes[ATTR_BRIGHTNESS] == 51
    assert state.attributes[ATTR_HS_COLOR] == (240.0, 100.0)
    assert state.attributes[ATTR_EFFECT] == EFFECT_OFF

    async_fire_mqtt_message(hass, REPORT, _report(work_mode="scene", fixed_scene_1=9))
    await hass.async_block_till_done()
    assert hass.states.get(ENTITY).attributes[ATTR_EFFECT] == "Rainbow"

    async_fire_mqtt_message(hass, REPORT, _report(switch_led=False))
    await hass.async_block_till_done()
    assert hass.states.get(ENTITY).state == STATE_OFF


async def test_string_values_in_reports(hass: HomeAssistant, setup) -> None:
    # Music mode reports bright_value as a string.
    async_fire_mqtt_message(
        hass,
        REPORT,
        '{"id":"x","ts":1,"code":"property_report","ack":0,'
        '"data":{"properties":{"switch_led":true,"bright_value":"100"}}}',
    )
    await hass.async_block_till_done()
    assert hass.states.get(ENTITY).attributes[ATTR_BRIGHTNESS] == 255


async def test_bad_payload_ignored(hass: HomeAssistant, setup) -> None:
    async_fire_mqtt_message(hass, REPORT, "garbage")
    async_fire_mqtt_message(hass, REPORT, _report(switch_led=True))
    await hass.async_block_till_done()
    assert hass.states.get(ENTITY).state == STATE_ON


async def test_info_sets_firmware(
    hass: HomeAssistant, setup, config_entry: MockConfigEntry
) -> None:
    async_fire_mqtt_message(
        hass,
        REPORT,
        '{"id":"i","ts":3,"code":"info","ack":0,"data":{"checkPwd":0,'
        '"bindStatus":1,"version":"0.3.4","mcuVersion":"0.3.4"}}',
    )
    await hass.async_block_till_done()
    device = dr.async_get(hass).async_get_device_by_identifier(
        (DOMAIN, DEVICE), config_entry.entry_id
    )
    assert device.sw_version == "0.3.4"
    assert device.manufacturer == "BrizLabs"


async def _call(hass: HomeAssistant, service: str, **data) -> None:
    await hass.services.async_call(
        LIGHT_DOMAIN, service, {ATTR_ENTITY_ID: ENTITY, **data}, blocking=True
    )


async def test_turn_on_off(hass: HomeAssistant, setup) -> None:
    await _call(hass, "turn_on")
    assert _sent(setup) == {"switch_led": True}
    assert hass.states.get(ENTITY).state == STATE_ON  # optimistic

    await _call(hass, "turn_off")
    assert _sent(setup) == {"switch_led": False}
    assert hass.states.get(ENTITY).state == STATE_OFF


async def test_brightness_and_colour(hass: HomeAssistant, setup) -> None:
    await _call(hass, "turn_on", brightness=51, hs_color=(240, 100))
    assert _sent(setup) == {
        "switch_led": True,
        "bright_value": 20,
        "work_mode": "colour",
        "colour_data": "00f003e803e8",
    }


async def test_effects(hass: HomeAssistant, setup) -> None:
    await _call(hass, "turn_on", effect="Chasing")
    assert _sent(setup) == {
        "switch_led": True,
        "work_mode": "scene",
        "fixed_scene_1": 4,
    }
    assert hass.states.get(ENTITY).attributes[ATTR_EFFECT] == "Chasing"

    await _call(hass, "turn_on", effect="Music: Energy")
    assert _sent(setup) == {"switch_led": True, "work_mode": "music", "device_music": 3}

    await _call(hass, "turn_on", effect=EFFECT_OFF)
    assert _sent(setup) == {"switch_led": True, "work_mode": "colour"}
    assert hass.states.get(ENTITY).attributes[ATTR_EFFECT] == EFFECT_OFF


async def test_restore(
    hass: HomeAssistant, mqtt_mock: MqttMockHAClient, config_entry: MockConfigEntry
) -> None:
    mock_restore_cache_with_extra_data(
        hass,
        [
            (
                State(ENTITY, STATE_ON),
                {
                    "switch_led": True,
                    "bright_value": "100",  # as music mode reports it
                    "work_mode": "scene",
                    "fixed_scene_1": 9,
                },
            )
        ],
    )
    config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    state = hass.states.get(ENTITY)
    assert state.state == STATE_ON
    assert state.attributes[ATTR_EFFECT] == "Rainbow"
    assert state.attributes[ATTR_BRIGHTNESS] == 255

    # A boot report wins over restored state.
    async_fire_mqtt_message(hass, REPORT, _report(switch_led=False))
    await hass.async_block_till_done()
    assert hass.states.get(ENTITY).state == STATE_OFF


async def test_on_carries_the_look(hass: HomeAssistant, setup) -> None:
    """switch_led without a look restarts a set's stock pattern."""
    look = {"work_mode": "scene", "fixed_scene_1": 9}
    async_fire_mqtt_message(hass, REPORT, _report(bright_value=40, **look))
    await hass.async_block_till_done()

    await _call(hass, "turn_on")
    assert _sent(setup) == {"switch_led": True, "bright_value": 40, **look}

    await _call(hass, "turn_on", brightness=51)
    assert _sent(setup) == {"switch_led": True, "bright_value": 20, **look}


async def test_reboot(hass: HomeAssistant, setup) -> None:
    """A set sends its info message several times, then switch_led."""
    info = '{"id":"i","ts":2,"code":"info","ack":0,"data":{"version":"0.3.4"}}'

    async def reboot() -> list[dict]:
        setup.async_publish.reset_mock()
        for _ in range(9):
            async_fire_mqtt_message(hass, REPORT, info)
        async_fire_mqtt_message(hass, REPORT, _report(switch_led=True))
        await hass.async_block_till_done()
        return [
            json.loads(call.args[1])["data"]["properties"]
            for call in setup.async_publish.call_args_list
        ]

    # A scene alone is not sent again, and what was known of it is forgotten.
    async_fire_mqtt_message(
        hass, REPORT, _report(work_mode="scene", fixed_scene_1=9, bright_value=40)
    )
    assert await reboot() == []
    state = hass.states.get(ENTITY)
    assert state.state == STATE_ON
    assert state.attributes.get(ATTR_EFFECT) is None
    assert state.attributes.get(ATTR_BRIGHTNESS) is None

    # A color is.
    color = {"work_mode": "colour", "colour_data": "00f003e803e8", "bright_value": 40}
    async_fire_mqtt_message(hass, REPORT, _report(speed=80, **color))
    assert await reboot() == [{"switch_led": True, **color}]

    # So is a scene that has its colors, after the color it replaced.
    scene = {"work_mode": "scene", "fixed_scene_1": 9, "fixed_scene_3": "ff0000"}
    async_fire_mqtt_message(hass, REPORT, _report(**scene))
    assert await reboot() == [
        {"switch_led": True, **color},
        {"switch_led": True, "bright_value": 40, **scene},
    ]


async def test_unload(
    hass: HomeAssistant, setup, config_entry: MockConfigEntry
) -> None:
    assert await hass.config_entries.async_unload(config_entry.entry_id)
    await hass.async_block_till_done()
    assert config_entry.state is ConfigEntryState.NOT_LOADED
