// SPDX-FileCopyrightText: 2026 Open Micro Contributors
// SPDX-License-Identifier: Apache-2.0

pub mod arbiter;
pub mod ipc;
pub mod state;
pub mod transport;

use anyhow::Result;
use arbiter::Arbiter;
use ipc::ConnectionEvent;
use open_micro_protocol::{
    AckStatus, CAPABILITY_BLE, CAPABILITY_BOOTLOADER, CAPABILITY_RGB, CAPABILITY_USB, CONTROLS,
    ClientKind, ClientRef, ControlEvent, DeviceInfo, DeviceState, Effect, ErrorMessage, EventType,
    HostState, IPC_VERSION, IpcMessage, LED_COUNT, LedRequest, MessageType, PROTOCOL_MINOR, Packet,
    Registered, Rgb, Selected,
};
use state::{FirmwareMetadata, HostProfile, PersistentState};
use std::{
    collections::{HashMap, HashSet},
    net::SocketAddr,
    path::{Path, PathBuf},
    str::FromStr,
    time::{Duration, Instant},
};
use tokio::sync::mpsc;
use transport::{DeviceEvent, TransportHandle, TransportKind, TransportMode};

const ACK_TIMEOUT_MS: u64 = 2_000;

#[derive(Clone, Debug)]
struct DesiredLed {
    effect: Effect,
    primary: Rgb,
    secondary: Rgb,
    period_ms: u16,
    brightness: u8,
    expires_ms: Option<u64>,
}

impl DesiredLed {
    fn state(state: HostState, profile: &HostProfile) -> Self {
        let request = profile
            .entry(state)
            .led(0, 1)
            .expect("persistent profile was validated during load");
        Self {
            effect: request.effect,
            primary: request.primary,
            secondary: request.secondary,
            period_ms: request.period_ms,
            brightness: request.brightness,
            expires_ms: None,
        }
    }
}

#[derive(Clone, Copy, Debug)]
struct PendingCommand {
    kind: u8,
    control: Option<u8>,
    connection: Option<u64>,
    sent_ms: u64,
}

#[derive(Clone, Debug, Default)]
struct CurrentDevice {
    connected: bool,
    transport: Option<TransportKind>,
    info: Option<DeviceInfo>,
    battery_percent: Option<u8>,
    charging: bool,
}

pub async fn run(endpoint: &Path, mode: TransportMode, sim_addr: SocketAddr) -> Result<()> {
    let state_path = state::default_path();
    run_with_state(endpoint, mode, sim_addr, &state_path).await
}

pub async fn run_with_state(
    endpoint: &Path,
    mode: TransportMode,
    sim_addr: SocketAddr,
    state_path: &Path,
) -> Result<()> {
    let persistent_state = state::load(state_path)?;
    let (transport, device_events) = transport::spawn(mode, sim_addr);
    let ipc = ipc::serve(endpoint).await?;
    Daemon::new(transport, persistent_state, state_path.to_path_buf())
        .run(ipc, device_events)
        .await
}

struct Daemon {
    transport: TransportHandle,
    arbiter: Arbiter,
    connections: HashMap<u64, mpsc::Sender<IpcMessage>>,
    connection_clients: HashMap<u64, HashSet<String>>,
    client_connection: HashMap<String, u64>,
    custom_leds: HashMap<u8, DesiredLed>,
    pending: HashMap<u8, PendingCommand>,
    suppressed_leds: HashSet<u8>,
    device: CurrentDevice,
    state: PersistentState,
    state_path: PathBuf,
    sequence: u8,
    started: Instant,
    last_refresh_ms: u64,
}

impl Daemon {
    fn new(transport: TransportHandle, state: PersistentState, state_path: PathBuf) -> Self {
        Self {
            transport,
            arbiter: Arbiter::default(),
            connections: HashMap::new(),
            connection_clients: HashMap::new(),
            client_connection: HashMap::new(),
            custom_leds: HashMap::new(),
            pending: HashMap::new(),
            suppressed_leds: HashSet::new(),
            device: CurrentDevice::default(),
            state,
            state_path,
            sequence: 0,
            started: Instant::now(),
            last_refresh_ms: 0,
        }
    }

    async fn run(
        mut self,
        mut ipc_events: mpsc::Receiver<ConnectionEvent>,
        mut device_events: tokio::sync::broadcast::Receiver<DeviceEvent>,
    ) -> Result<()> {
        let mut tick = tokio::time::interval(Duration::from_millis(250));
        tick.set_missed_tick_behavior(tokio::time::MissedTickBehavior::Skip);
        loop {
            tokio::select! {
                event = ipc_events.recv() => {
                    let Some(event) = event else { break };
                    self.handle_ipc(event).await;
                }
                event = device_events.recv() => {
                    match event {
                        Ok(event) => self.handle_device(event).await,
                        Err(tokio::sync::broadcast::error::RecvError::Lagged(_)) => continue,
                        Err(tokio::sync::broadcast::error::RecvError::Closed) => break,
                    }
                }
                _ = tick.tick() => self.tick().await,
            }
        }
        Ok(())
    }

    fn now_ms(&self) -> u64 {
        self.started
            .elapsed()
            .as_millis()
            .try_into()
            .unwrap_or(u64::MAX)
    }

    async fn handle_ipc(&mut self, event: ConnectionEvent) {
        match event {
            ConnectionEvent::Opened { id, sender } => {
                self.connections.insert(id, sender);
                self.connection_clients.entry(id).or_default();
                self.send_to(id, self.device_message()).await;
            }
            ConnectionEvent::Closed { id } => {
                self.connections.remove(&id);
                let clients = self.connection_clients.remove(&id).unwrap_or_default();
                for client in clients {
                    self.client_connection.remove(&client);
                    if let Some(slot) = self.arbiter.unregister(&client) {
                        self.suppressed_leds.remove(&slot);
                        self.release(slot, None).await;
                    }
                }
                self.refresh_all().await;
            }
            ConnectionEvent::Message { id, message } => self.handle_message(id, message).await,
        }
    }

    async fn handle_message(&mut self, connection: u64, message: IpcMessage) {
        let now = self.now_ms();
        if let Some(clients) = self.connection_clients.get(&connection) {
            for client in clients {
                self.arbiter.heartbeat(client, now);
            }
        }
        match message {
            IpcMessage::Register(value) => {
                if let Some(previous) = self
                    .client_connection
                    .insert(value.client_id.clone(), connection)
                {
                    if previous != connection {
                        if let Some(clients) = self.connection_clients.get_mut(&previous) {
                            clients.remove(&value.client_id);
                        }
                    }
                }
                self.connection_clients
                    .entry(connection)
                    .or_default()
                    .insert(value.client_id.clone());
                let slot =
                    self.arbiter
                        .register(value.client_id.clone(), value.label, value.kind, now);
                if let Some(slot) = slot {
                    self.suppressed_leds.remove(&slot);
                }
                self.send_to(
                    connection,
                    IpcMessage::Registered(Registered {
                        v: IPC_VERSION,
                        client_id: value.client_id,
                        slot,
                    }),
                )
                .await;
                self.refresh_all().await;
            }
            IpcMessage::Unregister(ClientRef { client_id, .. }) => {
                if self.owns(connection, &client_id) {
                    self.client_connection.remove(&client_id);
                    if let Some(clients) = self.connection_clients.get_mut(&connection) {
                        clients.remove(&client_id);
                    }
                    if let Some(slot) = self.arbiter.unregister(&client_id) {
                        self.suppressed_leds.remove(&slot);
                        self.release(slot, None).await;
                        self.send_visual(slot, self.state.settings.device_lease_seconds)
                            .await;
                    }
                } else {
                    self.error(
                        connection,
                        "not_registered",
                        "client is not registered on this connection",
                    )
                    .await;
                }
            }
            IpcMessage::Heartbeat(ClientRef { client_id, .. }) => {
                if !self.owns(connection, &client_id) || !self.arbiter.heartbeat(&client_id, now) {
                    self.error(
                        connection,
                        "not_registered",
                        "client is not registered on this connection",
                    )
                    .await;
                }
            }
            IpcMessage::AgentState(value) => {
                if !self.owns(connection, &value.client_id) {
                    self.error(
                        connection,
                        "not_registered",
                        "client is not registered on this connection",
                    )
                    .await;
                    return;
                }
                if self
                    .arbiter
                    .client(&value.client_id)
                    .is_some_and(|client| client.kind != ClientKind::Agent)
                {
                    self.error(
                        connection,
                        "wrong_kind",
                        "agent_state requires a client registered as agent",
                    )
                    .await;
                    return;
                }
                if let Some(slot) =
                    self.arbiter
                        .set_state(&value.client_id, value.state, value.detail, now)
                {
                    self.suppressed_leds.remove(&slot);
                    self.send_visual(slot, self.state.settings.device_lease_seconds)
                        .await;
                    self.send_to(
                        connection,
                        IpcMessage::Registered(Registered {
                            v: IPC_VERSION,
                            client_id: value.client_id,
                            slot: Some(slot),
                        }),
                    )
                    .await;
                }
            }
            IpcMessage::SubscribeControls(value) => {
                if !self.owns(connection, &value.client_id)
                    || !self.arbiter.subscribe(&value.client_id, value.enabled, now)
                {
                    self.error(
                        connection,
                        "not_registered",
                        "client is not registered on this connection",
                    )
                    .await;
                }
            }
            IpcMessage::SetLed(value) => {
                if !self.connection_can_control(connection) {
                    self.error(
                        connection,
                        "not_authorized",
                        "set_led requires a producer or cli registration",
                    )
                    .await;
                    return;
                }
                if !self.device.connected {
                    self.error(
                        connection,
                        "device_unavailable",
                        "no validated device is connected",
                    )
                    .await;
                    return;
                }
                let effect = match Effect::from_str(&value.effect) {
                    Ok(value) => value,
                    Err(error) => {
                        self.error(connection, "invalid_led", &error.to_string())
                            .await;
                        return;
                    }
                };
                let primary = match Rgb::from_str(&value.primary) {
                    Ok(value) => value,
                    Err(error) => {
                        self.error(connection, "invalid_led", &error.to_string())
                            .await;
                        return;
                    }
                };
                let secondary = match value
                    .secondary
                    .as_deref()
                    .unwrap_or("#000000")
                    .parse::<Rgb>()
                {
                    Ok(value) => value,
                    Err(error) => {
                        self.error(connection, "invalid_led", &error.to_string())
                            .await;
                        return;
                    }
                };
                let expires_ms =
                    (value.ttl_seconds != 0).then_some(now + u64::from(value.ttl_seconds) * 1000);
                let led = DesiredLed {
                    effect,
                    primary,
                    secondary,
                    period_ms: value.period_ms,
                    brightness: value.brightness,
                    expires_ms,
                };
                if Packet::set_led(
                    0,
                    LedRequest {
                        control: value.control,
                        effect,
                        primary,
                        secondary,
                        period_ms: value.period_ms,
                        brightness: value.brightness,
                        ttl_seconds: value.ttl_seconds,
                    },
                )
                .is_err()
                {
                    self.error(
                        connection,
                        "invalid_led",
                        "effect, period, or secondary color is outside the protocol contract",
                    )
                    .await;
                    return;
                }
                self.suppressed_leds.remove(&value.control);
                self.custom_leds.insert(value.control, led);
                self.send_led(value.control, value.ttl_seconds, Some(connection))
                    .await;
            }
            IpcMessage::ReleaseLed(value) => {
                if !self.connection_can_control(connection) {
                    self.error(
                        connection,
                        "not_authorized",
                        "release_led requires a producer or cli registration",
                    )
                    .await;
                    return;
                }
                self.suppressed_leds.remove(&value.control);
                self.custom_leds.remove(&value.control);
                self.release(value.control, Some(connection)).await;
                self.send_visual(value.control, self.state.settings.device_lease_seconds)
                    .await;
            }
            IpcMessage::Bootloader(_) => {
                if !self.connection_can_control(connection) {
                    self.error(
                        connection,
                        "not_authorized",
                        "bootloader requires a producer or cli registration",
                    )
                    .await;
                    return;
                }
                if !self.device.connected || self.device.transport != Some(TransportKind::Usb) {
                    self.error(
                        connection,
                        "usb_required",
                        "bootloader entry is allowed only over USB",
                    )
                    .await;
                } else if self
                    .device
                    .info
                    .is_some_and(|info| info.capabilities & CAPABILITY_BOOTLOADER == 0)
                {
                    self.error(
                        connection,
                        "unsupported",
                        "connected firmware does not advertise bootloader support",
                    )
                    .await;
                } else if let Some(sequence) = self.next_sequence() {
                    self.transmit(Packet::enter_bootloader(sequence), Some(connection))
                        .await;
                } else {
                    self.error(
                        connection,
                        "device_busy",
                        "all packet sequences are pending",
                    )
                    .await;
                }
            }
            IpcMessage::Registered(_)
            | IpcMessage::DeviceState(_)
            | IpcMessage::ControlEvent(_)
            | IpcMessage::Selected(_)
            | IpcMessage::Error(_) => {
                self.error(
                    connection,
                    "wrong_direction",
                    "daemon messages cannot be sent by clients",
                )
                .await;
            }
        }
    }

    async fn handle_device(&mut self, event: DeviceEvent) {
        match event {
            DeviceEvent::Connected(kind) => {
                let changed = self.device.connected || self.device.transport != Some(kind);
                self.device.connected = false;
                self.device.transport = Some(kind);
                self.device.info = None;
                self.device.battery_percent = None;
                self.device.charging = false;
                self.fail_pending("device_reconnected", "device transport reconnected")
                    .await;
                if changed {
                    self.broadcast(self.device_message()).await;
                }
                self.request_info().await;
            }
            DeviceEvent::Disconnected => {
                let changed = self.device.connected || self.device.transport.is_some();
                self.device = CurrentDevice::default();
                self.fail_pending(
                    "device_disconnected",
                    "device disconnected before acknowledgement",
                )
                .await;
                self.custom_leds.retain(|_, led| led.expires_ms.is_some());
                if changed {
                    self.broadcast(self.device_message()).await;
                }
            }
            DeviceEvent::Fault(_) => {}
            DeviceEvent::Packet(packet) if packet.kind == MessageType::Info as u8 => {
                self.handle_info(packet).await;
            }
            DeviceEvent::Packet(packet) if packet.kind == MessageType::Ack as u8 => {
                self.handle_ack(packet).await;
            }
            DeviceEvent::Packet(packet)
                if self.device.connected && packet.kind == MessageType::Telemetry as u8 =>
            {
                if let Ok(telemetry) = packet.telemetry() {
                    self.device.battery_percent = Some(telemetry.battery_percent);
                    self.device.charging = telemetry.flags & 1 != 0;
                    self.broadcast(self.device_message()).await;
                }
            }
            DeviceEvent::Packet(packet)
                if self.device.connected && packet.kind == MessageType::ControlEvent as u8 =>
            {
                if packet.control_input().is_ok() {
                    self.route_control(packet).await;
                }
            }
            DeviceEvent::Packet(_) => {}
        }
    }

    async fn request_info(&mut self) {
        let Some(sequence) = self.next_sequence() else {
            return;
        };
        self.transmit(Packet::get_info(sequence), None).await;
    }

    async fn handle_info(&mut self, packet: Packet) {
        let Some(pending) = self.pending.remove(&packet.sequence) else {
            return;
        };
        if pending.kind != MessageType::GetInfo as u8 {
            return;
        }
        let info = match packet.info() {
            Ok(info) => info,
            Err(error) => {
                self.broadcast_error("device_incompatible", &error.to_string())
                    .await;
                return;
            }
        };
        let incompatible = if info.protocol_minor < PROTOCOL_MINOR {
            Some("device protocol minor is older than the host contract")
        } else if info.control_count as usize != CONTROLS.len() || info.led_count != LED_COUNT {
            Some("device control or LED count does not match the canonical identity")
        } else if info.capabilities & CAPABILITY_RGB == 0 {
            Some("device does not advertise required RGB capability")
        } else if self.device.transport == Some(TransportKind::Usb)
            && info.capabilities & CAPABILITY_USB == 0
        {
            Some("USB device does not advertise USB capability")
        } else if self.device.transport == Some(TransportKind::Ble)
            && info.capabilities & CAPABILITY_BLE == 0
        {
            Some("BLE device does not advertise BLE capability")
        } else {
            None
        };
        if let Some(message) = incompatible {
            self.broadcast_error("device_incompatible", message).await;
            return;
        }
        let transport = self
            .device
            .transport
            .expect("INFO is accepted only after a transport connects")
            .name();
        let metadata = FirmwareMetadata::from_info(info, transport);
        if self.state.firmware.as_ref() != Some(&metadata) {
            self.state.firmware = Some(metadata);
            if let Err(error) = state::save(&self.state_path, &self.state) {
                self.broadcast_error("state_persistence", &error.to_string())
                    .await;
            }
        }
        self.device.info = Some(info);
        self.device.connected = true;
        self.last_refresh_ms = self.now_ms();
        self.broadcast(self.device_message()).await;
        self.refresh_all().await;
    }

    async fn handle_ack(&mut self, packet: Packet) {
        let Ok((acknowledged, status)) = packet.ack() else {
            return;
        };
        let Some(pending) = self.pending.remove(&acknowledged) else {
            return;
        };
        if status == AckStatus::Ok {
            return;
        }
        if let Some(control) = pending.control {
            self.suppressed_leds.insert(control);
        }
        let message = format!(
            "device rejected packet type 0x{:02X} with status {status:?}",
            pending.kind
        );
        if let Some(connection) = pending.connection {
            self.error(connection, "device_rejected", &message).await;
        } else {
            self.broadcast_error("device_rejected", &message).await;
        }
    }

    async fn fail_pending(&mut self, code: &str, message: &str) {
        let connections: HashSet<u64> = std::mem::take(&mut self.pending)
            .into_values()
            .filter_map(|pending| pending.connection)
            .collect();
        for connection in connections {
            self.error(connection, code, message).await;
        }
    }

    async fn broadcast_error(&self, code: &str, message: &str) {
        self.broadcast(IpcMessage::Error(ErrorMessage {
            v: IPC_VERSION,
            code: code.into(),
            message: message.into(),
        }))
        .await;
    }

    async fn route_control(&mut self, packet: Packet) {
        let control = packet.payload[0];
        let event_type = packet.payload[1];
        let value = i16::from_le_bytes([packet.payload[2], packet.payload[3]]);
        if control < 6 && event_type == EventType::Press as u8 {
            let selected = self
                .arbiter
                .select_slot(control)
                .map(|client| client.id.clone());
            self.broadcast(IpcMessage::Selected(Selected {
                v: IPC_VERSION,
                client_id: selected.clone(),
                slot: selected.as_ref().map(|_| control),
            }))
            .await;
        }
        let target = self
            .arbiter
            .routed_client()
            .map(|client| (client.id.clone(), client.subscribed));
        let Some((target, true)) = target else { return };
        let event = match event_type {
            value if value == EventType::Press as u8 => "press",
            value if value == EventType::Release as u8 => "release",
            value if value == EventType::Rotate as u8 => "rotate",
            _ => return,
        };
        let message = IpcMessage::ControlEvent(ControlEvent {
            v: IPC_VERSION,
            control,
            event: event.into(),
            value: i32::from(value),
            selected_client_id: Some(target.clone()),
        });
        if let Some(connection) = self.client_connection.get(&target).copied() {
            self.send_to(connection, message).await;
        }
    }

    async fn tick(&mut self) {
        let now = self.now_ms();
        for (id, slot) in self.arbiter.tick(now) {
            if self.arbiter.client(&id).is_none() {
                self.client_connection.remove(&id);
                for clients in self.connection_clients.values_mut() {
                    clients.remove(&id);
                }
                if let Some(slot) = slot {
                    self.suppressed_leds.remove(&slot);
                    self.release(slot, None).await;
                    self.send_visual(slot, self.state.settings.device_lease_seconds)
                        .await;
                }
            } else if let Some(slot) = slot {
                self.suppressed_leds.remove(&slot);
                self.send_visual(slot, self.state.settings.device_lease_seconds)
                    .await;
            }
        }
        let expired: Vec<u8> = self
            .custom_leds
            .iter()
            .filter(|(_, led)| led.expires_ms.is_some_and(|until| until <= now))
            .map(|(control, _)| *control)
            .collect();
        for control in expired {
            self.suppressed_leds.remove(&control);
            self.custom_leds.remove(&control);
            self.release(control, None).await;
            self.send_visual(control, self.state.settings.device_lease_seconds)
                .await;
        }
        let timed_out: Vec<u8> = self
            .pending
            .iter()
            .filter(|(_, pending)| now.saturating_sub(pending.sent_ms) >= ACK_TIMEOUT_MS)
            .map(|(sequence, _)| *sequence)
            .collect();
        let mut probe_timed_out = false;
        for sequence in timed_out {
            let Some(pending) = self.pending.remove(&sequence) else {
                continue;
            };
            if pending.kind == MessageType::GetInfo as u8 {
                probe_timed_out = true;
            } else if let Some(connection) = pending.connection {
                self.error(
                    connection,
                    "device_timeout",
                    "device did not acknowledge the command",
                )
                .await;
            }
        }
        if probe_timed_out {
            self.broadcast_error(
                "device_timeout",
                "device did not return identity and capability information",
            )
            .await;
            self.request_info().await;
        }
        if now.saturating_sub(self.last_refresh_ms) >= self.state.settings.refresh_ms {
            self.last_refresh_ms = now;
            self.refresh_all().await;
        }
    }

    async fn refresh_all(&mut self) {
        if !self.device.connected {
            return;
        }
        for control in 0..LED_COUNT {
            self.send_led(control, self.state.settings.device_lease_seconds, None)
                .await;
        }
    }

    async fn send_visual(&mut self, control: u8, ttl: u8) {
        if control < 6 {
            self.send_led(control, ttl, None).await;
        }
    }

    async fn send_led(&mut self, control: u8, fallback_ttl: u8, connection: Option<u64>) {
        if self.suppressed_leds.contains(&control) {
            return;
        }
        let now = self.now_ms();
        let (desired, ttl) = if let Some(desired) = self.custom_leds.get(&control).cloned() {
            let ttl = desired
                .expires_ms
                .map(|until| until.saturating_sub(now).div_ceil(1000).clamp(1, 255) as u8)
                .unwrap_or(0);
            (desired, ttl)
        } else {
            let Some(desired) = (control < 6)
                .then(|| {
                    self.arbiter
                        .slot_client(control)
                        .map(|client| DesiredLed::state(client.state, &self.state.profile))
                })
                .flatten()
            else {
                return;
            };
            (desired, fallback_ttl)
        };
        let Some(sequence) = self.next_sequence() else {
            if let Some(connection) = connection {
                self.error(
                    connection,
                    "device_busy",
                    "all packet sequences are pending",
                )
                .await;
            }
            return;
        };
        if let Ok(packet) = Packet::set_led(
            sequence,
            LedRequest {
                control,
                effect: desired.effect,
                primary: desired.primary,
                secondary: desired.secondary,
                period_ms: desired.period_ms,
                brightness: desired.brightness,
                ttl_seconds: ttl,
            },
        ) {
            self.transmit(packet, connection).await;
        }
    }

    async fn release(&mut self, control: u8, connection: Option<u64>) {
        let Some(sequence) = self.next_sequence() else {
            if let Some(connection) = connection {
                self.error(
                    connection,
                    "device_busy",
                    "all packet sequences are pending",
                )
                .await;
            }
            return;
        };
        if let Ok(packet) = Packet::release_led(sequence, control) {
            self.transmit(packet, connection).await;
        }
    }

    async fn transmit(&mut self, packet: Packet, connection: Option<u64>) {
        let available = self.device.transport.is_some()
            && (self.device.connected || packet.kind == MessageType::GetInfo as u8);
        if !available {
            if let Some(connection) = connection {
                self.error(
                    connection,
                    "device_unavailable",
                    "no validated device is connected",
                )
                .await;
            }
            return;
        }
        let sequence = packet.sequence;
        let control = (packet.kind == MessageType::SetLed as u8 && packet.length == 12)
            .then_some(packet.payload[0]);
        self.pending.insert(
            sequence,
            PendingCommand {
                kind: packet.kind,
                control,
                connection,
                sent_ms: self.now_ms(),
            },
        );
        if self.transport.send(packet).await.is_err() {
            self.pending.remove(&sequence);
            if let Some(connection) = connection {
                self.error(
                    connection,
                    "device_unavailable",
                    "transport manager stopped",
                )
                .await;
            }
        }
    }

    fn next_sequence(&mut self) -> Option<u8> {
        for _ in 0..=u8::MAX {
            let sequence = self.sequence;
            self.sequence = self.sequence.wrapping_add(1);
            if !self.pending.contains_key(&sequence) {
                return Some(sequence);
            }
        }
        None
    }

    fn connection_can_control(&self, connection: u64) -> bool {
        self.connection_clients
            .get(&connection)
            .into_iter()
            .flatten()
            .filter_map(|client| self.arbiter.client(client))
            .any(|client| matches!(client.kind, ClientKind::Producer | ClientKind::Cli))
    }
    fn owns(&self, connection: u64, client: &str) -> bool {
        self.client_connection.get(client) == Some(&connection)
    }

    fn device_message(&self) -> IpcMessage {
        IpcMessage::DeviceState(DeviceState {
            v: IPC_VERSION,
            connected: self.device.connected,
            transport: self.device.transport.map(|kind| kind.name().into()),
            battery_percent: self.device.battery_percent,
            charging: self.device.charging,
        })
    }

    async fn error(&self, connection: u64, code: &str, message: &str) {
        self.send_to(
            connection,
            IpcMessage::Error(ErrorMessage {
                v: IPC_VERSION,
                code: code.into(),
                message: message.into(),
            }),
        )
        .await;
    }

    async fn send_to(&self, connection: u64, message: IpcMessage) {
        if let Some(sender) = self.connections.get(&connection) {
            let _ = sender.send(message).await;
        }
    }

    async fn broadcast(&self, message: IpcMessage) {
        for sender in self.connections.values() {
            let _ = sender.send(message.clone()).await;
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn state_visuals_match_the_public_profile() {
        let cases = [
            (HostState::Idle, Effect::Solid, Rgb(0x20, 0x20, 0x20), 0, 64),
            (
                HostState::Thinking,
                Effect::Breathe,
                Rgb(0x4d, 0x8d, 0xff),
                1400,
                255,
            ),
            (
                HostState::Running,
                Effect::Pulse,
                Rgb(0x31, 0xc7, 0xd9),
                800,
                255,
            ),
            (
                HostState::Waiting,
                Effect::Blink,
                Rgb(0xff, 0x9f, 0x0a),
                900,
                255,
            ),
            (
                HostState::Done,
                Effect::Solid,
                Rgb(0x30, 0xd1, 0x58),
                0,
                255,
            ),
            (
                HostState::Error,
                Effect::Blink,
                Rgb(0xff, 0x45, 0x3a),
                700,
                255,
            ),
        ];
        for (state, effect, primary, period_ms, brightness) in cases {
            let desired = DesiredLed::state(state, &HostProfile::default());
            assert_eq!(
                (
                    desired.effect,
                    desired.primary,
                    desired.period_ms,
                    desired.brightness
                ),
                (effect, primary, period_ms, brightness)
            );
        }
    }
}
