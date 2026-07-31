<!-- SPDX-FileCopyrightText: 2026 Open Micro Contributors -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Open Micro integration SDK

Integrations should use the local daemon IPC. Only `open-microd` owns USB/BLE transport, reconnect, current limits, slot arbitration, and device leases. No OpenAI-private or proprietary Codex protocol is required.

The normative contracts are:

- `protocol/ipc.schema.json` — local newline-delimited JSON v1;
- `protocol/open-micro-protocol.json` — device packet IDs, fields, controls, effects, and limits;
- `integrations/generic/state-producer.ts` — runnable generic client;
- generated Rust and TypeScript validators under `host/` and `integrations/omp/src/generated/`.

## IPC transport and framing

Connect to the daemon's private endpoint:

- Linux: `$XDG_RUNTIME_DIR/open-micro.sock` when set;
- macOS: `$TMPDIR/open-micro-$UID.sock`;
- Windows: `\\.\pipe\open-micro`;
- override: `OPEN_MICRO_SOCKET` or matching daemon `--socket`.

Send one UTF-8 JSON object followed by `\n`. A line may not exceed 65536 bytes. Every object has `v: 1` and a `type`. Unknown fields, unknown versions, bad values, and malformed framing are errors; do not rely on permissive parsing.

## Register and publish agent state

```json
{"v":1,"type":"register","client_id":"example:review","label":"Review agent","kind":"agent"}
```

A successful response assigns an LED slot from 0–5, or `null` when all six visible slots are occupied by active clients:

```json
{"v":1,"type":"registered","client_id":"example:review","slot":0}
```

Publish state:

```json
{"v":1,"type":"agent_state","client_id":"example:review","state":"thinking","detail":"reviewing patch"}
```

Allowed states are `idle`, `thinking`, `running`, `waiting`, `done`, and `error`. Send a heartbeat at least every five seconds:

```json
{"v":1,"type":"heartbeat","client_id":"example:review"}
```

After 15 seconds without heartbeat or socket traffic, the daemon unregisters the client and releases its light. A clean shutdown sends:

```json
{"v":1,"type":"unregister","client_id":"example:review"}
```

Agent IDs use 1–128 characters matching `A-Z`, `a-z`, digits, `.`, `_`, `:`, or `-`. Labels are 1–128 characters and detail is at most 512 characters.

## Direct LED lease

Clients of kind `producer` or `cli` may set a specific LED control 0–12:

```json
{"v":1,"type":"set_led","control":0,"effect":"breathe","primary":"#4D8DFF","secondary":"#000000","period_ms":1400,"brightness":255,"ttl_seconds":15}
```

```json
{"v":1,"type":"release_led","control":0}
```

Effects:

| Effect | Period | Colors |
| --- | --- | --- |
| `off` | exactly 0 | ignored/black |
| `solid` | exactly 0 | primary |
| `breathe` | 100–60000 ms | black to primary |
| `blink` | 100–60000 ms | 50% primary/black |
| `pulse` | 100–60000 ms | primary to secondary |
| `rainbow` | 100–60000 ms | rotating hue |

Brightness and TTL are unsigned bytes. A TTL of zero means no retained lease; use a finite lease and refresh it for long-running state. Device disconnects do not extend the original expiry.

The device exposes thirteen logical LED channels even though the assembly contains twenty-one physical emitters. Eight hidden perimeter emitters mirror declared logical sources and are never independently host-addressable.

## Subscribe to physical controls

```json
{"v":1,"type":"subscribe_controls","client_id":"example:review","enabled":true}
```

The daemon emits:

```json
{"v":1,"type":"control_event","control":14,"event":"rotate","value":1,"selected_client_id":"example:review"}
```

Events are `press`, `release`, or `rotate`. Control IDs are canonical in `protocol/open-micro-protocol.json`: agent keys 0–5, command/touch controls 6–12, and encoder CCW/CW/press 13–15. A control above 15 is invalid at the device packet, daemon IPC, simulator, CLI, and integration boundaries.

Pressing an occupied agent key selects that client. With no selection, encoder events route to the most recently active client. Slot assignment is deterministic: evict the oldest idle/done client first, never evict thinking/running/waiting clients, and leave a new client unlit when all six are active. OMP uses encoder rotation for selected-session thinking level only; it exposes no hardware prompt-injection path.

## Device and arbitration notifications

```json
{"v":1,"type":"device_state","connected":true,"transport":"usb","battery_percent":83,"charging":true}
{"v":1,"type":"selected","client_id":"example:review","slot":0}
{"v":1,"type":"error","code":"invalid_led","message":"effect, period, or color is outside the protocol contract"}
```

`transport`, battery, selected client, and slot may be `null` where the schema permits. Treat error codes as machine-readable identifiers and the message as diagnostics.

## Minimal TypeScript client

The checked-in `integrations/generic/state-producer.ts` resolves the platform socket, registers, waits for the matching acknowledgement, maintains heartbeats, drives every state, unregisters, and handles daemon errors:

```sh
bun integrations/generic/state-producer.ts --hold-ms 1000
```

Copy its connection/framing pattern rather than opening HID or BLE from an integration.

## Raw device protocol

Use this only for firmware, daemon, or independent transport implementations. Each USB report/BLE characteristic value is exactly 20 bytes:

| Offset | Bytes | Meaning |
| --- | --- | --- |
| 0 | 1 | protocol major, currently `1` |
| 1 | 1 | message type |
| 2 | 1 | sequence number |
| 3 | 1 | payload length, 0–16 |
| 4 | 16 | payload, zero-filled after the declared length |

Multi-byte integers are little-endian. USB uses vendor usage page `0xFF60`, usage `0x61`, report ID `5`; BLE requires an encrypted bonded connection and exposes service `4f4d0001-7a52-4a4d-894d-4943524f0001`, write `...0002`, notify `...0003`, and info `...0004`. The minimum ATT MTU is 23.

Host-to-device message IDs are `GET_INFO=0x01`, `SET_LED=0x10`, `SET_ALL=0x11`, `RELEASE_LED=0x12`, and `ENTER_BOOTLOADER=0x30`. Device responses/events are `ACK=0x80`, `INFO=0x81`, `CONTROL_EVENT=0x82`, and `TELEMETRY=0x83`. `ENTER_BOOTLOADER` carries ASCII `OMUF` and is valid only over USB power.

Firmware returns a nonzero ACK for bad version, length, control, effect, value, or forbidden operation. An integration must not retry rejected data unchanged.

An INFO response must report protocol 1.1, sixteen controls, and thirteen logical LEDs. Hosts reject packets or BLE identities whose major is not 1 rather than attempting a compatibility shim.

## Compatibility rule

Device protocol major changes are breaking; protocol 1.1 retains major 1 and reports minor 1 through INFO. IPC remains newline-delimited JSON version 1. Minor device revisions may add capabilities but cannot reinterpret existing bytes. Generate constants and validators with `python3 protocol/generate.py`; `--check` proves checked-in consumers match the canonical manifests.
