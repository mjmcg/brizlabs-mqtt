"""Select entities: the app's scenes and colour schemes, and named colors."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.select import SelectEntity, SelectEntityDescription
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import BrizLabsConfigEntry, protocol
from .device import BrizLabsDevice
from .entity import BrizLabsEntity


@dataclass(frozen=True, kw_only=True)
class BrizLabsSelectDescription(SelectEntityDescription):
    """A select over one kind of look: its names and the properties behind them."""

    key: str
    options: list[str]
    to_properties: Callable[[str], dict[str, Any] | None]
    from_properties: Callable[[dict[str, Any]], str | None]


SELECTS: tuple[BrizLabsSelectDescription, ...] = (
    BrizLabsSelectDescription(
        key="scene",
        translation_key="scene",
        options=protocol.SCENE_LIST,
        to_properties=protocol.scene_to_properties,
        from_properties=protocol.scene_from_properties,
    ),
    BrizLabsSelectDescription(
        key="color_scheme",
        translation_key="color_scheme",
        options=protocol.SCHEME_LIST,
        to_properties=protocol.scheme_to_properties,
        from_properties=protocol.scheme_from_properties,
    ),
    BrizLabsSelectDescription(
        key="color",
        translation_key="color",
        options=protocol.COLOR_LIST,
        to_properties=protocol.color_to_properties,
        from_properties=protocol.color_from_properties,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: BrizLabsConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    async_add_entities(
        BrizLabsSelect(entry.runtime_data, entry.title, description)
        for description in SELECTS
    )


class BrizLabsSelect(BrizLabsEntity, SelectEntity):
    """Unknown while the set shows something that is not one of its options."""

    entity_description: BrizLabsSelectDescription

    def __init__(
        self,
        device: BrizLabsDevice,
        name: str,
        description: BrizLabsSelectDescription,
    ) -> None:
        super().__init__(device, name, description.key)
        self.entity_description = description

    @property
    def current_option(self) -> str | None:
        return self.entity_description.from_properties(self.device.properties)

    async def async_select_option(self, option: str) -> None:
        if (props := self.entity_description.to_properties(option)) is None:
            raise ServiceValidationError(f"Unknown option: {option}")
        await self.device.async_set({protocol.SWITCH_LED: True, **props})
