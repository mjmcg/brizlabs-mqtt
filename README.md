# BrizLabs MQTT

A Home Assistant integration for BrizLabs RY smart string lights, controlled over
**local MQTT** with no cloud and no Bluetooth.

> Status: early, in use on three sets.

## How it works

The lights run the white-label "Rino" IoT firmware. They connect to a cloud MQTT broker
(`mqtt.brizlabs.com`, plain MQTT on port 1883) and talk on these topics:

| Topic | Direction |
|---|---|
| `rlink/v2/<productId>/<deviceId>/report` | light → broker (state reports) |
| `rlink/v2/<productId>/<deviceId>/issue` | broker → light (commands) |

If you point that hostname at your own broker with a DNS rewrite, the lights connect locally.
This integration then uses Home Assistant's MQTT integration to read reports and send
commands. It has no MQTT client of its own.

The lights sign in with a password that changes, so the broker they connect to has to accept
any login. Use a separate broker for them, bridged to Home Assistant's broker for the
`rlink/#` topics only. Don't open Home Assistant's own broker to anonymous clients.

## Features

- **Discovery:** when a set reports over MQTT, Home Assistant offers to add it. You can
  also add one by its product and device IDs (from the topic).
- **Light:** on/off, brightness, colour, and effects for the 20 scenes and 8 music modes
  (shown as "Music: …"). Scene names match the BrizLabs app.
- **Scene** dropdown: the app's 20 animated scenes. A scene picked while a scheme shows
  takes that scheme's colors.
- **Color scheme** dropdown: the app's 26 static multicolour schemes (Control → Schemes),
  named by their colours, e.g. "White/Red".
- **Color** dropdown: the nine single colors those schemes are built from, by name.
- **Controls** (configuration entities): Scene speed (0–100), Scene reverse, Music
  sensitivity (0–100), and Off timer (minutes; 0 cancels).
- **Firmware version** on the device page, from the message a set sends when it boots.

### Services

`brizlabs_mqtt.set_scene_colors` sets the colours scenes use, and can switch scene at the
same time:

```yaml
action: brizlabs_mqtt.set_scene_colors
target:
  entity_id: light.front_string_1
data:
  colors: ["ff0000", "00ff00", [0, 0, 255]]
  scene: Chasing
```

`brizlabs_mqtt.set_properties` sends raw data point values, for anything the entities don't
cover:

```yaml
action: brizlabs_mqtt.set_properties
target:
  entity_id: light.front_string_1
data:
  properties: {speed: 80, isForward: false}
```

## Limits

- **State after a restart:** the lights can't be asked for their state, so the integration
  restores the last known state and updates it from each report. A change made with the
  set's button or over Bluetooth only shows up after the next report.
- **Availability:** the lights send no heartbeat or "offline" message, so a set that loses
  power still shows its last state.
- **Switching on:** a set told to switch on restarts its stock pattern, so turning the
  light on or changing its brightness sends what it was showing as well.
- **After a reboot:** a set comes back on its stock pattern. The integration switches it
  on again with its last color or scheme, or the scene picked from one; anything else it
  knew reads as unknown.

## Local broker

[DEPLOY.md](DEPLOY.md) walks through the whole setup step by step, with checks. It's
written so you can point an AI agent at it to help with the deployment.

The lights only talk to the broker their firmware names, `mqtt.brizlabs.com`, and sign in
with a password that changes. To bring them local you need three things:

1. **An open broker for the lights.** `broker/` has a Docker Compose file for one: Mosquitto
   that accepts any login and bridges only the `rlink/#` topics to Home Assistant's broker.

   ```bash
   cd broker
   cp .env.example .env    # set HA_MQTT_HOST, HA_MQTT_USER, HA_MQTT_PASSWORD
   docker compose up -d
   ```

   Create the bridge login on Home Assistant's broker first. The container refuses to
   bridge `#`, which would expose all of Home Assistant's MQTT traffic.
2. **A DNS rewrite** of `mqtt.brizlabs.com` to the broker's IP, for the lights' IPs only
   (AdGuard Home, Pi-hole, or your router). Give the lights DHCP reservations first.
3. **A firewall rule** that lets only the lights' IPs reach the broker on TCP 1883, since
   it checks no logins.

Power-cycle the lights. They connect to the local broker, and Home Assistant offers to add
each one. The BrizLabs app and cloud stop reaching them; Bluetooth control in the app
still works.

## Installation

With the Marketplace (Home Assistant 2026.11 and later) or HACS: add this repository as a
custom repository (type Integration), install **BrizLabs MQTT**, and restart Home Assistant.

Or copy `custom_components/brizlabs_mqtt` into your Home Assistant
`config/custom_components/` folder and restart.

## Development

```bash
uv venv --python 3.14 && source .venv/bin/activate
uv pip install -r requirements_test.txt
pytest
```

## License

MIT
