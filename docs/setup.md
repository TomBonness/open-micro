<!-- SPDX-FileCopyrightText: 2026 Open Micro Contributors -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Host, daemon, simulator, and OMP setup

`open-microd` is the only process that opens USB HID or BLE. Every CLI and integration talks to its private newline-delimited JSON socket.

## Build or install

A release includes native host binaries for the platform that produced that release envelope. To build from source with the pinned Rust toolchain:

```sh
cd host
cargo build --locked --release --workspace
```

Install `open-microd`, `open-microctl`, and `open-micro-sim` from `target/release` somewhere on `PATH`. Do not run the daemon as root.

Linux builds need the normal BlueZ/D-Bus and udev development packages for `btleplug`/HID access. Windows uses native HID and WinRT Bluetooth APIs. macOS uses IOKit/CoreBluetooth; Terminal (or the app hosting the daemon) must be allowed under **System Settings → Privacy & Security → Bluetooth** before BLE discovery can work.

## Start the daemon

```sh
open-microd                         # automatic USB preference, BLE fallback
open-microd --transport usb         # USB only
open-microd --transport ble         # BLE only
open-microd --transport sim         # simulator at 127.0.0.1:47950
```

The automatic mode checks USB first, falls back to BLE, reconnects from 250 ms up to 30 seconds with jitter, and resets its backoff after a stable minute. Normal platform pairing must already exist for BLE.

Default IPC endpoints:

| Platform | Endpoint |
| --- | --- |
| Linux | `$XDG_RUNTIME_DIR/open-micro.sock`, otherwise the platform temporary directory |
| macOS | `$TMPDIR/open-micro-$UID.sock` |
| Windows | `\\.\pipe\open-micro` |

On Unix the socket is mode `0600`. Override it consistently with `--socket PATH` or `OPEN_MICRO_SOCKET=PATH` for clients.

## Diagnose and control

```sh
open-microctl doctor
open-microctl list
open-microctl profile
open-microctl led set agent-1 --effect breathe --primary '#4D8DFF' --period 1400 --brightness 255 --ttl 15
open-microctl led release agent-1
open-microctl bootloader            # USB-powered physical device only
```

Effects are `off`, `solid`, `breathe`, `blink`, `pulse`, and `rainbow`. Colors must be `#RRGGBB`; animated periods are 100–60000 ms. The twelve key names and `touch` own LED IDs 0–12. The daemon refreshes its 15-second device leases every five seconds; a clean disconnect releases the client's slot immediately.

## Linux device access

Grant only the logged-in interactive group access to the provisional Open Micro HID identity. A typical udev rule is:

```udev
SUBSYSTEM=="hidraw", ATTRS{idVendor}=="1209", ATTRS{idProduct}=="4d50", TAG+="uaccess"
```

Reload rules with the distribution's documented procedure, reconnect the device, and verify access as the unprivileged user. The provisional PID must change before production distribution if it has not been assigned.

## Run the complete hardware-free path

Terminal 1:

```sh
open-micro-sim
```

Terminal 2:

```sh
open-microd --transport sim
```

Terminal 3:

```sh
bun integrations/generic/state-producer.ts --hold-ms 1000
```

This drives `idle → thinking → running → waiting → done → error` through the same IPC and device packet path used by hardware. Connect to `127.0.0.1:47951` and send a newline-terminated `{"type":"snapshot"}` to inspect current simulated LEDs and telemetry.

## Install the OMP extension

The adapter targets `@oh-my-pi/pi-coding-agent` 17.0.0. Install dependencies and verify it:

```sh
cd integrations/omp
bun install --frozen-lockfile
bun run check
bun test
```

For a one-off session, start OMP with the TypeScript entrypoint:

```sh
omp --extension "$PWD/integrations/omp/src/index.ts"
```

For auto-discovery, copy or link the complete `integrations/omp` package under `~/.omp/agent/extensions/open-micro/`; keep `src/index.ts`, its sibling modules, `package.json`, and installed dependencies together. OMP also accepts the package path in `~/.omp/agent/settings.json` under its `extensions` array.

The extension never blocks OMP when the daemon is absent. It logs the failure once, reconnects in the background, and leaves all agent operations usable.

### OMP hardware behavior

- session start: register and show idle dim white;
- agent start: blue breathe;
- tool execution: cyan pulse;
- approval wait: amber blink;
- successful agent end: green for four seconds, then idle;
- failed turn: red blink until the next agent start.

Press one of the six agent keys to select its registered session. Encoder counter-clockwise/clockwise moves that session's thinking level through `off`, `minimal`, `low`, `medium`, `high`, `xhigh`, and `max`, clamped at the ends. The OMP extension accepts no prompt-injection control or prompt configuration.

Copy `integrations/omp/omp.example.json` to `~/.config/open-micro/omp.json` only to configure optional named command-key lights. Values are exact checked-in color names or `false`; unknown fields or malformed values reject the file and use checked-in defaults.

## ZMK Studio and Bluetooth

Select a BLE profile on the touch-held configuration layer, then pair `Open Micro` in the operating system. Studio unlock is command key 4 on that layer. Use the official ZMK Studio UI to remap the twelve MX positions; touch and encoder recovery controls stay fixed. Hold encoder press for five seconds during power-up to clear all bonds when profile recovery is needed.
