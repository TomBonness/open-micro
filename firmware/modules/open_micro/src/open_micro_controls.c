/* SPDX-FileCopyrightText: 2026 Open Micro Contributors
 * SPDX-License-Identifier: Apache-2.0
 */
#include "open_micro_service.h"

#ifdef CONFIG_ZEPHYR
#include <dt-bindings/zmk/keys.h>
#include <zephyr/device.h>
#include <zephyr/drivers/gpio.h>
#include <zephyr/kernel.h>
#include <zephyr/sys/util.h>
#include <zmk/ble.h>
#include <zmk/event_manager.h>
#include <zmk/events/keycode_state_changed.h>
#include <zmk/events/position_state_changed.h>
#include <zmk/events/sensor_event.h>

#define CONTROLS_NODE DT_NODELABEL(open_micro_controls)
#define ENCODER_DETENT_MICRODEGREES (360000000LL / 24)
#define CONTROL_DEBOUNCE_MS DT_PROP(CONTROLS_NODE, debounce_ms)
#define BOOT_CLEAR_MS DT_PROP(CONTROLS_NODE, hold_to_clear_ms)

extern void open_micro_publish_control(uint8_t control, uint8_t event_type, int16_t value);
extern struct om_service service;
extern struct k_mutex open_micro_service_lock;

struct control_input {
    struct gpio_dt_spec gpio;
    struct gpio_callback callback;
    struct k_work_delayable debounce_work;
    uint8_t control;
    bool state;
    bool boot_clear;
};

static struct control_input inputs[] = {
    {.gpio = GPIO_DT_SPEC_GET(CONTROLS_NODE, encoder_press_gpios), .control = OM_CONTROL_ENCODER_PRESS},
    {.gpio = GPIO_DT_SPEC_GET_BY_IDX(CONTROLS_NODE, joystick_gpios, 0), .control = OM_CONTROL_JOYSTICK_UP},
    {.gpio = GPIO_DT_SPEC_GET_BY_IDX(CONTROLS_NODE, joystick_gpios, 1), .control = OM_CONTROL_JOYSTICK_RIGHT},
    {.gpio = GPIO_DT_SPEC_GET_BY_IDX(CONTROLS_NODE, joystick_gpios, 2), .control = OM_CONTROL_JOYSTICK_DOWN},
    {.gpio = GPIO_DT_SPEC_GET_BY_IDX(CONTROLS_NODE, joystick_gpios, 3), .control = OM_CONTROL_JOYSTICK_LEFT},
    {.gpio = GPIO_DT_SPEC_GET_BY_IDX(CONTROLS_NODE, joystick_gpios, 4),
     .control = OM_CONTROL_JOYSTICK_CENTER,
     .boot_clear = true},
};
static struct k_work_delayable boot_clear_work;
static int64_t encoder_microdegrees;

static bool host_connected(void) {
    k_mutex_lock(&open_micro_service_lock, K_FOREVER);
    bool connected = om_service_host_active(&service);
    k_mutex_unlock(&open_micro_service_lock);
    return connected;
}

static int key_event_listener(const zmk_event_t *event_header) {
    const struct zmk_position_state_changed *event = as_zmk_position_state_changed(event_header);
    if (event == NULL || event->position >= OM_LED_COUNT) return ZMK_EV_EVENT_BUBBLE;
    open_micro_publish_control(event->position,
                               event->state ? OM_EVENT_PRESS : OM_EVENT_RELEASE,
                               event->state ? 1 : 0);
    return ZMK_EV_EVENT_BUBBLE;
}
ZMK_LISTENER(open_micro_keys, key_event_listener);
ZMK_SUBSCRIPTION(open_micro_keys, zmk_position_state_changed);

static int encoder_event_listener(const zmk_event_t *event_header) {
    const struct zmk_sensor_event *event = as_zmk_sensor_event(event_header);
    if (event == NULL || event->sensor_index != 0 || event->channel_data_size == 0) {
        return ZMK_EV_EVENT_BUBBLE;
    }
    const struct sensor_value *value = &event->channel_data[0].value;
    encoder_microdegrees += (int64_t)value->val1 * 1000000LL + value->val2;
    bool connected = host_connected();
    while (encoder_microdegrees >= ENCODER_DETENT_MICRODEGREES) {
        open_micro_publish_control(OM_CONTROL_ENCODER_CW, OM_EVENT_ROTATE, 1);
        if (!connected) om_platform_fallback_control(OM_CONTROL_ENCODER_CW, 1);
        encoder_microdegrees -= ENCODER_DETENT_MICRODEGREES;
    }
    while (encoder_microdegrees <= -ENCODER_DETENT_MICRODEGREES) {
        open_micro_publish_control(OM_CONTROL_ENCODER_CCW, OM_EVENT_ROTATE, -1);
        if (!connected) om_platform_fallback_control(OM_CONTROL_ENCODER_CCW, -1);
        encoder_microdegrees += ENCODER_DETENT_MICRODEGREES;
    }
    return ZMK_EV_EVENT_BUBBLE;
}
ZMK_LISTENER(open_micro_encoder, encoder_event_listener);
ZMK_SUBSCRIPTION(open_micro_encoder, zmk_sensor_event);

static void clear_boot_bonds(struct k_work *work) {
    (void)work;
    struct control_input *center = &inputs[ARRAY_SIZE(inputs) - 1];
    if (center->state) zmk_ble_clear_all_bonds();
}

static void control_debounced(struct k_work *work) {
    struct k_work_delayable *delayable = k_work_delayable_from_work(work);
    struct control_input *input =
        CONTAINER_OF(delayable, struct control_input, debounce_work);
    int level = gpio_pin_get_dt(&input->gpio);
    if (level < 0) return;
    bool pressed = level > 0;
    if (pressed == input->state) return;
    input->state = pressed;
    bool connected = host_connected();
    open_micro_publish_control(input->control,
                               pressed ? OM_EVENT_PRESS : OM_EVENT_RELEASE,
                               pressed ? 1 : 0);
    if (input->boot_clear && !pressed) k_work_cancel_delayable(&boot_clear_work);
    if (!connected) om_platform_fallback_control(input->control, pressed ? 1 : 0);
}

static void control_changed(const struct device *port, struct gpio_callback *callback,
                            uint32_t pins) {
    (void)port;
    (void)pins;
    struct control_input *input = CONTAINER_OF(callback, struct control_input, callback);
    k_work_reschedule(&input->debounce_work, K_MSEC(CONTROL_DEBOUNCE_MS));
}

static int controls_init(void) {
    k_work_init_delayable(&boot_clear_work, clear_boot_bonds);
    for (size_t index = 0; index < ARRAY_SIZE(inputs); ++index) {
        struct control_input *input = &inputs[index];
        if (!device_is_ready(input->gpio.port)) return -ENODEV;
        int result = gpio_pin_configure_dt(&input->gpio, GPIO_INPUT);
        if (result < 0) return result;
        int level = gpio_pin_get_dt(&input->gpio);
        if (level < 0) return level;
        input->state = level > 0;
        k_work_init_delayable(&input->debounce_work, control_debounced);
        gpio_init_callback(&input->callback, control_changed, BIT(input->gpio.pin));
        result = gpio_add_callback(input->gpio.port, &input->callback);
        if (result < 0) return result;
        result = gpio_pin_interrupt_configure_dt(&input->gpio, GPIO_INT_EDGE_BOTH);
        if (result < 0) return result;
        if (input->boot_clear && input->state) {
            k_work_schedule(&boot_clear_work, K_MSEC(BOOT_CLEAR_MS));
        }
    }
    return 0;
}
SYS_INIT(controls_init, APPLICATION, 89);

void om_platform_fallback_control(uint8_t control, int16_t value) {
    uint32_t binding;
    switch (control) {
    case OM_CONTROL_ENCODER_CCW: binding = C_VOL_DN; break;
    case OM_CONTROL_ENCODER_CW: binding = C_VOL_UP; break;
    case OM_CONTROL_ENCODER_PRESS: binding = C_PLAY_PAUSE; break;
    case OM_CONTROL_JOYSTICK_UP: binding = UP_ARROW; break;
    case OM_CONTROL_JOYSTICK_RIGHT: binding = RIGHT_ARROW; break;
    case OM_CONTROL_JOYSTICK_DOWN: binding = DOWN_ARROW; break;
    case OM_CONTROL_JOYSTICK_LEFT: binding = LEFT_ARROW; break;
    case OM_CONTROL_JOYSTICK_CENTER: binding = ENTER; break;
    default: return;
    }
    int64_t timestamp = k_uptime_get();
    if (control == OM_CONTROL_ENCODER_CCW || control == OM_CONTROL_ENCODER_CW) {
        raise_zmk_keycode_state_changed_from_encoded(binding, true, timestamp);
        raise_zmk_keycode_state_changed_from_encoded(binding, false, timestamp);
    } else {
        raise_zmk_keycode_state_changed_from_encoded(binding, value != 0, timestamp);
    }
}

#endif
