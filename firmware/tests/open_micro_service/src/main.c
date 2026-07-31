/* SPDX-FileCopyrightText: 2026 Open Micro Contributors
 * SPDX-License-Identifier: Apache-2.0
 */
#include <zephyr/ztest.h>
#include "open_micro_service.h"

static bool booted;
void om_platform_enter_bootloader(void) { booted = true; }
void om_platform_apply_led_frame(const struct om_rgb frame[OM_LED_COUNT]) { (void)frame; }

static void make(uint8_t type, uint8_t length, uint8_t packet[OM_PACKET_SIZE]) {
    memset(packet, 0, OM_PACKET_SIZE); packet[0] = OM_PROTOCOL_MAJOR; packet[1] = type; packet[2] = 42; packet[3] = length;
}
ZTEST(open_micro, test_packet_rejection_and_ack) {
    struct om_service service; uint8_t in[OM_PACKET_SIZE], out[OM_PACKET_SIZE]; om_service_init(&service);
    make(OM_MSG_GET_INFO, 0, in); in[0] = 9;
    zassert_equal(om_handle_packet(&service, OM_TRANSPORT_USB, in, out), OM_STATUS_BAD_VERSION);
    zassert_equal(out[1], OM_MSG_ACK); zassert_equal(out[5], OM_STATUS_BAD_VERSION);
    make(OM_MSG_SET_LED, 11, in);
    zassert_equal(om_handle_packet(&service, OM_TRANSPORT_USB, in, out), OM_STATUS_BAD_LENGTH);
}
ZTEST(open_micro, test_ttl_disconnect_and_priority) {
    struct om_service service; uint8_t in[OM_PACKET_SIZE], out[OM_PACKET_SIZE]; struct om_rgb frame[OM_LED_COUNT]; om_service_init(&service);
    service.power = (struct om_power_state){.usb_power=true,.usb_configured=true};
    make(OM_MSG_SET_LED, 12, in); in[4] = 0; in[5] = OM_EFFECT_SOLID; in[6] = 255; in[14] = 255; in[15] = 1;
    zassert_equal(om_handle_packet(&service, OM_TRANSPORT_USB, in, out), OM_STATUS_OK);
    om_service_key_activity(&service, 0, true); om_render_frame(&service, frame); zassert_true(frame[0].r > frame[0].g);
    om_service_set_time(&service, 1001); zassert_false(service.leases[0].active);
    in[15] = 0; om_handle_packet(&service, OM_TRANSPORT_USB, in, out); om_service_disconnect(&service); zassert_false(service.leases[0].active);
}
ZTEST(open_micro, test_current_limits_and_boot_guard) {
    struct om_service service; uint8_t in[OM_PACKET_SIZE], out[OM_PACKET_SIZE]; struct om_rgb frame[OM_LED_COUNT]; om_service_init(&service);
    for (size_t i=0;i<13;i++) service.local[i]=(struct om_effect_state){OM_EFFECT_SOLID,{255,255,255},{0,0,0},0,255};
    service.power=(struct om_power_state){.usb_power=false}; zassert_true(om_render_frame(&service,frame)<=120);
    service.power=(struct om_power_state){.usb_power=true,.usb_configured=true,.charging=true}; zassert_true(om_render_frame(&service,frame)<=180);
    make(OM_MSG_ENTER_BOOTLOADER,4,in); memcpy(in+4,"OMUF",4); booted=false;
    zassert_equal(om_handle_packet(&service,OM_TRANSPORT_BLE,in,out),OM_STATUS_FORBIDDEN); zassert_false(booted);
    zassert_equal(om_handle_packet(&service,OM_TRANSPORT_USB,in,out),OM_STATUS_OK);
    zassert_false(booted); zassert_true(om_service_take_bootloader_request(&service));
}
ZTEST_SUITE(open_micro, NULL, NULL, NULL, NULL, NULL);
