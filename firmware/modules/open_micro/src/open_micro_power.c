/* SPDX-FileCopyrightText: 2026 Open Micro Contributors
 * SPDX-License-Identifier: Apache-2.0
 */
#include "open_micro_service.h"

#ifdef CONFIG_ZEPHYR
#include <zephyr/device.h>
#include <zephyr/drivers/gpio.h>
#include <zephyr/drivers/led_strip.h>
#include <zephyr/drivers/sensor.h>
#include <zephyr/kernel.h>
#include <zephyr/sys/poweroff.h>
#include <zephyr/sys/util.h>
#include <zmk/event_manager.h>
#include <zmk/events/usb_conn_state_changed.h>
#include <zmk/pm.h>
#include <zmk/usb.h>

#define POWER_NODE DT_NODELABEL(open_micro_power)

extern struct om_service service;
extern struct k_mutex open_micro_service_lock;
extern void open_micro_publish_telemetry(void);

static const struct device *const strip = DEVICE_DT_GET(DT_NODELABEL(rgb_strip));
static const struct device *const battery = DEVICE_DT_GET(DT_NODELABEL(vbatt));
static const struct gpio_dt_spec led_enable =
    GPIO_DT_SPEC_GET(POWER_NODE, led_enable_gpios);
static const struct gpio_dt_spec charge_status =
    GPIO_DT_SPEC_GET(POWER_NODE, charge_status_gpios);
static const struct gpio_dt_spec mode0 =
    GPIO_DT_SPEC_GET_BY_IDX(POWER_NODE, charger_mode_gpios, 0);
static const struct gpio_dt_spec mode1 =
    GPIO_DT_SPEC_GET_BY_IDX(POWER_NODE, charger_mode_gpios, 1);
static struct k_work_delayable frame_work;
static struct k_work_delayable telemetry_work;
static bool led_rail_enabled;
static bool sleeping;

static int set_led_rail(bool enabled) {
    if (enabled == led_rail_enabled) return 0;
    int result = gpio_pin_set_dt(&led_enable, enabled ? 1 : 0);
    if (result < 0) return result;
    led_rail_enabled = enabled;
    if (enabled) k_sleep(K_MSEC(10));
    return 0;
}

void om_platform_apply_led_frame(const struct om_rgb frame[OM_LED_COUNT]) {
    bool any_lit = false;
    for (size_t index = 0; index < OM_LED_COUNT; ++index) {
        any_lit = any_lit || frame[index].r != 0 || frame[index].g != 0 ||
                  frame[index].b != 0;
    }
    if (set_led_rail(any_lit) < 0 || !any_lit || !device_is_ready(strip)) return;

    struct led_rgb pixels[OM_LED_COUNT];
    for (size_t index = 0; index < OM_LED_COUNT; ++index) {
        pixels[index].r = frame[index].r;
        pixels[index].g = frame[index].g;
        pixels[index].b = frame[index].b;
    }
    (void)led_strip_update_rgb(strip, pixels, OM_LED_COUNT);
}

static void schedule_telemetry_now(void) {
    k_work_reschedule(&telemetry_work, K_NO_WAIT);
}

void open_micro_usb_configured(bool configured) {
    gpio_pin_set_dt(&mode0, configured ? 1 : 0);
    gpio_pin_set_dt(&mode1, configured ? 1 : 0);
    if (!configured) set_led_rail(false);
    k_mutex_lock(&open_micro_service_lock, K_FOREVER);
    service.power.usb_power = true;
    service.power.usb_configured = configured;
    if (!configured) service.power.charging = false;
    k_mutex_unlock(&open_micro_service_lock);
    schedule_telemetry_now();
}

void open_micro_usb_disconnected(void) {
    gpio_pin_set_dt(&mode0, 0);
    gpio_pin_set_dt(&mode1, 0);
    set_led_rail(false);
    k_mutex_lock(&open_micro_service_lock, K_FOREVER);
    service.power.usb_power = false;
    service.power.usb_configured = false;
    service.power.charging = false;
    om_service_disconnect(&service);
    k_mutex_unlock(&open_micro_service_lock);
    schedule_telemetry_now();
}

static bool sample_battery(struct om_power_state *power) {
    if (!device_is_ready(battery) || sensor_sample_fetch(battery) < 0) return false;
    struct sensor_value voltage;
    struct sensor_value percent;
    if (sensor_channel_get(battery, SENSOR_CHAN_GAUGE_VOLTAGE, &voltage) < 0 ||
        sensor_channel_get(battery, SENSOR_CHAN_GAUGE_STATE_OF_CHARGE, &percent) < 0) {
        return false;
    }
    int32_t millivolts = voltage.val1 * 1000 + voltage.val2 / 1000;
    power->battery_mv = CLAMP(millivolts, 0, UINT16_MAX);
    power->battery_percent = CLAMP(percent.val1, 0, 100);
    return true;
}

static void update_telemetry(struct k_work *work) {
    (void)work;
    struct om_power_state next;
    k_mutex_lock(&open_micro_service_lock, K_FOREVER);
    next = service.power;
    k_mutex_unlock(&open_micro_service_lock);

    int charge_level = gpio_pin_get_dt(&charge_status);
    if (charge_level >= 0) next.charging = next.usb_power && charge_level > 0;
    (void)sample_battery(&next);

    k_mutex_lock(&open_micro_service_lock, K_FOREVER);
    om_service_set_power(&service, next);
    k_mutex_unlock(&open_micro_service_lock);
    open_micro_publish_telemetry();
    k_work_reschedule(&telemetry_work,
                      K_SECONDS(CONFIG_OPEN_MICRO_TELEMETRY_INTERVAL_S));
}

static void update_frame(struct k_work *work) {
    (void)work;
    struct om_rgb frame[OM_LED_COUNT];
    int charge_level = gpio_pin_get_dt(&charge_status);
    k_mutex_lock(&open_micro_service_lock, K_FOREVER);
    om_service_set_time(&service, k_uptime_get());
    if (charge_level >= 0) {
        service.power.charging = service.power.usb_power && charge_level > 0;
    }
    om_render_frame(&service, frame);
    bool should_sleep = om_service_should_sleep(&service);
    k_mutex_unlock(&open_micro_service_lock);

    if (should_sleep && !sleeping) {
        sleeping = true;
        set_led_rail(false);
        if (zmk_pm_suspend_devices() == 0) {
            sys_poweroff();
        }
        zmk_pm_resume_devices();
        k_mutex_lock(&open_micro_service_lock, K_FOREVER);
        service.last_activity_ms = service.now_ms;
        k_mutex_unlock(&open_micro_service_lock);
        sleeping = false;
    }
    k_work_reschedule(&frame_work, K_MSEC(1000 / CONFIG_OPEN_MICRO_FRAME_HZ));
}

static void apply_usb_state(enum zmk_usb_conn_state state) {
    switch (state) {
    case ZMK_USB_CONN_NONE:
        open_micro_usb_disconnected();
        break;
    case ZMK_USB_CONN_POWERED:
        open_micro_usb_configured(false);
        k_mutex_lock(&open_micro_service_lock, K_FOREVER);
        om_service_disconnect(&service);
        k_mutex_unlock(&open_micro_service_lock);
        break;
    case ZMK_USB_CONN_HID:
        open_micro_usb_configured(true);
        break;
    }
}

static int usb_state_listener(const zmk_event_t *event_header) {
    const struct zmk_usb_conn_state_changed *event =
        as_zmk_usb_conn_state_changed(event_header);
    if (event == NULL) return ZMK_EV_EVENT_BUBBLE;
    apply_usb_state(event->conn_state);
    return ZMK_EV_EVENT_BUBBLE;
}
ZMK_LISTENER(open_micro_power, usb_state_listener);
ZMK_SUBSCRIPTION(open_micro_power, zmk_usb_conn_state_changed);

static int power_init(void) {
    if (!device_is_ready(strip) || !device_is_ready(battery) ||
        !device_is_ready(led_enable.port) || !device_is_ready(charge_status.port) ||
        !device_is_ready(mode0.port) || !device_is_ready(mode1.port)) {
        return -ENODEV;
    }
    int result = gpio_pin_configure_dt(&led_enable, GPIO_OUTPUT_INACTIVE);
    if (result < 0) return result;
    result = gpio_pin_configure_dt(&mode0, GPIO_OUTPUT_INACTIVE);
    if (result < 0) return result;
    result = gpio_pin_configure_dt(&mode1, GPIO_OUTPUT_INACTIVE);
    if (result < 0) return result;
    result = gpio_pin_configure_dt(&charge_status, GPIO_INPUT);
    if (result < 0) return result;
    k_work_init_delayable(&frame_work, update_frame);
    k_work_init_delayable(&telemetry_work, update_telemetry);
    apply_usb_state(zmk_usb_get_conn_state());
    k_work_schedule(&frame_work, K_NO_WAIT);
    schedule_telemetry_now();
    return 0;
}
SYS_INIT(power_init, APPLICATION, 91);
#endif
