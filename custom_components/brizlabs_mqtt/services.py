"""Entity services on the light: custom scene colours and raw writes."""

from __future__ import annotations

from typing import Any

import voluptuous as vol
from homeassistant.components.light import DOMAIN as LIGHT_DOMAIN
from homeassistant.core import HomeAssistant, ServiceCall, callback
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import service

from . import protocol
from .const import DOMAIN

SERVICE_SET_SCENE_COLORS = "set_scene_colors"
SERVICE_SET_PROPERTIES = "set_properties"

ATTR_COLORS = "colors"
ATTR_SCENE = "scene"
ATTR_PROPERTIES = "properties"


def _colors(value: Any) -> list[tuple[int, int, int]]:
    try:
        colors = [protocol.parse_rgb(item) for item in cv.ensure_list(value)]
        protocol.encode_scene_colors(colors)
    except ValueError as err:
        raise vol.Invalid(str(err)) from err
    return colors


SET_SCENE_COLORS_SCHEMA = {
    vol.Required(ATTR_COLORS): _colors,
    vol.Optional(ATTR_SCENE): vol.In(list(protocol.SCENES.values())),
}

SET_PROPERTIES_SCHEMA = {
    vol.Required(ATTR_PROPERTIES): vol.All(dict, vol.Length(min=1)),
}


async def _set_scene_colors(entity: Any, call: ServiceCall) -> None:
    props: dict[str, Any] = {
        protocol.FIXED_SCENE_3: protocol.encode_scene_colors(call.data[ATTR_COLORS])
    }
    if (scene := call.data.get(ATTR_SCENE)) is not None:
        props = {**protocol.effect_to_properties(scene), **props}  # type: ignore[dict-item]
    await entity.device.async_set(props)


async def _set_properties(entity: Any, call: ServiceCall) -> None:
    properties: dict[str, Any] = call.data[ATTR_PROPERTIES]
    if not all(isinstance(key, str) for key in properties):
        raise ServiceValidationError("Property names must be strings")
    await entity.device.async_send(dict(properties))


@callback
def async_setup_services(hass: HomeAssistant) -> None:
    service.async_register_platform_entity_service(
        hass,
        DOMAIN,
        SERVICE_SET_SCENE_COLORS,
        entity_domain=LIGHT_DOMAIN,
        schema=SET_SCENE_COLORS_SCHEMA,
        func=_set_scene_colors,
    )
    service.async_register_platform_entity_service(
        hass,
        DOMAIN,
        SERVICE_SET_PROPERTIES,
        entity_domain=LIGHT_DOMAIN,
        schema=SET_PROPERTIES_SCHEMA,
        func=_set_properties,
    )
