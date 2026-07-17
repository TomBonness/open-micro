/* SPDX-FileCopyrightText: 2026 Open Micro Contributors
 * SPDX-License-Identifier: Apache-2.0
 */
#include "open_micro_service.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>

static bool booted;
void om_platform_enter_bootloader(void) { booted = true; }
void om_platform_apply_led_frame(const struct om_rgb frame[OM_LED_COUNT]) { (void)frame; }

static void packet(uint8_t type, uint8_t sequence, const uint8_t *payload, uint8_t length, uint8_t out[OM_PACKET_SIZE]) {
    memset(out, 0, OM_PACKET_SIZE); out[0] = 1; out[1] = type; out[2] = sequence; out[3] = length;
    if (length) memcpy(out + 4, payload, length);
}
static void set_led_payload(uint8_t payload[12], uint8_t control, uint8_t effect, uint8_t r, uint8_t g, uint8_t b, uint16_t period, uint8_t brightness, uint8_t ttl) {
    memset(payload, 0, 12); payload[0] = control; payload[1] = effect; payload[2] = r; payload[3] = g; payload[4] = b;
    payload[8] = period & 0xff; payload[9] = period >> 8; payload[10] = brightness; payload[11] = ttl;
}

int main(void) {
    struct om_service service; uint8_t input[OM_PACKET_SIZE], output[OM_PACKET_SIZE], payload[12]; struct om_rgb frame[OM_LED_COUNT];
    om_service_init(&service);

    packet(OM_MSG_GET_INFO, 7, NULL, 0, input);
    assert(om_handle_packet(&service, OM_TRANSPORT_USB, input, output) == OM_STATUS_OK);
    assert(output[1] == OM_MSG_INFO && output[2] == 7 && output[3] == 14 && output[12] == 21 && output[13] == 13);

    struct om_service host_service;
    om_service_init(&host_service);
    packet(OM_MSG_GET_INFO, 1, NULL, 0, input);
    assert(om_handle_packet(&host_service, OM_TRANSPORT_USB, input, output) == OM_STATUS_OK);
    assert(om_service_host_active(&host_service));
    om_service_set_time(&host_service, 14999);
    om_service_key_activity(&host_service, 0, true);
    assert(om_service_host_active(&host_service));
    om_service_set_time(&host_service, 15000);
    assert(!om_service_host_active(&host_service));

    input[0] = 2;
    assert(om_handle_packet(&service, OM_TRANSPORT_USB, input, output) == OM_STATUS_BAD_VERSION && output[5] == OM_STATUS_BAD_VERSION);
    packet(OM_MSG_SET_LED, 8, payload, 11, input);
    assert(om_handle_packet(&service, OM_TRANSPORT_USB, input, output) == OM_STATUS_BAD_LENGTH);

    set_led_payload(payload, 13, OM_EFFECT_SOLID, 255, 0, 0, 0, 255, 15);
    packet(OM_MSG_SET_LED, 9, payload, 12, input);
    assert(om_handle_packet(&service, OM_TRANSPORT_USB, input, output) == OM_STATUS_BAD_CONTROL);
    set_led_payload(payload, 0, 9, 255, 0, 0, 100, 255, 15);
    packet(OM_MSG_SET_LED, 10, payload, 12, input);
    assert(om_handle_packet(&service, OM_TRANSPORT_USB, input, output) == OM_STATUS_BAD_EFFECT);
    set_led_payload(payload, 0, OM_EFFECT_BREATHE, 255, 0, 0, 99, 255, 15);
    packet(OM_MSG_SET_LED, 11, payload, 12, input);
    assert(om_handle_packet(&service, OM_TRANSPORT_USB, input, output) == OM_STATUS_BAD_VALUE);
    set_led_payload(payload, 0, OM_EFFECT_SOLID, 255, 0, 0, 100, 255, 15);
    packet(OM_MSG_SET_LED, 12, payload, 12, input);
    assert(om_handle_packet(&service, OM_TRANSPORT_USB, input, output) == OM_STATUS_BAD_VALUE);

    service.power = (struct om_power_state){.usb_power=true,.usb_configured=true,.charging=true,.battery_percent=80,.battery_mv=3950};
    set_led_payload(payload, 0, OM_EFFECT_SOLID, 255, 0, 0, 0, 255, 1);
    packet(OM_MSG_SET_LED, 13, payload, 12, input);
    assert(om_handle_packet(&service, OM_TRANSPORT_USB, input, output) == OM_STATUS_OK && service.leases[0].active);
    om_service_key_activity(&service, 0, true);
    assert(om_render_frame(&service, frame) <= 180 && frame[0].r > frame[0].g); /* host lease beats white flash */
    om_service_set_time(&service, 1001);
    assert(!service.leases[0].active);
    assert(om_render_frame(&service, frame) <= 180 && frame[0].r == frame[0].g); /* local flash/profile */

    set_led_payload(payload, 1, OM_EFFECT_SOLID, 255, 255, 255, 0, 255, 0);
    packet(OM_MSG_SET_LED, 14, payload, 12, input);
    assert(om_handle_packet(&service, OM_TRANSPORT_BLE, input, output) == OM_STATUS_OK && service.leases[1].expires_ms == UINT64_MAX);
    om_service_disconnect(&service); assert(!service.leases[1].active);

    service.power = (struct om_power_state){.usb_power=false,.usb_configured=false};
    for (size_t i = 0; i < 13; ++i) service.local[i] = (struct om_effect_state){OM_EFFECT_SOLID,{255,255,255},{0,0,0},0,255};
    assert(om_render_frame(&service, frame) <= 120);
    service.local_enabled = false; assert(om_render_frame(&service, frame) == 0);
    service.local_enabled = true;
    service.power.usb_power = true; service.power.usb_configured = true; service.power.charging = false;
    assert(om_render_frame(&service, frame) <= 250);
    service.power.charging = true; assert(om_render_frame(&service, frame) <= 180);
    service.power.usb_configured = false; assert(om_render_frame(&service, frame) == 0);

    uint8_t magic[4] = {'O','M','U','F'};
    packet(OM_MSG_ENTER_BOOTLOADER, 15, magic, 4, input);
    service.power.usb_power = false; booted = false;
    assert(om_handle_packet(&service, OM_TRANSPORT_USB, input, output) == OM_STATUS_FORBIDDEN && !booted);
    service.power.usb_power = true;
    assert(om_handle_packet(&service, OM_TRANSPORT_BLE, input, output) == OM_STATUS_FORBIDDEN && !booted);
    booted = false;
    assert(om_handle_packet(&service, OM_TRANSPORT_USB, input, output) == OM_STATUS_OK && !booted);
    assert(output[1] == OM_MSG_ACK && output[5] == OM_STATUS_OK);
    assert(om_service_take_bootloader_request(&service));
    assert(!om_service_take_bootloader_request(&service));

    om_encode_control_event(22, 14, OM_EVENT_ROTATE, -1, output);
    assert(output[1] == OM_MSG_CONTROL_EVENT && output[3] == 4 && output[4] == 14 && output[6] == 0xff && output[7] == 0xff);
    om_encode_telemetry(23, &service.power, output); assert(output[1] == OM_MSG_TELEMETRY && output[3] == 4);

    service.now_ms = 30u * 60u * 1000u; service.last_activity_ms = 0;
    service.power.usb_power = true; service.pressed_controls = 0;
    assert(!om_service_should_sleep(&service));
    service.power.usb_power = false;
    om_service_key_activity(&service, 0, true);
    om_service_key_activity(&service, 1, true);
    om_service_key_activity(&service, 0, false);
    service.last_activity_ms = 0;
    assert(!om_service_should_sleep(&service));
    om_service_key_activity(&service, 1, false);
    service.last_activity_ms = 0;
    assert(om_service_should_sleep(&service));
    puts("firmware service tests: ok");
    return 0;
}
