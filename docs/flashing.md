<!-- SPDX-FileCopyrightText: 2026 Open Micro Contributors -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Firmware, flashing, and recovery

Open Micro uses pinned ZMK application firmware and Adafruit nRF52 Bootloader 0.11.0. A blank E73 module needs one initial SWD flash. Routine application updates use the USB-only `OPENMICRO` UF2 volume.

## Release images

A versioned release contains:

- `open-micro-bootloader-0.11.0.hex`: MBR/SoftDevice/bootloader image for initial SWD and hard recovery;
- `open-micro-bootloader-0.11.0.uf2`: bootloader build artifact for controlled update/recovery workflows;
- `open-micro-zmk.hex`: application image for a debugger;
- `open-micro-zmk.uf2`: normal application update image;
- `versions.lock`: exact ZMK, bootloader, nrfx, TinyCrypt, TinyUSB, and UF2 revisions.

Verify every file against the release manifest before flashing. Do not use firmware built for a Feather or another nRF52840 board: the Open Micro image sets E73 `VDDH`/`REGOUT0`, pin assignments, USB identity, and board-specific recovery behavior.

## Initial SWD flash

Required equipment: a 3.3 V-compatible SWD probe, Tag-Connect TC2030 cable, current-limited USB supply, and a disconnected battery.

1. Inspect for shorts and verify the probe pinout: `VDD`, `GND`, `SWDIO`, `SWCLK`, and `RESET` are exposed on J3. Never drive the target from a 5 V debug reference.
2. Leave the battery disconnected. Set the bench/USB current limit conservatively and power the board through USB-C.
3. Connect the probe using the target's measured VDD as its reference. Confirm ground before signal pins.
4. Erase the nRF52840, program `open-micro-bootloader-0.11.0.hex`, and verify every programmed region with the probe vendor's nRF52840 procedure. For pyOCD, the equivalent operation is:

   ```sh
   pyocd flash --target nrf52840 --erase chip --verify open-micro-bootloader-0.11.0.hex
   ```

5. Reset. The board must enumerate as the `OPENMICRO` UF2 volume with board ID `OPENMICRO-nRF52840-v0.1`.
6. Copy `open-micro-zmk.uf2` to that volume. Wait for the volume to unmount and the device to restart; never disconnect power during the copy.
7. Confirm USB keyboard and vendor HID enumeration before connecting the LiPo.

If the UF2 volume does not appear, disconnect, inspect SWD voltage and reset, verify the HEX hash, and reflash. Do not repeatedly power a board with abnormal current draw.

## Routine UF2 update

Any of these USB-powered paths enters the bootloader:

- double-tap the underside reset switch through the reset pinhole;
- run `open-microctl bootloader` while `open-microd` owns a USB connection;
- use a probe to assert reset/recovery if application firmware is damaged.

`ENTER_BOOTLOADER` is intentionally rejected over BLE and when battery-only. Once `OPENMICRO` mounts, copy only the Open Micro application UF2 and wait for automatic restart.

## Build the ZMK application from source

Python 3.12 and Zephyr's documented host dependencies are required. From a clean checkout/source package:

```sh
python3.12 -m venv .venv-zephyr
.venv-zephyr/bin/pip install west
.venv-zephyr/bin/west init -l firmware
.venv-zephyr/bin/west update
.venv-zephyr/bin/west zephyr-export
.venv-zephyr/bin/pip install -r zephyr/scripts/requirements.txt

.venv-zephyr/bin/west build -p always \
  -d build/firmware \
  -s firmware/zmk/app \
  -b open_micro_nrf52840 \
  -- \
  -DBOARD_ROOT="$PWD/firmware" \
  -DSHIELD=open_micro \
  -DZMK_CONFIG="$PWD/firmware/config" \
  -DZMK_EXTRA_MODULES="$PWD/firmware/modules/open_micro"
```

Expected images are `build/firmware/zephyr/zmk.uf2` and `zmk.hex`. Run `python3 firmware/check.py` and the Open Micro Twister suite before distributing an image. `firmware/versions.lock` and `firmware/west.yml` are authoritative; do not build against an unpinned ZMK checkout.

## Build the bootloader from source

The source is pinned to Adafruit nRF52 Bootloader tag 0.11.0. The board configuration is `firmware/bootloader-config/open_micro_nrf52840`; it specifies nRF52840, S140 6.1.1, `VDDH`, 3.3 V `REGOUT0`, USB-only DFU, double-tap reset, VID/PID `0x1209:0x4D50`, and UF2 family `0xADA52840`.

Use the upstream 0.11.0 prerequisites and build the board through its CMake/Ninja target:

```sh
cmake -S firmware/bootloader -B build/bootloader-open-micro -G Ninja \
  -DBOARD=../../../bootloader-config/open_micro_nrf52840
cmake --build build/bootloader-open-micro
```

Distribute the verified `bootloader_mbr.hex` and `bootloader_mbr.uf2`, not the 256 MiB sparse `.bin` file.

## Pairing and configuration

- Pair through the operating system Bluetooth UI; the CLI does not bypass platform pairing.
- Hold touch to access the fixed configuration layer.
- Agent keys 1–5 select BLE profiles 0–4; agent key 6 toggles USB/BLE output.
- Command keys 1/2 lower/raise local brightness; command 3 advances the local effect; command 4 invokes Studio unlock; microphone clears the selected bond after its confirmation hold; command 6 returns to layer 0.
- Hold the encoder press for five seconds during power-up to clear all BLE bonds when normal profile recovery is unavailable. A normal short press is consumer mute when no host subscribes.
- ZMK Studio may remap the twelve MX bindings and local lighting profile. Host LED leases are volatile and are never stored.
- Application packets use device protocol 1.1 and report sixteen controls. Hosts and firmware reject incompatible protocol majors rather than attempting a compatibility shim.

## Recovery invariants

- A transport switch, disconnect, reset, or TTL expiry clears host leases.
- USB starts in the charger's 100 mA mode; firmware may select 500 mA only after configuration.
- LEDs remain disabled until firmware establishes the applicable power/current budget.
- The bootloader is USB-only; BLE DFU is disabled.
- After any SWD recovery, rerun USB, BLE, charger, sleep/wake, and lease-expiry qualification rather than assuming a successful flash proves the board.
