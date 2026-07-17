/* SPDX-FileCopyrightText: 2026 Open Micro Contributors
 * SPDX-License-Identifier: Apache-2.0
 */
#include "open_micro_service.h"
#include <string.h>

#ifdef CONFIG_ZEPHYR
#include <zephyr/bluetooth/bluetooth.h>
#include <zephyr/bluetooth/conn.h>
#include <zephyr/bluetooth/gatt.h>
#include <zephyr/bluetooth/uuid.h>
#include <zephyr/device.h>
#include <zephyr/kernel.h>
#include <zephyr/sys/reboot.h>
#include <zephyr/usb/class/usb_hid.h>

#define OM_CAPABILITIES 0x3Fu
#define OM_FIRMWARE_MAJOR 0u
#define OM_FIRMWARE_MINOR 1u
#define OM_FIRMWARE_PATCH 0u

struct om_service service;
K_MUTEX_DEFINE(open_micro_service_lock);
K_MUTEX_DEFINE(open_micro_transport_lock);

static uint8_t ble_value[OM_PACKET_SIZE];
static bool notify_enabled;
static const struct device *usb_hid;
static uint8_t usb_report[OM_PACKET_SIZE + 1] = {OM_USB_REPORT_ID};
static struct k_work_delayable bootloader_work;

#define HID_REPORT_TYPE_MASK 0xFF00
#define HID_REPORT_ID_MASK 0x00FF
#define HID_REPORT_TYPE_INPUT 0x0100
#define HID_REPORT_TYPE_OUTPUT 0x0200

#define OM_UUID_SERVICE BT_UUID_128_ENCODE(0x4f4d0001, 0x7a52, 0x4a4d, 0x894d, 0x4943524f0001)
#define OM_UUID_WRITE   BT_UUID_128_ENCODE(0x4f4d0002, 0x7a52, 0x4a4d, 0x894d, 0x4943524f0001)
#define OM_UUID_NOTIFY  BT_UUID_128_ENCODE(0x4f4d0003, 0x7a52, 0x4a4d, 0x894d, 0x4943524f0001)
#define OM_UUID_INFO    BT_UUID_128_ENCODE(0x4f4d0004, 0x7a52, 0x4a4d, 0x894d, 0x4943524f0001)
static struct bt_uuid_128 service_uuid = BT_UUID_INIT_128(OM_UUID_SERVICE);
static struct bt_uuid_128 write_uuid = BT_UUID_INIT_128(OM_UUID_WRITE);
static struct bt_uuid_128 notify_uuid = BT_UUID_INIT_128(OM_UUID_NOTIFY);
static struct bt_uuid_128 info_uuid = BT_UUID_INIT_128(OM_UUID_INFO);

struct bond_lookup {
    const bt_addr_le_t *address;
    bool found;
};

static void find_bond(const struct bt_bond_info *info, void *user_data) {
    struct bond_lookup *lookup = user_data;
    if (bt_addr_le_cmp(&info->addr, lookup->address) == 0) lookup->found = true;
}

static bool secure_bonded(struct bt_conn *conn) {
    struct bt_conn_info info;
    if (conn == NULL || bt_conn_get_info(conn, &info) < 0 ||
        info.type != BT_CONN_TYPE_LE || info.security.level < BT_SECURITY_L2) {
        return false;
    }
    struct bond_lookup lookup = {.address = info.le.dst};
    bt_foreach_bond(info.id, find_bond, &lookup);
    return lookup.found;
}

static ssize_t write_packet(struct bt_conn *conn, const struct bt_gatt_attr *attr,
                            const void *buffer, uint16_t length, uint16_t offset,
                            uint8_t flags) {
    (void)flags;
    if (!secure_bonded(conn)) return BT_GATT_ERR(BT_ATT_ERR_AUTHENTICATION);
    if (offset != 0 || length != OM_PACKET_SIZE) {
        return BT_GATT_ERR(BT_ATT_ERR_INVALID_ATTRIBUTE_LEN);
    }
    uint8_t response[OM_PACKET_SIZE];
    k_mutex_lock(&open_micro_service_lock, K_FOREVER);
    om_service_set_time(&service, k_uptime_get());
    om_handle_packet(&service, OM_TRANSPORT_BLE, buffer, response);
    k_mutex_unlock(&open_micro_service_lock);

    k_mutex_lock(&open_micro_transport_lock, K_FOREVER);
    memcpy(ble_value, response, sizeof(ble_value));
    if (notify_enabled) {
        (void)bt_gatt_notify(conn, attr + 2, ble_value, sizeof(ble_value));
    }
    k_mutex_unlock(&open_micro_transport_lock);
    return length;
}

static ssize_t read_notify(struct bt_conn *conn, const struct bt_gatt_attr *attr,
                           void *buffer, uint16_t length, uint16_t offset) {
    if (!secure_bonded(conn)) return BT_GATT_ERR(BT_ATT_ERR_AUTHENTICATION);
    k_mutex_lock(&open_micro_transport_lock, K_FOREVER);
    ssize_t result =
        bt_gatt_attr_read(conn, attr, buffer, length, offset, ble_value, sizeof(ble_value));
    k_mutex_unlock(&open_micro_transport_lock);
    return result;
}

static ssize_t read_info(struct bt_conn *conn, const struct bt_gatt_attr *attr,
                         void *buffer, uint16_t length, uint16_t offset) {
    static const uint8_t info[] = {
        OM_PROTOCOL_MAJOR, OM_PROTOCOL_MINOR,
        OM_FIRMWARE_MAJOR, OM_FIRMWARE_MINOR, OM_FIRMWARE_PATCH,
        (uint8_t)OM_CAPABILITIES, 0, 0, 0,
        OM_CONTROL_COUNT, OM_LED_COUNT,
        (uint8_t)CONFIG_OPEN_MICRO_USB_CHARGED_LIMIT_MA,
        (uint8_t)(CONFIG_OPEN_MICRO_USB_CHARGED_LIMIT_MA >> 8),
        (uint8_t)CONFIG_OPEN_MICRO_BATTERY_LIMIT_MA,
        (uint8_t)(CONFIG_OPEN_MICRO_BATTERY_LIMIT_MA >> 8),
        OM_PACKET_SIZE,
    };
    if (!secure_bonded(conn)) return BT_GATT_ERR(BT_ATT_ERR_AUTHENTICATION);
    return bt_gatt_attr_read(conn, attr, buffer, length, offset, info, sizeof(info));
}

static void ccc_changed(const struct bt_gatt_attr *attr, uint16_t value) {
    (void)attr;
    bool enabled = value == BT_GATT_CCC_NOTIFY;
    k_mutex_lock(&open_micro_transport_lock, K_FOREVER);
    notify_enabled = enabled;
    k_mutex_unlock(&open_micro_transport_lock);
    k_mutex_lock(&open_micro_service_lock, K_FOREVER);
    service.vendor_subscribed = enabled;
    if (!enabled) om_service_disconnect(&service);
    k_mutex_unlock(&open_micro_service_lock);
}

BT_GATT_SERVICE_DEFINE(open_micro_gatt,
    BT_GATT_PRIMARY_SERVICE(&service_uuid),
    BT_GATT_CHARACTERISTIC(&write_uuid.uuid,
        BT_GATT_CHRC_WRITE_WITHOUT_RESP | BT_GATT_CHRC_WRITE,
        BT_GATT_PERM_WRITE_ENCRYPT, NULL, write_packet, NULL),
    BT_GATT_CHARACTERISTIC(&notify_uuid.uuid,
        BT_GATT_CHRC_NOTIFY | BT_GATT_CHRC_READ,
        BT_GATT_PERM_READ_ENCRYPT, read_notify, NULL, NULL),
    BT_GATT_CCC(ccc_changed, BT_GATT_PERM_READ_ENCRYPT | BT_GATT_PERM_WRITE_ENCRYPT),
    BT_GATT_CHARACTERISTIC(&info_uuid.uuid, BT_GATT_CHRC_READ,
        BT_GATT_PERM_READ_ENCRYPT, read_info, NULL, NULL)
);

static void ble_disconnected(struct bt_conn *conn, uint8_t reason) {
    (void)conn;
    (void)reason;
    k_mutex_lock(&open_micro_transport_lock, K_FOREVER);
    notify_enabled = false;
    k_mutex_unlock(&open_micro_transport_lock);
    k_mutex_lock(&open_micro_service_lock, K_FOREVER);
    om_service_disconnect(&service);
    k_mutex_unlock(&open_micro_service_lock);
}
BT_CONN_CB_DEFINE(open_micro_conn_callbacks) = {
    .disconnected = ble_disconnected,
};

/* Usage page FF60, usage 61, report ID 05, fixed canonical packet in/out reports. */
static const uint8_t open_micro_hid_report_desc[] = {
    0x06, 0x60, 0xFF, 0x09, 0x61, 0xA1, 0x01, 0x85, OM_USB_REPORT_ID,
    0x15, 0x00, 0x26, 0xFF, 0x00, 0x75, 0x08, 0x95, OM_PACKET_SIZE,
    0x09, 0x61, 0x81, 0x02, 0x09, 0x61, 0x91, 0x02, 0xC0
};

static int send_usb_packet_locked(const uint8_t packet[OM_PACKET_SIZE]) {
    uint32_t bytes_written = 0;
    if (usb_hid == NULL) return -ENODEV;
    usb_report[0] = OM_USB_REPORT_ID;
    memcpy(&usb_report[1], packet, OM_PACKET_SIZE);
    int result =
        hid_int_ep_write(usb_hid, usb_report, sizeof(usb_report), &bytes_written);
    if (result < 0) return result;
    return bytes_written == sizeof(usb_report) ? 0 : -EIO;
}

static int process_usb_report(const uint8_t *report, size_t length,
                              uint8_t response[OM_PACKET_SIZE]) {
    if (length == OM_PACKET_SIZE + 1 && report[0] == OM_USB_REPORT_ID) {
        ++report;
        --length;
    }
    if (length != OM_PACKET_SIZE) return -EINVAL;
    k_mutex_lock(&open_micro_service_lock, K_FOREVER);
    om_service_set_time(&service, k_uptime_get());
    om_handle_packet(&service, OM_TRANSPORT_USB, report, response);
    k_mutex_unlock(&open_micro_service_lock);
    return 0;
}

static int usb_get_report(const struct device *dev, struct usb_setup_packet *setup,
                          int32_t *length, uint8_t **data) {
    (void)dev;
    if ((setup->wValue & HID_REPORT_TYPE_MASK) != HID_REPORT_TYPE_INPUT ||
        (setup->wValue & HID_REPORT_ID_MASK) != OM_USB_REPORT_ID) {
        return -ENOTSUP;
    }
    *length = sizeof(usb_report);
    *data = usb_report;
    return 0;
}

static void enter_bootloader_after_ack(struct k_work *work) {
    (void)work;
    om_platform_enter_bootloader();
}

static int usb_set_report(const struct device *dev, struct usb_setup_packet *setup,
                          int32_t *length, uint8_t **data) {
    (void)dev;
    if ((setup->wValue & HID_REPORT_TYPE_MASK) != HID_REPORT_TYPE_OUTPUT ||
        (setup->wValue & HID_REPORT_ID_MASK) != OM_USB_REPORT_ID) {
        return -ENOTSUP;
    }
    uint8_t response[OM_PACKET_SIZE];
    int result = process_usb_report(*data, (size_t)*length, response);
    if (result < 0) return result;
    k_mutex_lock(&open_micro_service_lock, K_FOREVER);
    bool enter_bootloader = om_service_take_bootloader_request(&service);
    k_mutex_unlock(&open_micro_service_lock);
    k_mutex_lock(&open_micro_transport_lock, K_FOREVER);
    result = send_usb_packet_locked(response);
    k_mutex_unlock(&open_micro_transport_lock);
    if (result == 0 && enter_bootloader) {
        k_work_reschedule(&bootloader_work, K_MSEC(100));
    }
    return result;
}

static const struct hid_ops usb_hid_ops = {
    .get_report = usb_get_report,
    .set_report = usb_set_report,
};

static int open_micro_service_init(void) {
    om_service_init(&service);
    k_work_init_delayable(&bootloader_work, enter_bootloader_after_ack);
    return 0;
}

static int open_micro_usb_init(void) {
    usb_hid = device_get_binding("HID_1");
    if (usb_hid == NULL) return -ENODEV;
    usb_hid_register_device(usb_hid, open_micro_hid_report_desc,
                            sizeof(open_micro_hid_report_desc), &usb_hid_ops);
    return usb_hid_init(usb_hid);
}

static void publish_packet(const uint8_t packet[OM_PACKET_SIZE]) {
    k_mutex_lock(&open_micro_transport_lock, K_FOREVER);
    (void)send_usb_packet_locked(packet);
    memcpy(ble_value, packet, sizeof(ble_value));
    if (notify_enabled) {
        (void)bt_gatt_notify(NULL, &open_micro_gatt.attrs[4], ble_value, sizeof(ble_value));
    }
    k_mutex_unlock(&open_micro_transport_lock);
}

void open_micro_publish_control(uint8_t control, uint8_t event_type, int16_t value) {
    uint8_t packet[OM_PACKET_SIZE];
    k_mutex_lock(&open_micro_service_lock, K_FOREVER);
    om_service_set_time(&service, k_uptime_get());
    if (event_type == OM_EVENT_PRESS || event_type == OM_EVENT_RELEASE) {
        om_service_key_activity(&service, control, event_type == OM_EVENT_PRESS);
    } else {
        service.last_activity_ms = service.now_ms;
    }
    om_encode_control_event(++service.sequence, control, event_type, value, packet);
    k_mutex_unlock(&open_micro_service_lock);
    publish_packet(packet);
}

void open_micro_publish_telemetry(void) {
    uint8_t packet[OM_PACKET_SIZE];
    k_mutex_lock(&open_micro_service_lock, K_FOREVER);
    om_encode_telemetry(++service.sequence, &service.power, packet);
    k_mutex_unlock(&open_micro_service_lock);
    publish_packet(packet);
}

void om_platform_enter_bootloader(void) {
    NRF_POWER->GPREGRET = 0x57u;
    __DSB();
    __ISB();
    sys_reboot(SYS_REBOOT_COLD);
}

SYS_INIT(open_micro_service_init, APPLICATION, 80);
SYS_INIT(open_micro_usb_init, APPLICATION, CONFIG_ZMK_USB_HID_INIT_PRIORITY);

#endif /* CONFIG_ZEPHYR */
