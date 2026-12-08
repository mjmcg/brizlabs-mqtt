"""Number and switch entities, and the light services."""

import json

import pytest
from homeassistant.components.number import (
    ATTR_VALUE,
    SERVICE_SET_VALUE,
)
from homeassistant.components.number import (
    DOMAIN as NUMBER_DOMAIN,
)
from homeassistant.components.switch import DOMAIN as SWITCH_DOMAIN
from homeassistant.const import (
    ATTR_ENTITY_ID,
    SERVICE_TURN_OFF,
    SERVICE_TURN_ON,
    STATE_OFF,
    STATE_ON,
    STATE_UNKNOWN,
)
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_mqtt_message,
)
from pytest_homeassistant_custom_component.typing import MqttMockHAClient

from custom_components.brizlabs_mqtt.const import DOMAIN

from .conftest import ISSUE, REPORT

pytestmark = pytest.mark.parametrize("expected_lingering_timers", [True])

LIGHT = "light.front_string_1"
SPEED = "number.front_string_1_scene_speed"
SENSITIVITY = "number.front_string_1_music_sensitivity"
TIMER = "number.front_string_1_off_timer"
REVERSE = "switch.front_string_1_scene_reverse"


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


async def test_entities_from_reports(hass: HomeAssistant, setup) -> None:
    for entity_id in (SPEED, SENSITIVITY, TIMER, REVERSE):
        assert hass.states.get(entity_id).state == STATE_UNKNOWN

    async_fire_mqtt_message(
        hass,
        REPORT,
        _report(speed=80, sensitivity="50", countdown=3600, isForward=False),
    )
    await hass.async_block_till_done()
    assert hass.states.get(SPEED).state == "80.0"
    assert hass.states.get(SENSITIVITY).state == "50.0"
    assert hass.states.get(TIMER).state == "60.0"
    assert hass.states.get(REVERSE).state == STATE_ON

    async_fire_mqtt_message(hass, REPORT, _report(isForward=True))
    await hass.async_block_till_done()
    assert hass.states.get(REVERSE).state == STATE_OFF


async def _set_number(hass: HomeAssistant, entity_id: str, value: float) -> None:
    await hass.services.async_call(
        NUMBER_DOMAIN,
        SERVICE_SET_VALUE,
        {ATTR_ENTITY_ID: entity_id, ATTR_VALUE: value},
        blocking=True,
    )


async def test_set_numbers(hass: HomeAssistant, setup) -> None:
    await _set_number(hass, SPEED, 80)
    assert _sent(setup) == {"speed": 80}
    assert hass.states.get(SPEED).state == "80.0"

    await _set_number(hass, SENSITIVITY, 30)
    assert _sent(setup) == {"sensitivity": 30}

    await _set_number(hass, TIMER, 1)
    assert _sent(setup) == {"countdown": 60}
    assert hass.states.get(TIMER).state == "1.0"

    await _set_number(hass, TIMER, 0)
    assert _sent(setup) == {"countdown": 0}


async def test_scene_reverse(hass: HomeAssistant, setup) -> None:
    await hass.services.async_call(
        SWITCH_DOMAIN, SERVICE_TURN_ON, {ATTR_ENTITY_ID: REVERSE}, blocking=True
    )
    assert _sent(setup) == {"isForward": False}
    assert hass.states.get(REVERSE).state == STATE_ON

    await hass.services.async_call(
        SWITCH_DOMAIN, SERVICE_TURN_OFF, {ATTR_ENTITY_ID: REVERSE}, blocking=True
    )
    assert _sent(setup) == {"isForward": True}


async def test_reverse_ignores_false_off_report(
    hass: HomeAssistant, setup, freezer
) -> None:
    """Seen on the lights: after an isForward change a lit set reports off."""
    async_fire_mqtt_message(hass, REPORT, _report(switch_led=True))
    await hass.async_block_till_done()

    await hass.services.async_call(
        SWITCH_DOMAIN, SERVICE_TURN_ON, {ATTR_ENTITY_ID: REVERSE}, blocking=True
    )
    async_fire_mqtt_message(hass, REPORT, _report(switch_led=False))
    await hass.async_block_till_done()
    assert hass.states.get(LIGHT).state == STATE_ON

    # Only the first one is ignored.
    async_fire_mqtt_message(hass, REPORT, _report(switch_led=False))
    await hass.async_block_till_done()
    assert hass.states.get(LIGHT).state == STATE_OFF


async def test_real_off_after_window(hass: HomeAssistant, setup, freezer) -> None:
    """The off timer firing later is a real off."""
    async_fire_mqtt_message(hass, REPORT, _report(switch_led=True))
    await hass.async_block_till_done()
    await _set_number(hass, TIMER, 1)

    freezer.tick(60)
    async_fire_mqtt_message(hass, REPORT, _report(switch_led=False))
    await hass.async_block_till_done()
    assert hass.states.get(LIGHT).state == STATE_OFF


async def test_turn_off_report_not_ignored(hass: HomeAssistant, setup) -> None:
    """Commands that include switch_led never suppress its report."""
    await hass.services.async_call(
        "light", "turn_on", {ATTR_ENTITY_ID: LIGHT}, blocking=True
    )
    async_fire_mqtt_message(hass, REPORT, _report(switch_led=False))
    await hass.async_block_till_done()
    assert hass.states.get(LIGHT).state == STATE_OFF


async def _call(hass: HomeAssistant, service: str, **data) -> None:
    await hass.services.async_call(
        DOMAIN, service, {ATTR_ENTITY_ID: LIGHT, **data}, blocking=True
    )


async def test_set_scene_colors(hass: HomeAssistant, setup) -> None:
    async_fire_mqtt_message(hass, REPORT, _report(switch_led=True))
    await hass.async_block_till_done()
    await _call(hass, "set_scene_colors", colors=["ff0000", [0, 255, 0]])
    assert _sent(setup) == {"fixed_scene_3": "ff0000,00ff00"}

    await _call(hass, "set_scene_colors", colors="#0000ff", scene="Chasing")
    assert _sent(setup) == {
        "work_mode": "scene",
        "fixed_scene_1": 4,
        "fixed_scene_3": "0000ff",
    }
    assert hass.states.get(LIGHT).attributes["effect"] == "Chasing"


@pytest.mark.parametrize(
    "data",
    [
        {"colors": []},
        {"colors": ["red"]},
        {"colors": ["ff0000"] * 37},
        {"colors": ["ff0000"], "scene": "Nope"},
    ],
)
async def test_set_scene_colors_invalid(hass: HomeAssistant, setup, data) -> None:
    with pytest.raises(Exception):  # noqa: B017 - vol.Invalid or MultipleInvalid
        await _call(hass, "set_scene_colors", **data)
    setup.async_publish.assert_not_called()


async def test_set_properties(hass: HomeAssistant, setup) -> None:
    await _call(hass, "set_properties", properties={"speed": 20, "isForward": False})
    assert _sent(setup) == {"speed": 20, "isForward": False}
    assert hass.states.get(SPEED).state == "20.0"
    assert hass.states.get(REVERSE).state == STATE_ON


async def test_set_properties_is_sent_as_given(hass: HomeAssistant, setup) -> None:
    async_fire_mqtt_message(
        hass, REPORT, _report(work_mode="scene", fixed_scene_1=9, bright_value=40)
    )
    await hass.async_block_till_done()
    await _call(hass, "set_properties", properties={"switch_led": True})
    assert _sent(setup) == {"switch_led": True}


async def test_set_properties_empty(hass: HomeAssistant, setup) -> None:
    with pytest.raises(Exception):  # noqa: B017 - schema rejects an empty dict
        await _call(hass, "set_properties", properties={})
    setup.async_publish.assert_not_called()


async def test_set_properties_bad_keys(hass: HomeAssistant, setup) -> None:
    with pytest.raises(ServiceValidationError):
        await _call(hass, "set_properties", properties={1: True})
