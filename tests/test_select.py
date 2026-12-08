"""The Scene and Color scheme selects."""

import json

import pytest
from homeassistant.components.light import ATTR_HS_COLOR
from homeassistant.components.light import DOMAIN as LIGHT_DOMAIN
from homeassistant.components.select import (
    ATTR_OPTION,
    SERVICE_SELECT_OPTION,
)
from homeassistant.components.select import DOMAIN as SELECT_DOMAIN
from homeassistant.const import ATTR_ENTITY_ID, SERVICE_TURN_ON, STATE_UNKNOWN
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_mqtt_message,
)
from pytest_homeassistant_custom_component.typing import MqttMockHAClient

from .conftest import ISSUE, REPORT

pytestmark = pytest.mark.parametrize("expected_lingering_timers", [True])

LIGHT = "light.front_string_1"
SCHEME = "select.front_string_1_color_scheme"
SCENE = "select.front_string_1_scene"
COLOR = "select.front_string_1_color"
WHITE_RED = "00030000000000000003e8000003e803e8"


def _sent(mqtt_mock: MqttMockHAClient) -> dict:
    topic, payload, _qos, _retain = mqtt_mock.async_publish.call_args.args
    assert topic == ISSUE
    return json.loads(payload)["data"]["properties"]


@pytest.fixture
async def setup(
    hass: HomeAssistant, mqtt_mock: MqttMockHAClient, config_entry: MockConfigEntry
) -> MqttMockHAClient:
    config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    return mqtt_mock


async def test_select_scheme(hass: HomeAssistant, setup) -> None:
    state = hass.states.get(SCHEME)
    assert state.state == STATE_UNKNOWN
    assert len(state.attributes["options"]) == 26

    await hass.services.async_call(
        SELECT_DOMAIN,
        SERVICE_SELECT_OPTION,
        {ATTR_ENTITY_ID: SCHEME, ATTR_OPTION: "White/Red"},
        blocking=True,
    )
    assert _sent(setup) == {
        "switch_led": True,
        "work_mode": "colour",
        "paint_colour_data": WHITE_RED,
    }
    assert hass.states.get(SCHEME).state == "White/Red"
    light = hass.states.get(LIGHT)
    assert light.state == "on"
    assert light.attributes["effect"] == "off"


async def test_colour_replaces_scheme(hass: HomeAssistant, setup) -> None:
    await hass.services.async_call(
        SELECT_DOMAIN,
        SERVICE_SELECT_OPTION,
        {ATTR_ENTITY_ID: SCHEME, ATTR_OPTION: "Blue/Green"},
        blocking=True,
    )
    await hass.services.async_call(
        LIGHT_DOMAIN,
        SERVICE_TURN_ON,
        {ATTR_ENTITY_ID: LIGHT, ATTR_HS_COLOR: (240, 100)},
        blocking=True,
    )
    assert hass.states.get(SCHEME).state == STATE_UNKNOWN
    assert hass.states.get(LIGHT).attributes[ATTR_HS_COLOR] == (240, 100)


async def test_effect_hides_scheme(hass: HomeAssistant, setup) -> None:
    await hass.services.async_call(
        SELECT_DOMAIN,
        SERVICE_SELECT_OPTION,
        {ATTR_ENTITY_ID: SCHEME, ATTR_OPTION: "Rainbow"},
        blocking=True,
    )
    async_fire_mqtt_message(
        hass,
        REPORT,
        json.dumps(
            {
                "id": "r",
                "ts": 1,
                "code": "property_report",
                "ack": 0,
                "data": {"properties": {"work_mode": "scene", "fixed_scene_1": 4}},
            }
        ),
    )
    await hass.async_block_till_done()
    assert hass.states.get(SCHEME).state == STATE_UNKNOWN


async def test_bad_option(hass: HomeAssistant, setup) -> None:
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            SELECT_DOMAIN,
            SERVICE_SELECT_OPTION,
            {ATTR_ENTITY_ID: SCHEME, ATTR_OPTION: "Nope"},
            blocking=True,
        )


async def test_select_scene(hass: HomeAssistant, setup) -> None:
    state = hass.states.get(SCENE)
    assert state.state == STATE_UNKNOWN
    assert len(state.attributes["options"]) == 20

    await hass.services.async_call(
        SELECT_DOMAIN,
        SERVICE_SELECT_OPTION,
        {ATTR_ENTITY_ID: SCENE, ATTR_OPTION: "Stripe Flow"},
        blocking=True,
    )
    assert _sent(setup) == {
        "switch_led": True,
        "work_mode": "scene",
        "fixed_scene_1": 18,
    }
    assert hass.states.get(SCENE).state == "Stripe Flow"
    assert hass.states.get(LIGHT).attributes["effect"] == "Stripe Flow"

    await hass.services.async_call(
        SELECT_DOMAIN,
        SERVICE_SELECT_OPTION,
        {ATTR_ENTITY_ID: SCHEME, ATTR_OPTION: "White/Red"},
        blocking=True,
    )
    assert hass.states.get(SCENE).state == STATE_UNKNOWN
    assert hass.states.get(SCHEME).state == "White/Red"


async def test_select_color(hass: HomeAssistant, setup) -> None:
    state = hass.states.get(COLOR)
    assert state.state == STATE_UNKNOWN
    assert len(state.attributes["options"]) == 9

    await hass.services.async_call(
        SELECT_DOMAIN,
        SERVICE_SELECT_OPTION,
        {ATTR_ENTITY_ID: COLOR, ATTR_OPTION: "Blue"},
        blocking=True,
    )
    assert _sent(setup) == {
        "switch_led": True,
        "work_mode": "colour",
        "colour_data": "00f003e803e8",
    }
    assert hass.states.get(COLOR).state == "Blue"
    assert hass.states.get(LIGHT).attributes[ATTR_HS_COLOR] == (240, 100)

    await hass.services.async_call(
        LIGHT_DOMAIN,
        SERVICE_TURN_ON,
        {ATTR_ENTITY_ID: LIGHT, ATTR_HS_COLOR: (200, 100)},
        blocking=True,
    )
    assert hass.states.get(COLOR).state == STATE_UNKNOWN


async def test_scene_takes_the_scheme_colors(hass: HomeAssistant, setup) -> None:
    for entity_id, option in ((SCHEME, "White/Red"), (SCENE, "Wave")):
        await hass.services.async_call(
            SELECT_DOMAIN,
            SERVICE_SELECT_OPTION,
            {ATTR_ENTITY_ID: entity_id, ATTR_OPTION: option},
            blocking=True,
        )
    assert _sent(setup) == {
        "switch_led": True,
        "work_mode": "scene",
        "fixed_scene_1": 19,
        "fixed_scene_3": "ffffff,ff0000",
    }
