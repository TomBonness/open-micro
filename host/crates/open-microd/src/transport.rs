// SPDX-FileCopyrightText: 2026 Open Micro Contributors
// SPDX-License-Identifier: Apache-2.0

use anyhow::{Context, Result, anyhow, bail};
use btleplug::{
    api::{Central, CharPropFlags, Manager as _, Peripheral as _, ScanFilter, WriteType},
    platform::Manager,
};
use futures::StreamExt;
use hidapi::HidApi;
use open_micro_protocol::{
    BLE_INFO_UUID, BLE_NOTIFY_UUID, BLE_SERVICE_UUID, BLE_WRITE_UUID, CAPABILITY_BLE,
    CAPABILITY_RGB, CONTROLS, LED_COUNT, PACKET_SIZE, PROTOCOL_MAJOR, PROTOCOL_MINOR, Packet,
    USB_PID, USB_REPORT_ID, USB_USAGE, USB_USAGE_PAGE, USB_VID,
};
use rand::random_range;
use std::{
    net::SocketAddr,
    sync::mpsc as std_mpsc,
    thread,
    time::{Duration, Instant},
};
use tokio::{
    io::{AsyncReadExt, AsyncWriteExt},
    net::TcpStream,
    sync::{broadcast, mpsc, oneshot},
    time,
};
use uuid::Uuid;

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum TransportMode {
    Auto,
    Usb,
    Ble,
    Sim,
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum TransportKind {
    Usb,
    Ble,
    Sim,
}

impl TransportKind {
    pub const fn name(self) -> &'static str {
        match self {
            Self::Usb => "usb",
            Self::Ble => "ble",
            Self::Sim => "sim",
        }
    }
}

#[derive(Clone, Debug)]
pub enum DeviceEvent {
    Connected(TransportKind),
    Disconnected,
    Packet(Packet),
    Fault(String),
}

#[derive(Clone)]
pub struct TransportHandle {
    commands: mpsc::Sender<Packet>,
}

impl TransportHandle {
    pub async fn send(&self, packet: Packet) -> Result<()> {
        self.commands
            .send(packet)
            .await
            .context("transport manager stopped")
    }
}

pub fn spawn(
    mode: TransportMode,
    sim_addr: SocketAddr,
) -> (TransportHandle, broadcast::Receiver<DeviceEvent>) {
    let (commands, command_rx) = mpsc::channel(128);
    let (events, initial_events) = broadcast::channel(256);
    tokio::spawn(async move {
        manager_loop(mode, sim_addr, command_rx, events).await;
    });
    (TransportHandle { commands }, initial_events)
}

async fn manager_loop(
    mode: TransportMode,
    sim_addr: SocketAddr,
    mut commands: mpsc::Receiver<Packet>,
    events: broadcast::Sender<DeviceEvent>,
) {
    let mut delay = Duration::from_millis(250);
    while !commands.is_closed() {
        while commands.try_recv().is_ok() {}
        let started = Instant::now();
        let result = match mode {
            TransportMode::Sim => run_sim(sim_addr, &mut commands, &events).await,
            TransportMode::Usb => run_usb(&mut commands, &events).await,
            TransportMode::Ble => run_ble(&mut commands, &events, false).await,
            TransportMode::Auto => {
                if usb_exists().await {
                    run_usb(&mut commands, &events).await
                } else {
                    run_ble(&mut commands, &events, true).await
                }
            }
        };
        if commands.is_closed() {
            break;
        }
        let _ = events.send(DeviceEvent::Disconnected);
        if let Err(error) = result {
            let _ = events.send(DeviceEvent::Fault(error.to_string()));
        }
        if started.elapsed() >= Duration::from_secs(60) {
            delay = Duration::from_millis(250);
        }
        let jitter = random_range(80_u64..=120);
        time::sleep(delay.mul_f64(jitter as f64 / 100.0)).await;
        delay = next_backoff(delay);
    }
}

pub fn next_backoff(current: Duration) -> Duration {
    current.saturating_mul(2).min(Duration::from_secs(30))
}

pub const fn preferred_transport(usb: bool, ble: bool) -> Option<TransportKind> {
    if usb {
        Some(TransportKind::Usb)
    } else if ble {
        Some(TransportKind::Ble)
    } else {
        None
    }
}

async fn run_sim(
    addr: SocketAddr,
    commands: &mut mpsc::Receiver<Packet>,
    events: &broadcast::Sender<DeviceEvent>,
) -> Result<()> {
    let stream = time::timeout(Duration::from_secs(2), TcpStream::connect(addr))
        .await
        .context("simulator connect timeout")??;
    stream.set_nodelay(true)?;
    let (mut reader, mut writer) = stream.into_split();
    let _ = events.send(DeviceEvent::Connected(TransportKind::Sim));
    loop {
        let mut frame = [0; PACKET_SIZE];
        tokio::select! {
            command = commands.recv() => {
                let Some(command) = command else { return Ok(()) };
                writer.write_all(&command.encode()).await?;
            }
            read = reader.read_exact(&mut frame) => {
                read?;
                let packet = Packet::decode(&frame).context("malformed simulator frame")?;
                let _ = events.send(DeviceEvent::Packet(packet));
            }
        }
    }
}

async fn usb_exists() -> bool {
    tokio::task::spawn_blocking(|| {
        HidApi::new().ok().is_some_and(|api| {
            api.device_list().any(|device| {
                device.vendor_id() == USB_VID
                    && device.product_id() == USB_PID
                    && device.usage_page() == USB_USAGE_PAGE
                    && device.usage() == USB_USAGE
            })
        })
    })
    .await
    .unwrap_or(false)
}

async fn run_usb(
    commands: &mut mpsc::Receiver<Packet>,
    events: &broadcast::Sender<DeviceEvent>,
) -> Result<()> {
    let (to_worker, from_async) = std_mpsc::sync_channel::<[u8; PACKET_SIZE]>(64);
    let (to_async, mut from_worker) = mpsc::channel::<Result<[u8; PACKET_SIZE], String>>(64);
    let (ready_tx, ready_rx) = oneshot::channel();
    thread::Builder::new()
        .name("open-micro-usb".into())
        .spawn(move || usb_worker(from_async, to_async, ready_tx))?;
    ready_rx
        .await
        .context("USB worker exited")?
        .map_err(anyhow::Error::msg)?;
    let _ = events.send(DeviceEvent::Connected(TransportKind::Usb));
    loop {
        tokio::select! {
            command = commands.recv() => {
                let Some(command) = command else { return Ok(()) };
                to_worker.send(command.encode()).map_err(|_| anyhow!("USB worker stopped"))?;
            }
            frame = from_worker.recv() => {
                let Some(frame) = frame else { bail!("USB worker stopped") };
                let packet = Packet::decode(&frame.map_err(anyhow::Error::msg)?).context("malformed USB frame")?;
                let _ = events.send(DeviceEvent::Packet(packet));
            }
        }
    }
}

fn usb_worker(
    commands: std_mpsc::Receiver<[u8; PACKET_SIZE]>,
    frames: mpsc::Sender<Result<[u8; PACKET_SIZE], String>>,
    ready: oneshot::Sender<Result<(), String>>,
) {
    let initialized = (|| -> Result<_> {
        let api = HidApi::new()?;
        let info = api
            .device_list()
            .find(|device| {
                device.vendor_id() == USB_VID
                    && device.product_id() == USB_PID
                    && device.usage_page() == USB_USAGE_PAGE
                    && device.usage() == USB_USAGE
            })
            .context("Open Micro vendor HID not found")?;
        let device = info.open_device(&api)?;
        device.set_blocking_mode(false)?;
        Ok(device)
    })();
    let device = match initialized {
        Ok(device) => {
            let _ = ready.send(Ok(()));
            device
        }
        Err(error) => {
            let _ = ready.send(Err(error.to_string()));
            return;
        }
    };
    let result = (|| -> Result<()> {
        loop {
            while let Ok(frame) = commands.try_recv() {
                let mut report = [0_u8; PACKET_SIZE + 1];
                report[0] = USB_REPORT_ID;
                report[1..].copy_from_slice(&frame);
                let count = device.write(&report)?;
                if count != report.len() {
                    bail!("short USB write: {count}");
                }
            }
            let mut report = [0_u8; PACKET_SIZE + 1];
            let count = device.read_timeout(&mut report, 25)?;
            if count == 0 {
                continue;
            }
            let frame = if count == PACKET_SIZE + 1 && report[0] == USB_REPORT_ID {
                <[u8; PACKET_SIZE]>::try_from(&report[1..]).expect("fixed HID report")
            } else if count == PACKET_SIZE {
                <[u8; PACKET_SIZE]>::try_from(&report[..PACKET_SIZE]).expect("fixed HID report")
            } else {
                bail!("unexpected USB report length: {count}");
            };
            frames
                .blocking_send(Ok(frame))
                .map_err(|_| anyhow!("daemon stopped"))?;
        }
    })();
    if let Err(error) = result {
        let _ = frames.blocking_send(Err(error.to_string()));
    }
}

async fn run_ble(
    commands: &mut mpsc::Receiver<Packet>,
    events: &broadcast::Sender<DeviceEvent>,
    prefer_usb: bool,
) -> Result<()> {
    let manager = Manager::new().await?;
    let adapters = manager.adapters().await?;
    let service_uuid = Uuid::parse_str(BLE_SERVICE_UUID)?;
    let write_uuid = Uuid::parse_str(BLE_WRITE_UUID)?;
    let notify_uuid = Uuid::parse_str(BLE_NOTIFY_UUID)?;
    let info_uuid = Uuid::parse_str(BLE_INFO_UUID)?;
    for adapter in &adapters {
        adapter
            .start_scan(ScanFilter {
                services: vec![service_uuid],
            })
            .await?;
    }
    time::sleep(Duration::from_secs(2)).await;
    let mut selected = None;
    for adapter in adapters {
        for peripheral in adapter.peripherals().await? {
            let properties = peripheral.properties().await?;
            if properties
                .as_ref()
                .is_some_and(|value| value.services.contains(&service_uuid))
            {
                selected = Some(peripheral);
                break;
            }
        }
        if selected.is_some() {
            break;
        }
    }
    let peripheral = selected.context("Open Micro BLE service not found")?;
    peripheral.connect().await?;
    peripheral.discover_services().await?;
    let write = peripheral
        .characteristics()
        .into_iter()
        .find(|value| {
            value.uuid == write_uuid
                && value
                    .properties
                    .intersects(CharPropFlags::WRITE | CharPropFlags::WRITE_WITHOUT_RESPONSE)
        })
        .context("BLE write characteristic missing")?;
    let write_type = if write
        .properties
        .contains(CharPropFlags::WRITE_WITHOUT_RESPONSE)
    {
        WriteType::WithoutResponse
    } else {
        WriteType::WithResponse
    };
    let notify = peripheral
        .characteristics()
        .into_iter()
        .find(|value| value.uuid == notify_uuid && value.properties.contains(CharPropFlags::NOTIFY))
        .context("BLE notify characteristic missing")?;
    let info = peripheral
        .characteristics()
        .into_iter()
        .find(|value| value.uuid == info_uuid && value.properties.contains(CharPropFlags::READ))
        .context("BLE info characteristic missing")?;
    let identity = peripheral
        .read(&info)
        .await
        .context("read encrypted BLE identity; pair the device first")?;
    validate_ble_identity(&identity)?;
    peripheral.subscribe(&notify).await?;
    let mut notifications = peripheral.notifications().await?;
    let _ = events.send(DeviceEvent::Connected(TransportKind::Ble));
    let mut usb_check = time::interval(Duration::from_secs(1));
    loop {
        tokio::select! {
            command = commands.recv() => {
                let Some(command) = command else { return Ok(()) };
                peripheral.write(&write, &command.encode(), write_type).await?;
            }
            notification = notifications.next() => {
                let Some(notification) = notification else { bail!("BLE notifications stopped") };
                if notification.uuid != notify_uuid { continue; }
                let packet = Packet::decode(&notification.value).context("malformed BLE frame")?;
                let _ = events.send(DeviceEvent::Packet(packet));
            }
            _ = usb_check.tick(), if prefer_usb => {
                if usb_exists().await {
                    bail!("USB transport became available");
                }
            }
        }
    }
}

fn validate_ble_identity(value: &[u8]) -> Result<()> {
    if value.len() != 16 {
        bail!("BLE identity must contain exactly 16 bytes");
    }
    let capabilities = u32::from_le_bytes([value[5], value[6], value[7], value[8]]);
    if value[0] != PROTOCOL_MAJOR
        || value[1] < PROTOCOL_MINOR
        || value[9] as usize != CONTROLS.len()
        || value[10] != LED_COUNT
        || value[15] as usize != PACKET_SIZE
        || capabilities & (CAPABILITY_RGB | CAPABILITY_BLE) != (CAPABILITY_RGB | CAPABILITY_BLE)
    {
        bail!("BLE identity does not match the canonical Open Micro contract");
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn usb_precedes_ble_and_backoff_caps() {
        assert_eq!(preferred_transport(true, true), Some(TransportKind::Usb));
        assert_eq!(preferred_transport(false, true), Some(TransportKind::Ble));
        let mut delay = Duration::from_millis(250);
        for _ in 0..20 {
            delay = next_backoff(delay);
        }
        assert_eq!(delay, Duration::from_secs(30));
    }

    #[tokio::test]
    async fn initial_receiver_observes_fast_simulator_connection() {
        let device_reservation = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
        let device_addr = device_reservation.local_addr().unwrap();
        let control_reservation = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
        let control_addr = control_reservation.local_addr().unwrap();
        drop((device_reservation, control_reservation));

        let simulator =
            tokio::spawn(async move { open_micro_sim::run(device_addr, control_addr).await });
        time::timeout(Duration::from_secs(2), async {
            loop {
                if TcpStream::connect(device_addr).await.is_ok() {
                    break;
                }
                time::sleep(Duration::from_millis(5)).await;
            }
        })
        .await
        .expect("simulator did not start");

        let (transport, mut events) = spawn(TransportMode::Sim, device_addr);
        let kind = time::timeout(Duration::from_secs(2), async {
            loop {
                if let DeviceEvent::Connected(kind) = events.recv().await.unwrap() {
                    break kind;
                }
            }
        })
        .await
        .expect("initial receiver missed the connection event");
        assert_eq!(kind, TransportKind::Sim);

        drop(transport);
        simulator.abort();
    }

    #[test]
    fn ble_identity_requires_encrypted_canonical_metadata() {
        let mut identity = [
            PROTOCOL_MAJOR,
            PROTOCOL_MINOR,
            0,
            1,
            0,
            0x3f,
            0,
            0,
            0,
            CONTROLS.len() as u8,
            LED_COUNT,
            250,
            0,
            120,
            0,
            PACKET_SIZE as u8,
        ];
        assert!(validate_ble_identity(&identity).is_ok());
        identity[15] = 32;
        assert!(validate_ble_identity(&identity).is_err());
        identity[15] = PACKET_SIZE as u8;
        identity[0] = 2;
        assert!(validate_ble_identity(&identity).is_err());
    }
}
