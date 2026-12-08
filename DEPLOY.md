# Deploying BrizLabs MQTT (guide for people and AI agents)

This guide takes a user from BrizLabs RY string lights on the BrizLabs cloud to lights
controlled by Home Assistant over local MQTT. It is written so an AI agent can follow it
step by step with the user. If you are an agent: read the whole file first, follow the
rules below, and confirm each check before moving on.

## What you are building

```
light --(DNS: mqtt.brizlabs.com -> broker IP)--> open Mosquitto broker (broker/compose.yml)
      open broker <--bridge, rlink/# only--> Home Assistant's MQTT broker
      Home Assistant MQTT integration --> this integration (brizlabs_mqtt)
```

- The lights' firmware connects to `mqtt.brizlabs.com:1883` (plain MQTT) and signs in with
  a password that changes. No broker can check it, so the lights need a broker that
  accepts any login.
- That open broker must not be Home Assistant's own broker. It bridges only the lights'
  topics (`rlink/#`) to Home Assistant's broker.
- Topics: `rlink/v2/<productId>/<deviceId>/report` (light to broker) and `.../issue`
  (commands).

## Rules for agents

- **Ask before changing DNS, DHCP, firewall rules or Home Assistant config.** These affect
  the user's whole network or home. Show the exact change first.
- **Never print passwords or tokens** in chat or logs. Put secrets in `broker/.env`
  (ignored by Git) or let the user type them into the Home Assistant UI themselves.
- **Never bridge `#`** and never allow anonymous logins on Home Assistant's broker. Either
  exposes all of the home's MQTT traffic to the lights' network.
- **Don't poll Home Assistant's HTTP API without a token** (for example to wait for a
  restart). Each 401 counts as a failed login and Home Assistant bans the IP. Poll
  `/manifest.json` instead, or use an authenticated client.
- Change one light or one setting at a time and ask the user what the lights did. You
  can't see them.
- Leave Mosquitto debug logging off on Home Assistant's broker; it logs passwords.

## Ask the user first

1. Which machine will run the open broker (needs Docker with Compose), and its IP.
2. Home Assistant's IP, and whether its broker is the Mosquitto app (add-on) or another.
3. Their DNS server (AdGuard Home, Pi-hole, router, ...), and whether it can rewrite a
   hostname for specific client IPs.
4. Their router or firewall, and whether the lights are on a separate VLAN.
5. How many light sets, and that the lights are already set up on Wi-Fi in the BrizLabs
   app.

Requirements: Home Assistant 2026.10 or later with the MQTT integration set up.

## Steps

### 1. Find the lights and reserve their IPs

Find each light's IP and MAC in the router's client list. They are ESP32-based and often
show the hostname `espressif`. Create a DHCP reservation for each, so DNS and firewall
rules can target fixed IPs.

Check: each light has a fixed IP, and the user knows which IP is which set.

### 2. Create a bridge login on Home Assistant's broker

With the Mosquitto app: Settings > Apps > Mosquitto broker > Configuration > Logins, add a
user (for example `brizlabs-bridge`) with a strong password, save, and restart the app.
Let the user type the password.

Check: the Mosquitto app log shows the user being set up after the restart. Saving logins
in the UI sometimes doesn't stick; if the user isn't listed, save again.

### 3. Run the open broker

On the broker machine, with a copy of this repository's `broker/` folder:

```bash
cd broker
cp .env.example .env    # the user sets HA_MQTT_HOST, HA_MQTT_USER, HA_MQTT_PASSWORD
docker compose up -d
docker compose logs iot-mqtt
```

Check: the log shows `Bridging rlink/# to Home Assistant` and a successful bridge
connection, with no `Connection Refused: not authorised`. Port 1883 must be free on that
machine.

### 4. Rewrite the lights' DNS

Point `mqtt.brizlabs.com` at the broker's IP **for the lights' IPs only**. In AdGuard Home
a custom filtering rule per light does this:

```
||mqtt.brizlabs.com^$dnsrewrite=NOERROR;A;<broker IP>,client=<light IP>
```

Pi-hole and most routers can only rewrite for every client. That also works, but the
BrizLabs app on phones will then stop reaching the cloud broker.

Check: the lights use this DNS server (from DHCP). The DNS server's query log shows the
lights asking for `mqtt.brizlabs.com` after a power cycle, and answers with the broker's
IP. If it still answers with the cloud address, clear the DNS server's cache.

### 5. Limit who can reach the broker

The broker accepts any login, so allow only the lights' IPs to reach the broker's TCP
port 1883. On a separate IoT VLAN this is usually a rule from an IP group of the lights
to the broker IP on TCP 1883.

Check: from a device that isn't a light, `nc -vz <broker IP> 1883` is refused or times
out (skip this if the broker machine is on the same network with no firewall between).

### 6. Bring the lights over

Watch the broker while the user power-cycles one light:

```bash
docker exec iot-mqtt mosquitto_sub -v -t 'rlink/#' -W 300
```

A light reports only when it boots or is sent a command. On boot it sends an `info`
message and `switch_led`.

Check: messages appear on `rlink/v2/<productId>/<deviceId>/report`. If nothing appears,
check DNS (step 4) and the firewall (step 5) before anything else. Then do the other
lights.

### 7. Install the integration

With the Marketplace (Home Assistant 2026.11 and later) or HACS: add
`https://github.com/mjmcg/brizlabs-mqtt` as a custom repository (type Integration),
install **BrizLabs MQTT**, and restart Home Assistant. Without either, copy
`custom_components/brizlabs_mqtt` into `config/custom_components/` and restart.

### 8. Add the lights

Home Assistant offers "BrizLabs light set found" in Settings > Devices & services for
each light that has reported since the restart. Power-cycle a light if it isn't offered.
Give each a name. A light can also be added by hand with its product and device IDs from
the topic.

### 9. Test, one at a time

On one light, with the user watching: turn it off and on, set a colour, pick a scene
from the **Scene** dropdown, and a scheme from the **Color scheme** dropdown.

## Good to know

- The lights can't be asked for their state. The integration restores the last known
  state after a restart; changes made with the set's button or over Bluetooth show only
  after the light's next report.
- After the move, the BrizLabs app reaches the lights only over Bluetooth.
- A scene has colours of its own. Picked while a scheme shows, it takes that scheme's;
  `set_scene_colors` sets any others.
- To undo everything: remove the DNS rewrite and power-cycle the lights; they go back to
  the BrizLabs cloud.
