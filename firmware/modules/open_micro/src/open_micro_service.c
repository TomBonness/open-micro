/* SPDX-FileCopyrightText: 2026 Open Micro Contributors
 * SPDX-License-Identifier: Apache-2.0
 */
#include "open_micro_service.h"

#include <math.h>
#include <string.h>

#ifndef CONFIG_OPEN_MICRO_USB_CHARGING_LIMIT_MA
#define CONFIG_OPEN_MICRO_USB_CHARGING_LIMIT_MA 180
#endif
#ifndef CONFIG_OPEN_MICRO_USB_CHARGED_LIMIT_MA
#define CONFIG_OPEN_MICRO_USB_CHARGED_LIMIT_MA 250
#endif
#ifndef CONFIG_OPEN_MICRO_BATTERY_LIMIT_MA
#define CONFIG_OPEN_MICRO_BATTERY_LIMIT_MA 120
#endif
#ifndef CONFIG_OPEN_MICRO_BATTERY_DECORATIVE_TIMEOUT_S
#define CONFIG_OPEN_MICRO_BATTERY_DECORATIVE_TIMEOUT_S 30
#endif
#ifndef CONFIG_OPEN_MICRO_DEEP_SLEEP_TIMEOUT_S
#define CONFIG_OPEN_MICRO_DEEP_SLEEP_TIMEOUT_S 1800
#endif

#define OM_PI 3.14159265358979323846f
#define OM_DEEP_SLEEP_MS ((uint64_t)CONFIG_OPEN_MICRO_DEEP_SLEEP_TIMEOUT_S * 1000u)
#define OM_DECORATIVE_TIMEOUT_MS \
    ((uint64_t)CONFIG_OPEN_MICRO_BATTERY_DECORATIVE_TIMEOUT_S * 1000u)
#define OM_HOST_LEASE_MS ((uint64_t)OM_HOST_LEASE_SECONDS * 1000u)

static uint16_t read_le16(const uint8_t *value) { return (uint16_t)value[0] | ((uint16_t)value[1] << 8); }
static void write_le16(uint8_t *value, uint16_t input) { value[0] = (uint8_t)input; value[1] = (uint8_t)(input >> 8); }
static void write_le32(uint8_t *value, uint32_t input) {
    value[0] = (uint8_t)input; value[1] = (uint8_t)(input >> 8); value[2] = (uint8_t)(input >> 16); value[3] = (uint8_t)(input >> 24);
}
static struct om_rgb rgb(uint8_t r, uint8_t g, uint8_t b) { struct om_rgb value = {r, g, b}; return value; }
static bool black(struct om_rgb value) { return value.r == 0 && value.g == 0 && value.b == 0; }
static uint8_t gamma8(uint8_t value) { return (uint8_t)(((uint16_t)value * value + 127u) / 255u); }
static uint8_t scale8(uint8_t value, uint8_t scale) { return (uint8_t)(((uint16_t)value * scale + 127u) / 255u); }
static struct om_rgb blend(struct om_rgb a, struct om_rgb b, float amount) {
    struct om_rgb value = {
        (uint8_t)(a.r + (b.r - a.r) * amount + 0.5f),
        (uint8_t)(a.g + (b.g - a.g) * amount + 0.5f),
        (uint8_t)(a.b + (b.b - a.b) * amount + 0.5f),
    };
    return value;
}

static struct om_rgb rainbow(float phase) {
    float h = phase * 6.0f;
    int sector = (int)h;
    float f = h - sector;
    uint8_t q = (uint8_t)((1.0f - f) * 255.0f);
    uint8_t t = (uint8_t)(f * 255.0f);
    switch (sector % 6) {
    case 0: return rgb(255, t, 0);
    case 1: return rgb(q, 255, 0);
    case 2: return rgb(0, 255, t);
    case 3: return rgb(0, q, 255);
    case 4: return rgb(t, 0, 255);
    default: return rgb(255, 0, q);
    }
}

static bool animated(uint8_t effect) { return effect >= OM_EFFECT_BREATHE && effect <= OM_EFFECT_RAINBOW; }
static uint8_t validate_effect(const struct om_effect_state *state) {
    if (state->effect > OM_EFFECT_RAINBOW) return OM_STATUS_BAD_EFFECT;
    if (animated(state->effect)) {
        if (state->period_ms < 100u || state->period_ms > 60000u) return OM_STATUS_BAD_VALUE;
    } else if (state->period_ms != 0u) {
        return OM_STATUS_BAD_VALUE;
    }
    if (state->effect != OM_EFFECT_PULSE && !black(state->secondary)) return OM_STATUS_BAD_VALUE;
    return OM_STATUS_OK;
}

static struct om_effect_state effect_from(const uint8_t *payload, bool includes_control) {
    size_t offset = includes_control ? 1u : 0u;
    struct om_effect_state state = {
        .effect = payload[offset],
        .primary = {payload[offset + 1], payload[offset + 2], payload[offset + 3]},
        .secondary = {payload[offset + 4], payload[offset + 5], payload[offset + 6]},
        .period_ms = read_le16(payload + offset + 7),
        .brightness = payload[offset + 9],
    };
    return state;
}

static uint8_t ttl_from(const uint8_t *payload, bool includes_control) { return payload[includes_control ? 11u : 10u]; }
static void write_packet(uint8_t type, uint8_t sequence, const uint8_t *payload, uint8_t payload_length, uint8_t output[OM_PACKET_SIZE]) {
    memset(output, 0, OM_PACKET_SIZE);
    output[0] = OM_PROTOCOL_MAJOR; output[1] = type; output[2] = sequence; output[3] = payload_length;
    if (payload_length) memcpy(output + 4, payload, payload_length);
}
static void write_ack(uint8_t sequence, uint8_t status, uint8_t output[OM_PACKET_SIZE]) {
    uint8_t payload[2] = {sequence, status}; write_packet(OM_MSG_ACK, sequence, payload, 2, output);
}
static bool any_lease(const struct om_service *service) {
    for (size_t index = 0; index < OM_LED_COUNT; ++index) if (service->leases[index].active) return true;
    return false;
}
static void expire_leases(struct om_service *service) {
    for (size_t index = 0; index < OM_LED_COUNT; ++index) {
        if (service->leases[index].active && service->leases[index].expires_ms != OM_DISCONNECT_LEASE && service->now_ms >= service->leases[index].expires_ms) service->leases[index].active = false;
    }
}
static void set_lease(struct om_service *service, uint8_t control, struct om_effect_state state, uint8_t ttl_seconds) {
    service->leases[control].state = state;
    service->leases[control].active = true;
    service->leases[control].expires_ms = ttl_seconds ? service->now_ms + (uint64_t)ttl_seconds * 1000u : OM_DISCONNECT_LEASE;
}

void om_service_init(struct om_service *service) {
    memset(service, 0, sizeof(*service));
    for (size_t index = 0; index < OM_LED_COUNT; ++index) {
        service->local[index].effect = OM_EFFECT_SOLID;
        service->local[index].primary = index < 6 ? rgb(32, 32, 32) : rgb(0, 24, 32);
        service->local[index].brightness = 102;
    }
    service->power.battery_percent = 100;
    service->local_enabled = true;
    service->last_activity_ms = 0;
}
void om_service_set_time(struct om_service *service, uint64_t now_ms) { service->now_ms = now_ms; expire_leases(service); }
void om_service_disconnect(struct om_service *service) {
    for (size_t index = 0; index < OM_LED_COUNT; ++index) service->leases[index].active = false;
    service->transport_connected = false; service->vendor_subscribed = false;
}
void om_service_set_power(struct om_service *service, struct om_power_state power) { service->power = power; }
bool om_service_host_active(const struct om_service *service) {
    return (service->transport_connected || service->vendor_subscribed) &&
           service->now_ms - service->last_host_activity_ms < OM_HOST_LEASE_MS;
}
bool om_service_take_bootloader_request(struct om_service *service) {
    bool pending = service->bootloader_pending;
    service->bootloader_pending = false;
    return pending;
}
void om_service_key_activity(struct om_service *service, uint8_t control, bool pressed) {
    service->last_activity_ms = service->now_ms;
    if (control < 32u) {
        uint32_t mask = 1u << control;
        if (pressed) service->pressed_controls |= mask;
        else service->pressed_controls &= ~mask;
    }
    if (control < OM_LED_COUNT && pressed) {
        service->pressed_until_ms[control] = service->now_ms + OM_LOCAL_FLASH_MS;
    }
}
bool om_service_should_sleep(const struct om_service *service) {
    return !service->power.usb_power && service->pressed_controls == 0u && !any_lease(service) &&
           service->now_ms - service->last_activity_ms >= OM_DEEP_SLEEP_MS;
}
bool om_service_decorative_enabled(const struct om_service *service) {
    return service->local_enabled &&
           (service->power.usb_power ||
            service->now_ms - service->last_activity_ms < OM_DECORATIVE_TIMEOUT_MS);
}
uint16_t om_service_current_limit_ma(const struct om_service *service) {
    if (!service->power.usb_power) return CONFIG_OPEN_MICRO_BATTERY_LIMIT_MA;
    return service->power.charging ? CONFIG_OPEN_MICRO_USB_CHARGING_LIMIT_MA
                                   : CONFIG_OPEN_MICRO_USB_CHARGED_LIMIT_MA;
}

static struct om_rgb render_effect(const struct om_effect_state *state, uint64_t now_ms) {
    if (state->effect == OM_EFFECT_OFF) return rgb(0, 0, 0);
    if (state->effect == OM_EFFECT_SOLID || state->period_ms < 100u) return state->primary;
    float phase = (float)(now_ms % state->period_ms) / state->period_ms;
    float ease = 0.5f - 0.5f * cosf(2.0f * OM_PI * phase);
    if (state->effect == OM_EFFECT_BREATHE) return blend(rgb(0, 0, 0), state->primary, ease);
    if (state->effect == OM_EFFECT_BLINK) return phase < 0.5f ? state->primary : rgb(0, 0, 0);
    if (state->effect == OM_EFFECT_PULSE) return blend(state->primary, state->secondary, ease);
    return rainbow(phase);
}

uint16_t om_render_frame(struct om_service *service, struct om_rgb frame[OM_LED_COUNT]) {
    expire_leases(service);
    if (service->power.usb_power && !service->power.usb_configured) {
        memset(frame, 0, sizeof(*frame) * OM_LED_COUNT); om_platform_apply_led_frame(frame); return 0;
    }
    bool decorative = om_service_decorative_enabled(service);
    uint32_t channel_sum = 0;
    for (size_t index = 0; index < OM_LED_COUNT; ++index) {
        struct om_rgb value;
        uint8_t brightness;
        if (service->leases[index].active) {
            value = render_effect(&service->leases[index].state, service->now_ms);
            brightness = service->leases[index].state.brightness;
        } else if (service->pressed_until_ms[index] > service->now_ms) {
            value = rgb(255, 255, 255); brightness = 255;
        } else if (decorative) {
            value = render_effect(&service->local[index], service->now_ms); brightness = service->local[index].brightness;
        } else {
            value = rgb(0, 0, 0); brightness = 0;
        }
        frame[index].r = gamma8(scale8(value.r, brightness));
        frame[index].g = gamma8(scale8(value.g, brightness));
        frame[index].b = gamma8(scale8(value.b, brightness));
        channel_sum += frame[index].r + frame[index].g + frame[index].b;
    }
    uint32_t estimated_ma = (channel_sum * 20u + 254u) / 255u;
    uint16_t limit = om_service_current_limit_ma(service);
    if (estimated_ma > limit) {
        uint8_t scale = (uint8_t)(((uint32_t)limit * 255u) / estimated_ma);
        channel_sum = 0;
        for (size_t index = 0; index < OM_LED_COUNT; ++index) {
            frame[index].r = scale8(frame[index].r, scale); frame[index].g = scale8(frame[index].g, scale); frame[index].b = scale8(frame[index].b, scale);
            channel_sum += frame[index].r + frame[index].g + frame[index].b;
        }
        estimated_ma = (channel_sum * 20u + 254u) / 255u;
    }
    om_platform_apply_led_frame(frame);
    return (uint16_t)estimated_ma;
}

int om_handle_packet(struct om_service *service, enum om_transport transport, const uint8_t input[OM_PACKET_SIZE], uint8_t output[OM_PACKET_SIZE]) {
    uint8_t sequence = input[2];
    if (input[0] != OM_PROTOCOL_MAJOR) { write_ack(sequence, OM_STATUS_BAD_VERSION, output); return OM_STATUS_BAD_VERSION; }
    if (input[3] > OM_MAX_PAYLOAD) { write_ack(sequence, OM_STATUS_BAD_LENGTH, output); return OM_STATUS_BAD_LENGTH; }
    uint8_t type = input[1], length = input[3], status = OM_STATUS_OK;
    const uint8_t *payload = input + 4;
    service->last_activity_ms = service->now_ms;
    service->last_host_activity_ms = service->now_ms;
    service->transport_connected = true;
    if (type == OM_MSG_GET_INFO) {
        if (length != 0u) status = OM_STATUS_BAD_LENGTH;
        else {
            uint8_t info[14] = {OM_PROTOCOL_MINOR, 0, 1, 0};
            write_le32(info + 4, 0x3Fu); info[8] = OM_CONTROL_COUNT; info[9] = OM_LED_COUNT;
            write_le16(info + 10, 250u); write_le16(info + 12, 120u);
            write_packet(OM_MSG_INFO, sequence, info, sizeof(info), output); return OM_STATUS_OK;
        }
    } else if (type == OM_MSG_SET_LED || type == OM_MSG_SET_ALL) {
        bool one = type == OM_MSG_SET_LED;
        uint8_t expected = one ? 12u : 11u;
        if (length != expected) status = OM_STATUS_BAD_LENGTH;
        else if (one && payload[0] >= OM_LED_COUNT) status = OM_STATUS_BAD_CONTROL;
        else {
            struct om_effect_state state = effect_from(payload, one);
            status = validate_effect(&state);
            if (status == OM_STATUS_OK) {
                uint8_t first = one ? payload[0] : 0u, last = one ? payload[0] : OM_LED_COUNT - 1u;
                for (uint8_t control = first; control <= last; ++control) set_lease(service, control, state, ttl_from(payload, one));
            }
        }
    } else if (type == OM_MSG_RELEASE_LED) {
        if (length != 1u) status = OM_STATUS_BAD_LENGTH;
        else if (payload[0] != 0xFFu && payload[0] >= OM_LED_COUNT) status = OM_STATUS_BAD_CONTROL;
        else if (payload[0] == 0xFFu) { for (size_t index = 0; index < OM_LED_COUNT; ++index) service->leases[index].active = false; }
        else service->leases[payload[0]].active = false;
    } else if (type == OM_MSG_ENTER_BOOTLOADER) {
        if (length != 4u) status = OM_STATUS_BAD_LENGTH;
        else if (memcmp(payload, "OMUF", 4) != 0) status = OM_STATUS_BAD_VALUE;
        else if (transport != OM_TRANSPORT_USB || !service->power.usb_power) status = OM_STATUS_FORBIDDEN;
        else service->bootloader_pending = true;
    } else status = OM_STATUS_BAD_VALUE;
    write_ack(sequence, status, output); return status;
}

void om_encode_control_event(uint8_t sequence, uint8_t control, uint8_t event_type, int16_t value, uint8_t output[OM_PACKET_SIZE]) {
    uint8_t payload[4] = {control, event_type, (uint8_t)value, (uint8_t)((uint16_t)value >> 8)};
    write_packet(OM_MSG_CONTROL_EVENT, sequence, payload, sizeof(payload), output);
}
void om_encode_telemetry(uint8_t sequence, const struct om_power_state *power, uint8_t output[OM_PACKET_SIZE]) {
    uint8_t flags = (power->charging ? 1u : 0u) | (power->usb_power ? 2u : 0u) | (power->usb_power && !power->charging ? 4u : 0u);
    uint8_t payload[4] = {power->battery_percent, flags, 0, 0}; write_le16(payload + 2, power->battery_mv);
    write_packet(OM_MSG_TELEMETRY, sequence, payload, sizeof(payload), output);
}
