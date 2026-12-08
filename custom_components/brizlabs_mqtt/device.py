"""One light set's MQTT link: subscribes to its reports and sends commands."""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from typing import Any

from homeassistant.components import mqtt
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError

from . import protocol

_LOGGER = logging.getLogger(__name__)

# After a command that doesn't include switch_led, a set may answer with a
# wrong {"switch_led": false} (seen after every isForward change, while lit).
# Ignore a contradicting switch_led-only report for this long.
SPURIOUS_SWITCH_WINDOW = 3.0


class BrizLabsDevice:
    """State and messaging for one set.

    ``properties`` holds the last known value of each data point, from the
    set's reports and from commands sent to it. A command that includes
    switch_led is answered with a report of switch_led only; others may get no
    answer, or the wrong switch_led (see SPURIOUS_SWITCH_WINDOW).

    A set reboots onto its stock pattern and says so with an info message,
    then reports switch_led. That report is when its look is sent again.
    """

    def __init__(self, hass: HomeAssistant, product_id: str, device_id: str) -> None:
        self.hass = hass
        self.product_id = product_id
        self.device_id = device_id
        self.properties: dict[str, Any] = {}
        self.firmware: str | None = None
        self._listeners: list[Callable[[], None]] = []
        self._unsubscribe: CALLBACK_TYPE | None = None
        self._ignore_switch_until = 0.0
        self._rebooted = False

    @property
    def report_topic(self) -> str:
        return protocol.report_topic(self.product_id, self.device_id)

    @property
    def issue_topic(self) -> str:
        return protocol.issue_topic(self.product_id, self.device_id)

    async def async_start(self) -> None:
        """Subscribe to the set's reports."""
        self._unsubscribe = await mqtt.async_subscribe(
            self.hass, self.report_topic, self._handle_message, qos=1
        )

    @callback
    def async_stop(self) -> None:
        if self._unsubscribe is not None:
            self._unsubscribe()
            self._unsubscribe = None

    @callback
    def async_add_listener(self, listener: Callable[[], None]) -> CALLBACK_TYPE:
        """Call listener after each state change; returns the remover."""
        self._listeners.append(listener)

        @callback
        def remove() -> None:
            self._listeners.remove(listener)

        return remove

    @callback
    def _notify(self) -> None:
        for listener in list(self._listeners):
            listener()

    @callback
    def _handle_message(self, msg: mqtt.ReceiveMessage) -> None:
        message = protocol.parse_message(msg.payload)
        if message is None:
            _LOGGER.debug("Ignoring unreadable message on %s", msg.topic)
            return
        if message.code == protocol.CODE_PROPERTY_REPORT:
            props = message.properties
            if self._is_spurious_switch_report(props):
                _LOGGER.debug(
                    "Ignoring %s from %s right after a command", props, self.device_id
                )
                return
            if props:
                self._apply(props)
                self._notify()
            if self._rebooted:
                self._rebooted = False
                self.hass.async_create_task(self._async_restore_look())
        elif message.code == protocol.CODE_INFO:
            self._rebooted = True
            version = message.data.get("version")
            if isinstance(version, str) and version != self.firmware:
                self.firmware = version
                self._notify()
        else:
            _LOGGER.debug("Unhandled %s message from %s", message.code, self.device_id)

    async def _async_restore_look(self) -> None:
        """Switch a rebooted set on again with its look, and forget the rest."""
        looks = protocol.looks_after_reboot(self.properties)
        switch_led = self.properties.get(protocol.SWITCH_LED)
        self.properties = {protocol.SWITCH_LED: switch_led}
        self._notify()
        if switch_led is not True:
            return
        try:
            for look in looks:
                await self.async_send({protocol.SWITCH_LED: True, **look})
        except HomeAssistantError as err:
            _LOGGER.warning(
                "Could not restore %s after a reboot: %s", self.device_id, err
            )

    def _is_spurious_switch_report(self, props: dict[str, Any]) -> bool:
        """A lone switch_led report that contradicts state, just after a command."""
        if time.monotonic() >= self._ignore_switch_until:
            return False
        if props.keys() != {protocol.SWITCH_LED}:
            return False
        if props[protocol.SWITCH_LED] == self.properties.get(protocol.SWITCH_LED):
            return False
        self._ignore_switch_until = 0.0  # only the first one
        return True

    def _apply(self, properties: dict[str, Any]) -> None:
        """Update state. A single colour and a scheme replace each other."""
        if protocol.COLOUR_DATA in properties:
            self.properties.pop(protocol.PAINT_COLOUR_DATA, None)
        if protocol.PAINT_COLOUR_DATA in properties:
            self.properties.pop(protocol.COLOUR_DATA, None)
        self.properties.update(properties)

    @callback
    def restore(self, properties: dict[str, Any]) -> None:
        """Seed state saved before a restart, without overwriting newer reports."""
        for key, value in protocol.normalize_properties(properties).items():
            self.properties.setdefault(key, value)
        self._notify()

    async def async_set(self, properties: dict[str, Any]) -> None:
        """Send properties, completed with what the set needs to keep its look."""
        await self.async_send(protocol.complete_properties(properties, self.properties))

    async def async_send(self, properties: dict[str, Any]) -> None:
        """Send a property_set as given and apply it optimistically."""
        await mqtt.async_publish(
            self.hass,
            self.issue_topic,
            protocol.build_property_set(properties),
            qos=1,
        )
        self._ignore_switch_until = (
            0.0
            if protocol.SWITCH_LED in properties
            else time.monotonic() + SPURIOUS_SWITCH_WINDOW
        )
        self._apply(properties)
        self._notify()
