#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Open Micro Contributors
# SPDX-License-Identifier: Apache-2.0
"""Verify pinned revisions, GPIO contract, and generated firmware bindings."""
from pathlib import Path
import json
import re

ROOT = Path(__file__).resolve().parents[1]
FIRMWARE = ROOT / "firmware"
manifest = json.loads((ROOT / "protocol/open-micro-protocol.json").read_text())
electronics = json.loads((ROOT / "hardware/electronics.json").read_text())
west = (FIRMWARE / "west.yml").read_text()
locks = (FIRMWARE / "versions.lock").read_text()
overlay = (FIRMWARE / "boards/shields/open_micro/open_micro.overlay").read_text()
board = (FIRMWARE / "boards/arm/open_micro_nrf52840/open_micro_nrf52840.dts").read_text()
revision = (FIRMWARE / "boards/arm/open_micro_nrf52840/revision.cmake").read_text()
config = (FIRMWARE / "config/open_micro.conf").read_text()
service = (FIRMWARE / "modules/open_micro/src/open_micro_service.c").read_text()
transport = (FIRMWARE / "modules/open_micro/src/open_micro_transport.c").read_text()
power = (FIRMWARE / "modules/open_micro/src/open_micro_power.c").read_text()
header = (FIRMWARE / "modules/open_micro/include/open_micro_protocol.h").read_text()
boot_header = (FIRMWARE / "bootloader-config/open_micro_nrf52840/board.h").read_text()
controls = (FIRMWARE / "modules/open_micro/src/open_micro_controls.c").read_text()
controls_binding = (FIRMWARE / "modules/open_micro/dts/bindings/open-micro,controls.yaml").read_text()
keymap = (FIRMWARE / "config/open_micro.keymap").read_text()


def require(value: bool, message: str) -> None:
    if not value:
        raise SystemExit(message)


def gpio_fragment(pin: str) -> str:
    port, number = pin.split("/", 1)[0].removeprefix("P").split(".")
    return f"<&gpio{port} {int(number)} "


for key in (
    "ZMK_REVISION",
    "ADAFRUIT_NRF52_BOOTLOADER_REVISION",
    "ADAFRUIT_NRF52_BOOTLOADER_NRFX_REVISION",
    "ADAFRUIT_NRF52_BOOTLOADER_TINYCRYPT_REVISION",
    "ADAFRUIT_NRF52_BOOTLOADER_TINYUSB_REVISION",
    "ADAFRUIT_NRF52_BOOTLOADER_UF2_REVISION",
):
    match = re.search(rf"^{key}=([0-9a-f]{{40}})$", locks, re.M)
    require(match is not None, f"{key} is not locked to a full revision")
    if key in {"ZMK_REVISION", "ADAFRUIT_NRF52_BOOTLOADER_REVISION"}:
        require(match.group(1) in west, f"{key} differs between versions.lock and west.yml")

require('model = "Open Micro E73 nRF52840";' in board, "E73 board identity is not locked")
require("DEFAULT_REVISION 0.1.0" in revision and "VALID_REVISIONS 0.1.0" in revision,
        "first-article board revision is not locked")
require("partition@26000" in board and "<0x00026000 0x000c6000>" in board,
        "application is not aligned to the pinned S140/UF2 layout")
require("partition@ec000" in board and "partition@f4000" in board,
        "settings or bootloader flash partition differs")

for pin in electronics["gpio"]["mx"]:
    require(gpio_fragment(pin) in overlay, f"MX pin {pin} missing from direct scan")
require("joystick" not in json.dumps(electronics).lower(), "obsolete joystick remains in electronics manifest")
require("joystick" not in overlay.lower() and "joystick" not in controls_binding.lower(),
        "obsolete joystick remains in control device tree")
for pin in electronics["gpio"]["encoder"]:
    require(gpio_fragment(pin) in overlay, f"encoder pin {pin} missing")
require(gpio_fragment(electronics["gpio"]["touch"]) in overlay, "touch pin differs")
require("NRF_PSEL(SPIM_MOSI, 1, 2)" in
        (FIRMWARE / "boards/arm/open_micro_nrf52840/open_micro_nrf52840-pinctrl.dtsi").read_text(),
        "RGB data pin differs")
for name in ("led_enable", "charger_mode0", "charger_mode1", "charger_status"):
    require(gpio_fragment(electronics["gpio"][name]) in board, f"{name} pin differs")
require('io-channels = <&adc 0>;' in board and "power-gpios" not in board,
        "always-connected P0.02/AIN0 battery divider differs")
require("CONFIG_NFCT_PINS_AS_GPIOS=y" in config, "NFC pins are not reclaimed")
require('hold-to-clear-ms = <5000>;' in overlay, "encoder boot bond-clear hold differs")
require(".boot_clear = true" in controls and "zmk_ble_clear_all_bonds()" in controls,
        "encoder power-up bond clearing is missing")
require("C_VOL_DN" in controls and "C_VOL_UP" in controls and "C_MUTE" in controls,
        "encoder consumer-volume fallback differs")
require(keymap.count("sensor-bindings = <&inc_dec_kp C_VOL_UP C_VOL_DN>;") == 4,
        "encoder volume sensor binding must exist on all keymap layers")
require("C_PLAY_PAUSE" not in controls and "JOYSTICK" not in controls,
        "obsolete encoder or joystick fallback remains")

packet_size = manifest["protocol"]["packet_size"]
require(manifest["protocol"]["major"] == 1 and manifest["protocol"]["minor"] == 1,
        "firmware requires protocol 1.1")
require([item["id"] for item in manifest["controls"]] == list(range(16)),
        "firmware controls must be exactly IDs 0 through 15")
require(f"#define OM_PACKET_SIZE {packet_size}u" in header, "generated packet size differs")
require(f"uint8_t payload[{manifest['protocol']['max_payload']}]" in header,
        "generated packet payload differs")
require(len(re.findall(r"^    OM_CONTROL_[A-Z0-9_]+ = \d+,$", header, re.M)) ==
        len(manifest["controls"]), "generated control constants differ")
require(f"#define OM_USB_REPORT_ID {manifest['identity']['usb_report_id']}u" in header,
        "generated report ID differs")
require("OM_PACKET_SIZE" in transport and "OM_USB_REPORT_ID" in transport,
        "USB/BLE transport is not using generated packet constants")
require("BT_GATT_PERM_WRITE_ENCRYPT" in transport and "bt_foreach_bond" in transport,
        "BLE service does not enforce encrypted bonded access")
require("BT_GATT_PERM_WRITE_AUTHEN" not in transport,
        "BLE service incorrectly requires unavailable MITM authentication")
require(re.search(r"0x06, 0x60, 0xFF.*0x09, 0x61.*OM_USB_REPORT_ID", transport, re.S)
        is not None, "vendor HID descriptor differs")

require("settings_save" not in service, "host protocol must never persist leases")
require("OM_DISCONNECT_LEASE" in service and "om_service_disconnect" in service,
        "volatile lease clearing is missing")
require("CONFIG_OPEN_MICRO_USB_CHARGING_LIMIT_MA" in service and
        "CONFIG_OPEN_MICRO_BATTERY_LIMIT_MA" in service, "RGB current policy is not configured")
require("sensor_channel_get" in power and "open_micro_publish_telemetry" in power,
        "battery voltage/percentage telemetry is missing")
require("zmk_pm_suspend_devices" in power and "sys_poweroff" in power,
        "deep-sleep implementation is missing")
require("UICR_REGOUT0_VOUT_3V3" in boot_header and
        'UF2_BOARD_ID "OPENMICRO-nRF52840-v0.1"' in boot_header,
        "bootloader E73 voltage or revision identity differs")

custom_sources = "\n".join(
    path.read_text() for path in (FIRMWARE / "modules/open_micro/src").glob("*.c")
)
require(re.search(r"\b(TODO|FIXME|placeholder|stub)\b", custom_sources, re.I) is None,
        "firmware source contains a placeholder marker")
require("__attribute__((weak))" not in custom_sources,
        "firmware contains a weak no-op platform fallback")
print("firmware static checks: ok")
