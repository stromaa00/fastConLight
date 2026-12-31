# fastConLight - Technical Specification & User Guide

> **Version:** 2.1.0 (HA Bluetooth) / 2.0.0 (ESPHome) / 1.0.0 (Arduino Legacy)  
> **Platform:** ESP32 with Bluetooth 5.0, or the Home Assistant host's own Bluetooth adapter  
> **Last Updated:** August 19, 2026

---

## Table of Contents

1. [Executive Summary](#1-executive-summary)
2. [System Architecture](#2-system-architecture)
3. [Hardware Requirements](#3-hardware-requirements)
4. [Protocol Specification](#4-protocol-specification)
5. [Device Types](#5-device-types)
6. [ESPHome Component](#6-esphome-component)
7. [Home Assistant Integration](#7-home-assistant-integration)
8. [Configuration Reference](#8-configuration-reference)
9. [Command Reference](#9-command-reference)
10. [User Guide](#10-user-guide)
11. [Known Limitations](#11-known-limitations)
12. [Testing](#12-testing)

---

## 1. Executive Summary

fastConLight is an ESP32-based IoT gateway that bridges **BRMesh/Fastcon** Bluetooth Low Energy (BLE) lighting devices to **Home Assistant**. It enables centralized control and automation of BLE mesh lighting networks without requiring the proprietary BRMesh mobile application.

The project provides three implementations:

| Version | Best For | Setup Complexity | Features |
|---------|----------|------------------|----------|
| **HA Bluetooth** (`custom_components/fastcon`) | HA on Linux with a Bluetooth adapter in range | ⭐ Easiest | No extra hardware, UI setup, auto-adds discovered lights, persistent bindings |
| **ESPHome** | Lights out of range of the HA host | ⭐⭐ Easy | Native HA API, OTA, Web UI, YAML config |
| **Arduino/PlatformIO** | Advanced users | ⭐⭐⭐⭐ Complex | Full control, MQTT, Custom code |

### Key Capabilities

- **BLE Extended Advertising** scanning and transmission
- **Device discovery** and automatic parsing of BRMesh broadcasts
- **Encrypted command transmission** using device-specific keys
- **Home Assistant integration** via native API (ESPHome) or MQTT (Arduino)
- **Device binding** with configurable mesh addresses
- **Multiple light types** support (RGB, RGBCW, RGBW, CCT, PWR)

---

## 2. System Architecture

### 2.1 High-Level Diagram

```
┌─────────────────┐     BLE 5.0      ┌──────────────────┐     WiFi      ┌─────────────────────┐
│                 │  Extended Adv.   │                  │               │                     │
│  BRMesh Lights  │◄────────────────►│  ESP32 Gateway   │◄─────────────►│  Home Assistant     │
│  (BLE Mesh)     │                   │  (fastConLight)  │               │  (Native API/MQTT)  │
│                 │                   │                  │               │                     │
└─────────────────┘                   └──────────────────┘               └─────────────────────┘
```

### 2.2 Data Flow

```
BLE Advertisement Received
    ↓
Filter by Address Prefix (0x11:0x22)
    ↓
Check Payload Header (13FFF0FF)
    ↓
Decrypt Payload with Phone Key
    ↓
Parse Device Information (DID, Name, Type, Key)
    ↓
Check if Device Already Exists
    ↓
Create Light Entity / Log Discovery
    ↓
Register with Home Assistant
```

### 2.3 Command Flow

```
Home Assistant Command
    ↓
ESPHome API / MQTT Message
    ↓
Parse Command Type & Parameters
    ↓
Generate BLE Command Payload
    ↓
Encrypt & Encode (whitening + CRC)
    ↓
Transmit as BLE Extended Advertisement (3s)
    ↓
Update Home Assistant State
```

---

## 3. Hardware Requirements

### 3.1 Supported Boards

The ESP32 firmware uses the ESP-IDF extended advertising API, which only exists on chips with Bluetooth 5.0 (ESP32-S3, -C3, -C6, -H2). Boards built on the original ESP32 (Bluetooth 4.2) do not support it.

| Board | Chip | Bluetooth | Programming Pin | Supported | Notes |
|-------|------|-----------|-----------------|-----------|-------|
| Heltec WiFi LoRa 32 V3 | ESP32-S3 | 5.0 | GPIO 0 | ✅ | Debug support, custom partition |
| ESP32-C6 DevKitC-1 | ESP32-C6 | 5.0 | GPIO 0 | ✅ | Custom partition table required |
| TTGO T-Beam | ESP32 | 4.2 | GPIO 0 | ❌ | No extended advertising |
| Generic ESP32-POE | ESP32 | 4.2 | GPIO 39 | ❌ | No extended advertising |

BRMesh packets are 31 bytes and fit a legacy (Bluetooth 4.x) advertisement, which is why the HA Bluetooth option (§7.3) works with ordinary adapters.

### 3.2 Minimum Requirements

- **RAM:** 520KB minimum (BLE + WiFi operation)
- **BLE:** Extended advertising callbacks support
- **WiFi:** 2.4GHz network
- **Groups:** a light stores one group id (0 = none). **Configure → Groups** saves a group (id 1–255, name, lights) and sends control type 1 `21 <mesh address> <group>` (not forwarded) to every light that joins or leaves (group 0). Groups and memberships are stored with the devices. Details and captures: [docs/BRMESH_APP_NOTES.md](docs/BRMESH_APP_NOTES.md#7-groups).
- **Effects:** **Configure → Effects** stores colour effects (name, mode fade/jump, speed 1–100, up to 9 colours) with the devices; defaults are the BRMesh app's 21 predefined effects (docs/BRMESH_APP_NOTES.md), re-addable from the Effects menu. Colour lights, groups and All lights list them as HA effects. Starting one sends control type 8 `[8 | (2 + n) << 4] [address] [speed] [mode << 6 | colour 1] [colour 2…]` (colours 3-bit: bit 0 blue, bit 1 red, bit 2 green) to each light separately (effects address one light). A colour or white command ends an effect; plain on or a new brightness sends the short on command, which keeps it running. The short on command is also what plain on sends without an effect, so lights keep the colour or white they have, also one set in the BRMesh app (HA doesn't know it and may show another colour). Details: [docs/BRMESH_APP_NOTES.md](docs/BRMESH_APP_NOTES.md).
- **Storage:** Custom partition table for ESP32-C6

### 3.3 ESPHome Configuration Files

| File | Target Board |
|------|--------------|
| `fastcon-esp32.yaml` | Generic ESP32 (needs a Bluetooth 5.0 chip, see §3.1) |
| `fastcon-esp32c6.yaml` | ESP32-C6 DevKitC-1 |
| `fastcon-heltec.yaml` | Heltec WiFi LoRa 32 V3 |

---

## 4. Protocol Specification

### 4.1 BLE Scanning

- **Scan Type:** Active
- **Scan Interval:** 40 units
- **Scan Window:** 40 units
- **PHY:** Both coded and uncoded supported
- **Address Filter:** Devices with prefix `0x11:0x22`
- **Payload Header:** `13FFF0FF`

### 4.2 Encryption

- **Phone Key:** 4-byte encryption key (default: `0xA1, 0xA2, 0xA3, 0xA4`)
- **Header Encryption:** XOR with `DEFAULT_ENCRYPT_KEY` (`0x5E, 0x36, 0x7B, 0xC4`)
- **Data Encryption:** XOR with device-specific key (cycled every 4 bytes)
- **Command Encryption:** XOR with device key

### 4.3 Whitening Encoding

- **Seed:** `0x25`
- **Purpose:** Ensures signal spectrum distribution for BLE transmission
- **Implementation:** 7-state LFSR-based bit manipulation

### 4.4 CRC Calculation

- **Algorithm:** CRC-16/X-25 (polynomial `0x1021` reflected, initial value `0xFFFF`, final XOR `0xFFFF`)
- **Input:** Address bytes + data bytes
- **Output:** 16-bit CRC appended to payload, low byte first

Confirmed from commands relayed by real lights (October 2026). The ESP32 firmware (Arduino and ESPHome) uses CRC-16/CCITT-FALSE (not reflected, no final XOR) instead; lights accept those frames too, so they apparently don't check the CRC, but the HA integration now sends exactly what the lights produce.

### 4.5 BLE Command Structure

```
┌─────────────────────────────────────────────────────────────┐
│ BLE_PREDATA (7 bytes)                                       │
│ 0x02, 0x01, 0x02, 0x1b, 0xff, 0xf0, 0xff                   │
├─────────────────────────────────────────────────────────────┤
│ RF Payload (whitened + CRC)                                 │
│ Header (0x71, 0x0f, 0x55) + Address + Data + CRC(2 bytes)  │
├─────────────────────────────────────────────────────────────┤
│ BLE Fastcon Body (encrypted)                                │
│ Control Byte + Sequence + Safe Key + Checksum + Data        │
└─────────────────────────────────────────────────────────────┘
```

### 4.6 BLE Advertising Parameters

| Parameter | Value |
|-----------|-------|
| Advertisement Duration | 3000 ms |
| Command Retry Count | 1 |
| BLE Address | `0xC1:0xC2:0xC3` (default) |
| Advertising Interval | 0x45 |
| Channel Map | All channels |
| Own Address Type | Random |

---

## 5. Device Types

The BRMesh app knows many more types than listed here. The full list from the app is in [docs/BRMESH_APP_NOTES.md](docs/BRMESH_APP_NOTES.md#2-device-types).

### 5.1 Light Types

| Device Type | Code (Dec) | Code (Hex) | Description |
|-------------|------------|------------|-------------|
| Light_RGBCW | 43050 | 0xA82A | RGB + Cold/Warm White |
| Light_RGB | 43168 | 0xA8A0 | RGB color |
| Light_CCT | 43051 | 0xA82B | Color temperature adjustable |
| Light_RGBW | 43169 | 0xA8A1 | RGB + White |
| Light_PWR | 43049 | 0xA829 | Power control |
| Light_W_CW | 43745 | 0xAAE1 | White + Cold/Warm |
| Light_BURDEN_W | 43759 | 0xAAEF | White burden |
| Light_BURDEN_CW | 43754 | 0xAAEA | Cold/Warm burden |
| Light_COMPOSE | 43709 | 0xAABD | Composed light |

### 5.2 Other Device Types

| Device Type | Code (Dec) | Code (Hex) | Description |
|-------------|------------|------------|-------------|
| Curtain | 43499 | 0xA9EB | Curtain controller |
| Fan | 44049 | 0xAC11 | Fan controller |
| Gateway | 43500 | 0xA9EC | Mesh gateway |
| Gateway_AC | 43756 | 0xAAEC | AC gateway |
| Gateway_IHG | 10058 | 0x274A | IHG gateway |
| Relay_3 | 43463 | 0xA9C7 | Triple relay |
| Relay_3_Wireless | 43462 | 0xA9C6 | Triple wireless relay |
| Panel_4 | 43473 | 0xA9D1 | 4-button panel |
| Panel_4_Wireless | 43472 | 0xA9D0 | 4-button wireless panel |
| Panel_6 | 43461 | 0xA9C5 | 6-button panel |
| Panel_6_Wireless | 43459 | 0xA9C3 | 6-button wireless panel |
| Panel_8 | 43733 | 0xAAD5 | 8-button panel |
| Panel_8_2 | 43734 | 0xAAD6 | 8-button panel v2 |
| Relay_1 | 43525 | 0xAA05 | Single relay |
| Relay_2 | 43474 | 0xA9D2 | Dual relay |
| Relay_4 | 43680 | 0xAAA0 | Quad relay |
| Sensor_Door | 43505 | 0xA9F1 | Door sensor |
| Sensor_IR | 43516 | 0xA9FC | IR sensor |
| Sensor_Radar | 43808 | 0xAB20 | Radar sensor |
| Sensor_Water | 43791 | 0xAB0F | Water sensor |
| Thermostat | 43919 | 0xAB8F | Thermostat |
| Meta_PAD | 43518 | 0xA9FE | Meta pad |
| Meta_PAD_2 | 43974 | 0xABC6 | Meta pad v2 |

---

## 6. ESPHome Component

### 6.1 Component Structure

```
components/fastcon/
├── __init__.py                  # Component registration & Python config
├── light.py                     # Light platform registration
├── fastcon_component.h          # Main component header
├── fastcon_component.cpp        # Main component implementation
├── fastcon_light.h              # Light entity header
├── fastcon_light.cpp            # Light entity implementation
├── fastcon_protocol.h           # BRMesh protocol definitions
└── fastcon_protocol.cpp         # Protocol implementation
```

### 6.2 Component Configuration

```yaml
fastcon:
  id: fastcon_hub              # Required: Component ID
  phone_key: "A1A2A3A4"        # Optional: BRMesh encryption key (default: A1A2A3A4)
  auto_discover: true          # Optional: Log discovered devices (default: true)
```

### 6.3 Light Platform Configuration

```yaml
light:
  - platform: fastcon
    name: "Light Name"                # Required: Display name
    fastcon_id: fastcon_hub          # Required: Parent component ID
    device_id: "AABBCCDDEEFF"        # Required: 6-byte device ID (12 hex chars)
    device_type: "A8A1"              # Required: 2-byte device type (4 hex chars)
    device_key: "11223344"           # Required: 4-byte device key (8 hex chars)
    mesh_address: 1                  # Optional: Mesh address 0-255 (default: 0)
```

### 6.4 Actions

**Scan for devices:**
```yaml
- fastcon.scan:
    id: fastcon_hub
```

**Bind all devices:**
```yaml
- fastcon.bind_all:
    id: fastcon_hub
```

### 6.5 Light Capabilities

| Device Type | On/Off | Brightness | RGB | White | CCT |
|-------------|--------|------------|-----|-------|-----|
| Light_RGB (A8A0) | ✅ | ✅ | ✅ | ❌ | ❌ |
| Light_RGBCW (A83A) | ✅ | ✅ | ✅ | ✅ | ✅ |
| Light_RGBW (A8A1) | ✅ | ✅ | ✅ | ✅ | ❌ |
| Light_CCT (A83B) | ✅ | ✅ | ❌ | ❌ | ✅ |
| Light_PWR (A839) | ✅ | ❌ | ❌ | ❌ | ❌ |

---

## 7. Home Assistant Integration

### 7.1 ESPHome Version (Recommended)

- **Native API** - No MQTT configuration needed
- **Auto-Discovery** - Device appears in Settings → Devices & Services
- **API Encryption** - Secure communication with Home Assistant
- **OTA Updates** - Wireless firmware updates
- **Web Interface** - Built-in diagnostics on port 80

### 7.2 Arduino Version (Legacy)

- **MQTT Discovery** - Uses `homeassistant/light/{uniqueId}/config` topic
- **Command Topic:** `aha/{uniqueId}/cmd_t`
- **State Topic:** `aha/{uniqueId}/state_t`
- **Device Metadata:**
  - Manufacturer: "Dodosoft"
  - Model: "BRMesh"
  - Software Version: "1.0.0"

### 7.3 Home Assistant Bluetooth (no ESP32)

The `custom_components/fastcon` integration runs inside Home Assistant and uses the host's Bluetooth adapter instead of an ESP32.

**How it works**

- **Receiving:** registers with HA's `bluetooth` integration for manufacturer ID `0xFFF0` from addresses starting `11:22:`, or from the light's own address (its DID backwards, e.g. Dusktec TD3C001). Discovery broadcasts are parsed and new devices are added automatically with the next free mesh address (1-255). Broadcasts heard by ESPHome Bluetooth proxies are received too.
- **Sending:** HA's Bluetooth stack can only scan, so commands are broadcast through the Linux Bluetooth management API (MGMT, *Add Extended Advertising Parameters/Data*) with the same 31 bytes the firmware sends (flags `02 01 02` + manufacturer data `0xFFF0` + 24-byte command), at a 100 ms interval for the configured duration (default 3 s).
  - BlueZ's D-Bus `LEAdvertisement1` API is only a fallback: it reserves space for its own flags, so the kernel rejects the 31-byte packet with `Invalid Parameters (0x0d)` (seen on a Home Assistant Yellow).
  - MGMT needs `CAP_NET_ADMIN`, which the Home Assistant OS core container has.
- **Queue:** one command is on air at a time, alone for its full duration (default 3 s). If others wait, they take turns in slots of 0.3 s, least air time first, until each had its full duration; a new command so starts after 0.3 s at the latest instead of waiting for the ones before it. Commands reaching the same lights keep their order (e.g. bind, then group; effect, then brightness). A newer command for the same light replaces the older one, even while that is on air, so dragging a slider doesn't build a backlog.
- **All lights:** each entry has an *All lights* light entity. Like the BRMesh app, it sends one control command per light device type in the mesh (control type 3: `[3 | (n + 3) << 4] [type lo] [type hi] 00 [command]`, e.g. `43 2a a8 00 00` = all RGBCW off) instead of one per light, and drops unsent commands for single lights. With no known lights it falls back to mesh address 0, which lights follow for "on" but not "off". The single light entities take over its state. Details: [docs/BRMESH_APP_NOTES.md](docs/BRMESH_APP_NOTES.md).
- **Pairing window:** discovery broadcasts aren't authenticated, so unknown lights are only added, and auto-bind only acts (for known lights too, as anyone can announce their DID), within 600 s of a scan (`PAIRING_WINDOW`), up to the 239 mesh addresses. Otherwise anyone in range could add devices at any time and, with auto-bind on, read the phone key from the bind sent to a made-up or imitated light (it is encrypted with the device key that light announced). A bind started with a **Bind** button isn't limited. The protocol itself has no replay protection, and the phone key can be read from any control frame, so BRMesh lights can't be protected against someone nearby who listens.
- **Ambilight:** with a Philips TV chosen under **Configure → Ambilight**, `ambilight.py` reads `ambilight/processed` (else `measured`) through the `philips_js` config entry's API object four times a second while a light follows and the TV is on. Vivid pixels count more for the hue; the brightness is the mean. By position, pixels are weighted by their distance to the light (Gaussian, 0.45 on a screen 2 wide; pixels are numbered clockwise as the viewer sees them). The result is smoothed (time constant 0 / 0.35 / 1.2 s for fast / balanced / calm; gentle uses 0.5 s and moves at most 30 % of the range per second, measured in perceived light output) and sent as a normal colour command, only if visibly different, to as few targets as possible (all lights, whole groups, single lights). Lights that start following get the whole picture's colour in one command first if their own ones take several, so they come on together. The next frame is read once all updates were on air, so no light skips a step. An update is on air for 0.15 s (down to 0.06 s with several colours at once, 0.1 s through an ESP32) at a 20 ms interval; once the colour stands still it is sent again for 0.6 s, then every 15 s. In the queue, updates alternate with other commands, and they aren't logged one by one. 5 s after the TV stops showing a picture, lights get their own colour back.
- **Storage:** discovered/added devices and their mesh addresses are saved in HA storage and survive restarts.
- **Several meshes:** every config entry is one mesh with its own phone key (a second entry with a key already in use is refused). Entries may share an adapter and ESP32 transmitters; one lock across all entries keeps a single command on air at a time. Heartbeats carry a checksum over data encrypted with the phone key, so each entry only accepts its own lights' heartbeats. Discovery broadcasts don't reveal the mesh, so a light no entry knows is adopted by the entry that sent the most recent scan within the last 120 s (`SCAN_ADOPT_WINDOW`), otherwise by the first entry with auto-bind on, or by the first entry if none has it on; a light known to one entry is ignored by the others, and adding it manually to a second entry is refused. Bluetooth discovery only offers the first entry; further meshes are added with **Add entry**.

**Requirements**

- Home Assistant 2024.8 or newer on Linux (Home Assistant OS, Supervised, or Docker with `NET_ADMIN` and `/run/dbus` mounted).
- A **local** Bluetooth adapter that supports LE advertising (Bluetooth 4.0+). Bluetooth proxies can receive but cannot send commands.

**Entities**

| Entity | Purpose |
|--------|---------|
| `button.<hub>_scan_for_devices` | Broadcasts the scan command |
| `button.<hub>_bind_all_devices` | Presses every light's Bind button: binds each to its new mesh address if one is chosen, otherwise to its current one |
| `number.brmesh_<name>_mesh_address` | Mesh address (1-239; the app uses 240-255 for groups and scenes) for the light's next bind. Changing it sends nothing; Bind applies it. Several lights may share an address and then follow the same commands; their heartbeats can't be told apart, so they also share availability |
| `button.brmesh_<name>_bind` | Binds just this light, to the chosen new mesh address if any. The light keeps its current address until a heartbeat from the new one confirms the bind; until then the bind is resent whenever the light announces itself |
| `sensor.brmesh_<name>_bound_mesh_address` | Read-only: the mesh address commands go to. Changes only through Mesh address + Bind and a confirming heartbeat from the new address (or auto-bind of a new light). Attributes: `pending_address` (chosen, not yet confirmed) and `waiting_for_heartbeat` (bind sent). Heartbeats carry no DID, so a heartbeat from the new address confirms every light with a bind sent there, including when another light already uses it |
| `switch.<hub>_auto_bind_discovered_lights` | When on, lights found by a scan are bound automatically (off by default, saved) |
| `light.brmesh_<name>` | One per light; assumed state, restored after restart |
| `light.<group name>` | One per group from **Configure → Groups**, on the group's own device (`<entry>_group_<id>`, model "Light group", under the hub; lights in the group hang under it, the rest under the hub). The Groups menu lists one entry per group plus "+ New group": control type 3 with the group id, one command per light type of its members; attributes `group_id`, `lights`. Members take over its state. The group form's **Area** sets the group device's area and warns once if selected lights are in the same area |

**Setup**

1. Copy `custom_components/fastcon` to `/config/custom_components/` (or add the repository to HACS as a custom integration) and restart HA.
2. **Settings → Devices & Services → Add Integration → BRMesh / Fastcon**. Pick the adapter and enter the phone key.
3. Press **Scan for devices**. Discovered lights appear automatically.
4. Press **Bind all devices** so each light learns its mesh address and the phone key.
5. Lights already set up in ESPHome can be added via the integration's **Configure → Add a light manually** with the same device ID, type, key and mesh address.

**Protocol notes (from the Arduino firmware)**

- Light commands are encrypted with the **phone key**, not the device key.
- Bind is command type 2 (not forwarded), encrypted with the device key, with data `DID(6) + mesh address + 0x01 + phone key(4)`.
- A light only accepts a bind while it is in discovery mode, which it enters after a **power cycle** (a scan request doesn't do it). Binds sent at other times are ignored and the light keeps its old address. The integration therefore keeps every manual bind (Bind, Bind all devices, mesh address change) pending and sends it again as soon as the light announces itself, i.e. after it was switched off and on. A heartbeat from the expected address completes it. Conversely, a known light that announces itself with a different address than Home Assistant has gets that address once a heartbeat decoded with the mesh's phone key comes from it within 15 minutes of the announcement; the announcement itself is unencrypted and could come from a light bound in another mesh.
- In discovery broadcasts the 6-byte DID is at payload bytes 4-9 (the last 2 bytes are the name), the type at 10-11 (little endian) and the key at 12-15.
- Colour temperature is not mapped yet; CCT lights get brightness only.

**Replacing the BRMesh app**

Lights set up in the BRMesh app already know the app's mesh key (its "phone key"). Entering that key in the integration lets Home Assistant take over without resetting the lights:

1. Find the app's key: while the app sends a command, watch with the debug tool (`tools/brmesh_debug.py`), which reads the key from the zero padding of the control frames. Without an ESP32, set the logger `custom_components.fastcon.broadcasts` to `info` and pass a logged `raw` frame to the tool's `decode <hex>`. The diagnostics download leaves out raw frames and keys so that it can be shared; logs at this level contain them, so don't publish those.
2. **Configure → Settings → Phone key**: enter the app's key.
3. Turn on **Auto-bind discovered lights** if Home Assistant should bind lights by itself, then press **Scan for devices**. Each light answers with a discovery broadcast and waits for a bind (discovery response). New lights keep the mesh address they report (header byte 2) if it's free. With auto-bind on, every light discovered within 10 minutes of a scan is bound right away (at most once a minute per light), and known lights are bound back to the address Home Assistant stores. With it off, nothing is bound until **Bind all devices** is pressed; a log entry notes lights whose reported address differs.
4. Stop using the app: opening it re-applies its own addresses. If that happens, a scan (with auto-bind on) or **Bind all devices** binds the lights back.

To hunt for heartbeats that never reach the normal path, set `custom_components.fastcon.broadcasts` to `debug`: the integration then also logs, from any address, every advertisement (other company IDs, service data) whose header decodes to type 3 as `possible heartbeat from ...` with the raw bytes. At `info` only the `0xFFF0` frames are logged (those are logged regardless of source address).

Heartbeats are accepted from any sender address, as the BRMesh app does (its `BLEFastconHelper` has no address filter); discovery and auto-bind still only act on `11:22:...` and on a light's own address. The app names header types 0 scan, 1 discovery, 2 bind, 3 upload (heartbeat/status), 4 upload response, 5 control, 6 control response, 7 remote control, and also parses "new protocol" frames whose manufacturer data starts with `A5 5A` (22 bytes). Their layout isn't known yet; they show up in the diagnostics as `new protocol`. The app also broadcasts the phone's clock to all lights roughly once a minute: control type 9 to mesh address 0 with 7 bytes year-2000, month, day, weekday (0 = Sunday), hour, minute, second in local time; the diagnostics show it as `time sync: ...`. The integration doesn't send it. The diagnostics also report `received_broadcasts` (count of `0xFFF0` frames since `listening_since`), to tell missing reception apart from frames that don't decode.

With the app's key, heartbeats decode (header type 3, data subtype 4) and drive availability: the integration learns each light's heartbeat interval and marks it unavailable after 4 missed heartbeats (at least 5 minutes). The learned interval is stored, so a light that is off when Home Assistant starts also goes unavailable, counted from the start. A light that never had an interval learned stays available, since its heartbeats may simply not reach Home Assistant.

**ESP32 transmitters (range extension)**

A Bluetooth proxy can only listen, so lights out of range of the Home Assistant host can't be reached through one. Instead, an ESP32 running the `brmesh_tx` ESPHome component (`components/brmesh_tx`, example config `brmesh-transmitter.yaml`) broadcasts the integration's packets:

- The device exposes the action `send_brmesh` (`payload`: the 24-byte packet as hex, `duration_ms`). Home Assistant names it `esphome.<device>_send_brmesh`.
- Under **Configure → Settings → ESP32 transmitters**, select one or more of these actions. Every command (light, scan, bind) is then sent through all of them at the same time, plus the local adapter unless **Also send from this Home Assistant adapter** is off.
- Any ESP32 works (legacy advertising, 31 bytes); the same device can also be a Bluetooth proxy, so it both hears the distant lights and sends to them.
- Sent entries in the diagnostics list the transmitters used under `via`.
- The adapter and the transmitters hear each other's packets. These show up in the diagnostics with `direction: echo`; only packets from `11:22:...` come from the lights.

### 7.4 Device Identification

Each device has a unique identifier:
```
{NAME}-{DID}-{TYPE}-{KEY}
```

Example: `52F2-EC0BF10A52F2-A8A1-5E367BC4`

---

## 8. Configuration Reference

### 8.1 ESPHome YAML Configuration

```yaml
# WiFi configuration
wifi:
  ssid: !secret wifi_ssid
  password: !secret wifi_password
  ap:
    ssid: "fastcon-esp32 Fallback"
    password: !secret ap_password

# Logging
logger:
  level: DEBUG

# Home Assistant API
api:
  encryption:
    key: !secret api_encryption_key

# OTA updates (ESPHome 2024.6+ format)
ota:
  - platform: esphome
    password: !secret ota_password

# Web server
web_server:
  port: 80

# Fastcon component
fastcon:
  id: fastcon_hub
  phone_key: "A1A2A3A4"
  auto_discover: true

# Lights
light:
  - platform: fastcon
    name: "Living Room Light"
    fastcon_id: fastcon_hub
    device_id: "EC0BF10A52F2"
    device_type: "A8A1"
    device_key: "5E367BC4"
    mesh_address: 1

# Buttons
button:
  - platform: template
    name: "Scan for Devices"
    icon: "mdi:magnify-scan"
    on_press:
      - fastcon.scan:
          id: fastcon_hub

  - platform: template
    name: "Bind All Devices"
    icon: "mdi:link-variant"
    on_press:
      - fastcon.bind_all:
          id: fastcon_hub
```

### 8.2 Secrets Template

Only the ESPHome version reads secrets. The HA Bluetooth integration (§7.3) is configured in the Home Assistant UI and needs no secrets file.

Where the file lives:

| ESPHome install | Secrets file |
|-----------------|--------------|
| Home Assistant ESPHome add-on | `/config/esphome/secrets.yaml`, shared by all devices. Edit it with the **Secrets** button in the add-on dashboard. |
| Standalone ESPHome | `secrets.yaml` next to the board YAML (copy `secrets.yaml.template`) |

All five keys below are used by every board YAML. To skip the secrets file, replace each `!secret` with the actual value. Removing the `api: encryption:` and `ota:` password lines leaves only the WiFi values.

```yaml
# WiFi credentials
wifi_ssid: "Your_WiFi_SSID"
wifi_password: "your_wifi_password"

# Fallback Access Point password
ap_password: "fallback_ap_password"

# Home Assistant API encryption key
api_encryption_key: "your_api_encryption_key_here"

# OTA update password
ota_password: "your_ota_password"
```

### 8.3 Arduino Compile-Time Configuration

| Parameter | Default Value | Description |
|-----------|---------------|-------------|
| MQTT_BROKER_ADDR | 192.168.1.111 | MQTT broker IP address |
| MQTT_BROKER_USER | "homeassistant" | MQTT username |
| MQTT_BROKER_PASS | (configured) | MQTT password |
| WIFI_SSID | (configured) | WiFi network name |
| WIFI_PASS | (configured) | WiFi password |
| DEFAULT_PHONE_KEY | 0xA1,0xA2,0xA3,0xA4 | BLE device encryption key |
| PRG_PIN | (board-specific) | Physical button GPIO |

---

## 9. Command Reference

### 9.1 Light Commands

| Command | Payload | Description |
|---------|---------|-------------|
| Turn On | `128 \| (brightness & 127)` | Turn on with brightness (0-255) |
| Turn Off | `0` | Turn off |
| Brightness | `brightness & 127` | Set brightness only |
| RGB Color | 6 bytes | RGB + brightness with normalization |
| White | 6 bytes | White channel control |

### 9.2 RGB Command Format

```
Byte 0: 128 (on) | brightness & 127
Byte 1: blue * normalization
Byte 2: red * normalization
Byte 3: green * normalization
Byte 4: 0
Byte 5: 0
```

### 9.3 White Command Format

```
Byte 0: 128 (on) | 127 (max brightness)
Byte 1: 0
Byte 2: 0
Byte 3: 0
Byte 4: whiteness
Byte 5: whiteness
```

### 9.4 Command Types

| Command Type | Value | Description |
|--------------|-------|-------------|
| Scan | 0 | Start device discovery |
| Single Control | 5 | Control a single device |
| Bind | 5 | Bind device to mesh address |

---

## 10. User Guide

### 10.1 Prerequisites

This guide covers the ESPHome version. For the HA Bluetooth integration, which needs no ESP32, ESPHome, USB flashing or secrets file, follow the setup steps in §7.3 instead.

Before you begin, ensure you have:

- **ESPHome** installed (via Home Assistant Add-on or standalone)
- **ESP32 board** with Bluetooth 5.0 (ESP32-S3, -C3 or -C6, e.g. Heltec V3 or ESP32-C6 DevKitC-1)
- **BRMesh/Fastcon lights** on your network
- **USB cable** for initial flashing
- **Home Assistant** instance (for full functionality)

### 10.2 Installation

#### Step 1: Copy Project Files

Copy the entire `fastConLight` directory to your ESPHome config location:

```bash
# If using Home Assistant Add-on
cp -r components /config/esphome/
cp fastcon-*.yaml /config/esphome/

# If using standalone ESPHome
cp -r components ~/esphome/
cp fastcon-*.yaml ~/esphome/
```

#### Step 2: Add Secrets

**Home Assistant ESPHome add-on:** open the ESPHome dashboard, click **Secrets** (top right) and add the keys below to the existing `/config/esphome/secrets.yaml`. Don't copy `secrets.yaml.template`; the add-on has its own file.

**Standalone ESPHome:**

```bash
cp secrets.yaml.template secrets.yaml
nano secrets.yaml  # or use your preferred editor
```

Keys every board YAML needs:

```yaml
wifi_ssid: "YourWiFiSSID"
wifi_password: "your_wifi_password"
ap_password: "fallback_password"
api_encryption_key: "32-byte base64 key"   # generate at https://esphome.io/components/api.html
ota_password: "ota_update_password"
```

See §8.2 for running without a secrets file.

#### Step 3: Choose Your Board Configuration

Select the YAML file matching your ESP32 board:

- **ESP32-C6 DevKitC-1**: `fastcon-esp32c6.yaml`
- **Heltec WiFi LoRa 32 V3**: `fastcon-heltec.yaml`
- **Other Bluetooth 5.0 ESP32 (S3/C3)**: `fastcon-esp32.yaml`, with the `board` changed to match. The original ESP32 is not supported (§3.1).

#### Step 4: Initial Flash

Connect your ESP32 via USB and flash:

```bash
# Using ESPHome command line
esphome run fastcon-esp32.yaml

# Or compile and upload separately
esphome compile fastcon-esp32.yaml
esphome upload fastcon-esp32.yaml
```

### 10.3 Discovering Devices

1. Open Home Assistant
2. The ESP32 device should auto-discover in **Settings → Devices & Services**
3. Click **CONFIGURE** and enter your API encryption key
4. Press the **"Scan for Devices"** button in Home Assistant
5. Watch the ESPHome logs for discovered devices

```
[I][fastcon.component:123]: Discovered device: 52F2-EC0BF10A52F2-A8A1-5E367BC4
[W][fastcon.component:145]: Auto-discovery found device - add to YAML config:
[W][fastcon.component:146]:   - platform: fastcon
[W][fastcon.component:147]:     name: "52F2"
[W][fastcon.component:148]:     device_id: "EC0BF10A52F2"
[W][fastcon.component:149]:     device_type: "A8A1"
[W][fastcon.component:150]:     device_key: "5E367BC4"
```

### 10.4 Adding Lights to Configuration

Copy the discovered device information to your YAML file:

```yaml
light:
  - platform: fastcon
    name: "Living Room Light"
    fastcon_id: fastcon_hub
    device_id: "EC0BF10A52F2"      # From discovery log
    device_type: "A8A1"             # From discovery log
    device_key: "5E367BC4"          # From discovery log
    mesh_address: 1                 # Assign unique address 0-255
```

### 10.5 Binding Devices

Binding assigns mesh addresses to lights. Press **"Bind All Devices"** in Home Assistant, or use the physical button (long press ≥1 second).

### 10.6 Controlling Lights

Lights appear in Home Assistant as standard light entities with full support for:

- ✅ On/Off
- ✅ Brightness (0-100%)
- ✅ RGB Color (for RGB lights)
- ✅ White Channel (for RGBW/RGBCW lights)
- ✅ Color Temperature (for CCT/RGBCW lights)

### 10.7 Example Automation

```yaml
automation:
  - alias: "Sunset Lighting"
    trigger:
      - platform: sun
        event: sunset
    action:
      - service: light.turn_on
        target:
          entity_id: light.living_room_light
        data:
          brightness_pct: 70
          rgb_color: [255, 147, 41]  # Warm orange
```

### 10.8 Physical Button Control

| Action | Duration | Function |
|--------|----------|----------|
| Short press | < 1 second | Trigger network scan |
| Long press | ≥ 1 second | Bind all devices |

### 10.9 Troubleshooting

#### Device Not Discovered

**Problem:** Lights not appearing in discovery logs

**Solutions:**
1. Check phone key is correct
2. Ensure lights are powered on and in range
3. Verify BLE address filter (should start with `0x11:0x22`)
4. Check logs for BLE scan errors
5. Try manual scan button press

```bash
# Check logs
esphome logs fastcon-esp32.yaml
```

#### Lights Not Responding

**Problem:** Lights don't respond to commands

**Solutions:**
1. Verify mesh address is set correctly
2. Check device key matches discovery
3. Ensure device is bound (press "Bind All")
4. Verify BLE advertising is working
5. Check WiFi/Home Assistant connection

#### Home Assistant Integration Issues

**Problem:** Device not appearing in Home Assistant

**Solutions:**
1. Check API encryption key matches
2. Verify Home Assistant can reach ESP32 IP
3. Check firewall settings (port 6053)
4. Try manual integration:
   - Go to **Settings → Devices & Services**
   - Click **+ ADD INTEGRATION**
   - Search for **ESPHome**
   - Enter ESP32 IP address

#### Compilation Errors

**Problem:** ESPHome fails to compile

**Solutions:**
1. Verify component files are in correct location
2. Check board configuration matches your hardware
3. Update ESPHome to latest version
4. Check logs for specific errors:

```bash
esphome compile fastcon-esp32.yaml --verbose
```

### 10.10 Best Practices

#### Security

1. **Use strong passwords** for OTA and AP
2. **Enable API encryption** (automatically generated)
3. **Keep firmware updated** for security patches
4. **Change default phone key** if possible
5. **Hide secrets.yaml** from version control

#### Reliability

1. **Assign static IP** to ESP32 in router
2. **Use quality power supply** (5V 2A minimum)
3. **Keep firmware updated**
4. **Monitor WiFi signal strength**
5. **Test after power outages**

#### Organization

1. **Use meaningful names** for devices
2. **Group lights by zone** using mesh addresses
3. **Document custom configurations**
4. **Use substitutions** for repeated values
5. **Comment complex automations**

---

## 11. Known Limitations

### 11.1 Current Limitations

- **L-001:** No TLS support for MQTT (Arduino version, unencrypted communication)
- **L-002:** WiFi credentials hardcoded at compile time (Arduino version)
- **L-003:** No web interface implementation (Arduino version)
- **L-004:** Maximum address selector range: 0-6 (Arduino version)
- **L-005:** No persistent storage of device bindings (lost on reboot)
- **L-006:** Single MQTT broker support (no failover)
- **L-007:** Dynamic device creation requires manual YAML addition (ESPHome limitation)
- **L-008:** Single phone key globally (can be overridden per device)
- **L-009:** Lights must be defined in YAML (cannot add via HA UI)

### 11.2 Platform Limitations

- **L-010:** ESP32 firmware requires Bluetooth 5.0 extended advertising (ESP32-S3/C3/C6/H2)
- **L-011:** Original ESP32 boards (T-Beam, ESP32-POE) are not supported by the ESP32 firmware; use the HA Bluetooth option instead
- **L-016:** HA Bluetooth option needs Linux, `CAP_NET_ADMIN` and a local adapter; it cannot send through Bluetooth proxies
- **L-017:** HA Bluetooth option has one command on air at a time (several take turns, each default 3 s in total)
- **L-012:** Custom partition table required for ESP32-C6

### 11.3 Protocol Limitations

- **L-013:** Lights don't report their on/off/brightness state. They relay every command with the forward bit set (from address `11:22:33:44:55:66`, as a whitened 24-byte frame) and send heartbeats encrypted with the mesh key, which only tell that a light is powered
- **L-014:** State reported in Home Assistant may not reflect actual light state
- **L-015:** Commands may be lost (~80% reliability without redundancy)

---

## 12. Testing

### 12.1 Compilation Testing

- ✅ Compiles without errors on ESP32
- ✅ Compiles without errors on ESP32-C6
- ✅ Compiles without errors on Heltec board
- ✅ No warnings with pedantic flags

### 12.2 Runtime Testing (Requires Hardware)

- ⏳ BLE scanning detects devices
- ⏳ Device parsing works correctly
- ⏳ Light on/off commands work
- ⏳ Brightness control works
- ⏳ RGB color control works
- ⏳ White channel control works
- ⏳ Binding process completes
- ⏳ Scan button triggers discovery
- ⏳ Physical button works (if configured)
- ⏳ Home Assistant integration works
- ⏳ OTA updates work

### 12.3 Integration Testing (Requires Hardware + HA)

- ⏳ Lights appear in Home Assistant
- ⏳ State changes reflect in HA
- ⏳ HA commands control lights
- ⏳ Automations trigger correctly
- ⏳ Multiple lights work simultaneously
- ⏳ Network reconnection recovery

### 12.4 HA Bluetooth Integration (Home Assistant Yellow, October 2026)

- ✅ Sending through MGMT without errors
- ✅ Lights discovered and added automatically
- ✅ Bind all devices
- ✅ Lights respond to commands from Home Assistant
- ✅ Brightness, RGB and white individually confirmed
- ✅ All 7 lights replace the BRMesh app: binding from Home Assistant sets both the mesh address and the phone key (heartbeats afterwards come from Home Assistant's addresses, encrypted with its key)
- ⚠️ Binds don't always arrive the first time for weak lights (about −85 to −90 dBm); pressing **Bind all devices** again fixed it
- ⏳ Behaviour after host reboot

Problems found and fixed on the way: BlueZ D-Bus rejects the 31-byte packet (`Invalid Parameters`); non-connectable advertising needs a random address the controller refuses while scanning (`Opcode 0x2005 failed: -16`); unread MGMT events filled the socket buffer (`ENOMEM`).

---

## Appendix A: Migration from Arduino to ESPHome

### What Changed

| Feature | Arduino Version | ESPHome Version |
|---------|----------------|-----------------|
| **Configuration** | Hardcoded in `main.cpp` | YAML file |
| **WiFi Setup** | Compile-time | YAML + Secrets |
| **MQTT** | Manual setup required | Native API (no MQTT needed) |
| **OTA Updates** | Manual implementation | Built-in |
| **Logging** | Serial only | Serial + Network + HA |
| **Web UI** | Not included | Built-in |
| **Home Assistant** | MQTT discovery | Native integration |

### Migration Steps

1. **Note your current devices**: Document device IDs, keys, and types from logs
2. **Flash ESPHome**: Upload one of the ESPHome configs
3. **Add devices to YAML**: Copy device info from old logs or re-scan
4. **Test functionality**: Verify all lights work
5. **Update Home Assistant**: Remove old MQTT devices, add ESPHome entities

---

## Appendix B: Obtaining the Phone Key

The `phone_key` is a 4-byte encryption key used by your BRMesh app. To find it:

1. **If you know it**: Use the key from your BRMesh app (hex format)
2. **Default key**: Try `A1A2A3A4` (often works for testing)
3. **Extract from app**: Use ADB logcat on Android to capture it:
   ```bash
   adb logcat | grep -i "key\|encrypt"
   ```

Example output:
```
11-27 21:25:23.309  7827  7827 I jyq_helper: getPayloadWithInnerRetry---> payload:22035b000000000000000000,  key: 31323334
```

The key `31323334` in hex means you'll input `{ 0x31, 0x32, 0x33, 0x34 }` or `"31323334"` in YAML.

---

## Appendix C: Resource Usage

### ESPHome Version

- **Flash:** ~800KB (component code + ESPHome core)
- **RAM:** ~200KB (BLE + WiFi + component)
- **CPU:** <5% average (periodic BLE scanning)

### BLE Communication

- **Scan Interval:** Continuous (60s restart safety)
- **Command Duration:** 3 seconds per command
- **Range:** ~10-30 meters (typical BLE range)

### Network Traffic

- **API:** Minimal (state updates only)
- **Logging:** Configurable (disable for production)
- **OTA:** Only during updates

---

## Appendix D: References

### External Documentation

- Home Assistant MQTT Discovery: https://www.home-assistant.io/integrations/mqtt/
- ESP32 BLE Documentation: https://docs.espressif.com/projects/esp-idf/en/latest/esp32/api-reference/bluetooth/
- PlatformIO Documentation: https://platformio.org/
- ESPHome Documentation: https://esphome.io/

### Internal Documentation

- `README.md` - Project overview
- `README-ESPHOME.md` - ESPHome setup guide
- `FUNCTIONAL_SPECIFICATION.md` - Original functional specification
- `MIGRATION-SUMMARY.md` - Migration details
- `src/README.md` - Original Arduino documentation

---

**Document Status:** Active  
**Component Version:** 2.0.0  
**Compatible ESPHome:** 2023.12.0+