/* SPDX-FileCopyrightText: 2026 Open Micro Contributors
 * SPDX-License-Identifier: Apache-2.0
 */
#ifndef OPEN_MICRO_SERVICE_H
#define OPEN_MICRO_SERVICE_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include "open_micro_protocol.h"

#ifdef __cplusplus
extern "C" {
#endif

#define OM_LOCAL_FLASH_MS 150u
#define OM_DISCONNECT_LEASE UINT64_MAX

struct om_rgb { uint8_t r, g, b; };
struct om_effect_state {
    uint8_t effect;
    struct om_rgb primary;
    struct om_rgb secondary;
    uint16_t period_ms;
    uint8_t brightness;
};
struct om_lease {
    struct om_effect_state state;
    uint64_t expires_ms;
    bool active;
};
struct om_power_state {
    bool usb_power;
    bool charging;
    bool usb_configured;
    uint8_t battery_percent;
    uint16_t battery_mv;
};
struct om_service {
    struct om_effect_state local[OM_LED_COUNT];
    struct om_lease leases[OM_LED_COUNT];
    uint64_t pressed_until_ms[OM_LED_COUNT];
    struct om_power_state power;
    uint64_t now_ms;
    uint64_t last_activity_ms;
    uint64_t last_host_activity_ms;
    bool transport_connected;
    bool vendor_subscribed;
    bool local_enabled;
    bool bootloader_pending;
    uint8_t sequence;
    uint32_t pressed_controls;
};

enum om_transport { OM_TRANSPORT_USB, OM_TRANSPORT_BLE };

void om_service_init(struct om_service *service);
void om_service_set_time(struct om_service *service, uint64_t now_ms);
void om_service_disconnect(struct om_service *service);
void om_service_set_power(struct om_service *service, struct om_power_state power);
void om_service_key_activity(struct om_service *service, uint8_t control, bool pressed);
bool om_service_host_active(const struct om_service *service);
bool om_service_take_bootloader_request(struct om_service *service);
bool om_service_should_sleep(const struct om_service *service);
bool om_service_decorative_enabled(const struct om_service *service);
uint16_t om_service_current_limit_ma(const struct om_service *service);
uint16_t om_render_frame(struct om_service *service, struct om_rgb frame[OM_LED_COUNT]);
int om_handle_packet(struct om_service *service, enum om_transport transport, const uint8_t input[OM_PACKET_SIZE], uint8_t output[OM_PACKET_SIZE]);
void om_encode_control_event(uint8_t sequence, uint8_t control, uint8_t event_type, int16_t value, uint8_t output[OM_PACKET_SIZE]);
void om_encode_telemetry(uint8_t sequence, const struct om_power_state *power, uint8_t output[OM_PACKET_SIZE]);

/* Platform hooks: Zephyr transport code overrides these weak defaults. */
void om_platform_enter_bootloader(void);
void om_platform_apply_led_frame(const struct om_rgb frame[OM_LED_COUNT]);
void om_platform_fallback_control(uint8_t control, int16_t value);

#ifdef __cplusplus
}
#endif
#endif
