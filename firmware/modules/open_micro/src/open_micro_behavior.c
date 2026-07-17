/* SPDX-FileCopyrightText: 2026 Open Micro Contributors
 * SPDX-License-Identifier: Apache-2.0
 */
#define DT_DRV_COMPAT zmk_behavior_open_micro

#include "open_micro_service.h"
#include <errno.h>
#include <string.h>

#ifdef CONFIG_ZEPHYR
#include <drivers/behavior.h>
#include <zephyr/device.h>
#include <zephyr/kernel.h>
#include <zephyr/logging/log.h>
#include <zephyr/settings/settings.h>
#include <zephyr/sys/util.h>
#include <zmk/behavior.h>
#include <zmk/ble.h>
#include <zmk/keymap.h>

LOG_MODULE_DECLARE(zmk, CONFIG_ZMK_LOG_LEVEL);

#define OM_PROFILE_VERSION 1u

extern struct om_service service;
extern struct k_mutex open_micro_service_lock;

enum {
    OM_ACTION_TOUCH = 0,
    OM_ACTION_BRIGHTNESS = 1,
    OM_ACTION_EFFECT = 2,
    OM_ACTION_BOND_CLEAR = 3,
};
struct om_behavior_config {
    uint8_t action;
};
struct om_persisted_profile {
    uint8_t version;
    uint8_t enabled;
    struct om_effect_state local[OM_LED_COUNT];
};
static int64_t touch_started;
static int64_t bond_clear_started;

static bool profile_state_valid(const struct om_effect_state *state) {
    if (state->effect > OM_EFFECT_RAINBOW) return false;
    bool animated = state->effect >= OM_EFFECT_BREATHE;
    if (animated && (state->period_ms < 100u || state->period_ms > 60000u)) return false;
    if (!animated && state->period_ms != 0u) return false;
    if (state->effect != OM_EFFECT_PULSE &&
        (state->secondary.r != 0 || state->secondary.g != 0 || state->secondary.b != 0)) {
        return false;
    }
    return true;
}

static int save_profile(void) {
    struct om_persisted_profile profile = {
        .version = OM_PROFILE_VERSION,
    };
    k_mutex_lock(&open_micro_service_lock, K_FOREVER);
    profile.enabled = service.local_enabled;
    memcpy(profile.local, service.local, sizeof(profile.local));
    k_mutex_unlock(&open_micro_service_lock);
    int result = settings_save_one("open_micro/profile", &profile, sizeof(profile));
    if (result < 0) LOG_ERR("Failed to save Open Micro profile: %d", result);
    return result;
}

static int load_profile(const char *name, size_t length, settings_read_cb read_cb,
                        void *cb_arg) {
    if (strcmp(name, "profile") != 0 || length != sizeof(struct om_persisted_profile)) {
        return -ENOENT;
    }
    struct om_persisted_profile profile;
    int result = read_cb(cb_arg, &profile, sizeof(profile));
    if (result < 0) return result;
    if ((size_t)result != sizeof(profile) || profile.version != OM_PROFILE_VERSION ||
        profile.enabled > 1u) {
        return -EINVAL;
    }
    for (size_t index = 0; index < OM_LED_COUNT; ++index) {
        if (!profile_state_valid(&profile.local[index])) return -EINVAL;
    }
    k_mutex_lock(&open_micro_service_lock, K_FOREVER);
    service.local_enabled = profile.enabled != 0;
    memcpy(service.local, profile.local, sizeof(service.local));
    k_mutex_unlock(&open_micro_service_lock);
    return 0;
}
SETTINGS_STATIC_HANDLER_DEFINE(open_micro_profile, "open_micro", NULL, load_profile, NULL, NULL);

static int on_pressed(struct zmk_behavior_binding *binding,
                      struct zmk_behavior_binding_event event) {
    const struct device *device = zmk_behavior_get_binding(binding->behavior_dev);
    const struct om_behavior_config *config = device->config;
    (void)event;
    if (config->action == OM_ACTION_TOUCH) {
        touch_started = k_uptime_get();
        zmk_keymap_layer_activate(1);
    } else if (config->action == OM_ACTION_BRIGHTNESS) {
        int delta = (int32_t)binding->param1 < 0 ? -16 : 16;
        k_mutex_lock(&open_micro_service_lock, K_FOREVER);
        for (size_t index = 0; index < OM_LED_COUNT; ++index) {
            int value = service.local[index].brightness + delta;
            service.local[index].brightness = CLAMP(value, 0, 255);
        }
        k_mutex_unlock(&open_micro_service_lock);
        (void)save_profile();
    } else if (config->action == OM_ACTION_EFFECT) {
        k_mutex_lock(&open_micro_service_lock, K_FOREVER);
        for (size_t index = 0; index < OM_LED_COUNT; ++index) {
            uint8_t next = service.local[index].effect + 1;
            if (next > OM_EFFECT_RAINBOW) next = OM_EFFECT_OFF;
            service.local[index].effect = next;
            service.local[index].period_ms = next >= OM_EFFECT_BREATHE ? 1400 : 0;
            service.local[index].secondary = (struct om_rgb){0, 0, 0};
        }
        k_mutex_unlock(&open_micro_service_lock);
        (void)save_profile();
    } else if (config->action == OM_ACTION_BOND_CLEAR) {
        bond_clear_started = k_uptime_get();
    }
    return ZMK_BEHAVIOR_OPAQUE;
}

static int on_released(struct zmk_behavior_binding *binding,
                       struct zmk_behavior_binding_event event) {
    const struct device *device = zmk_behavior_get_binding(binding->behavior_dev);
    const struct om_behavior_config *config = device->config;
    (void)event;
    if (config->action == OM_ACTION_TOUCH) {
        zmk_keymap_layer_deactivate(1);
        if (k_uptime_get() - touch_started < 500) {
            k_mutex_lock(&open_micro_service_lock, K_FOREVER);
            service.local_enabled = !service.local_enabled;
            k_mutex_unlock(&open_micro_service_lock);
            (void)save_profile();
        }
    } else if (config->action == OM_ACTION_BOND_CLEAR) {
        if (bond_clear_started != 0 && k_uptime_get() - bond_clear_started >= 3000) {
            zmk_ble_clear_bonds();
        }
        bond_clear_started = 0;
    }
    return ZMK_BEHAVIOR_OPAQUE;
}

static const struct behavior_driver_api api = {
    .binding_pressed = on_pressed,
    .binding_released = on_released,
    .locality = BEHAVIOR_LOCALITY_EVENT_SOURCE,
};
#define OM_BEHAVIOR(n) \
    static const struct om_behavior_config config_##n = {.action = DT_INST_PROP(n, action)}; \
    BEHAVIOR_DT_INST_DEFINE(n, NULL, NULL, NULL, &config_##n, POST_KERNEL, \
                            CONFIG_KERNEL_INIT_PRIORITY_DEFAULT, &api);
DT_INST_FOREACH_STATUS_OKAY(OM_BEHAVIOR)
#endif
