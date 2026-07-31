// SPDX-FileCopyrightText: 2026 Open Micro Contributors
// SPDX-License-Identifier: Apache-2.0

use anyhow::{Context, Result, bail};
use open_micro_protocol::{
    AckStatus, CAPABILITY_BATTERY, CAPABILITY_BLE, CAPABILITY_BOOTLOADER, CAPABILITY_RGB,
    CAPABILITY_STUDIO, CAPABILITY_USB, CONTROLS, Effect, EventType, LED_COUNT, MAX_PAYLOAD,
    MessageType, PACKET_SIZE, PROTOCOL_MAJOR, PROTOCOL_MINOR, Packet, ProtocolError, Rgb,
};
use serde::{Deserialize, Serialize};
use std::{
    array,
    net::SocketAddr,
    sync::{
        Arc,
        atomic::{AtomicU64, Ordering},
    },
    time::{Duration, Instant},
};
use tokio::{
    io::{AsyncBufReadExt, AsyncReadExt, AsyncWriteExt, BufReader},
    net::{TcpListener, TcpStream},
    sync::{Mutex, broadcast, mpsc},
    time,
};

static NEXT_DEVICE_CONNECTION: AtomicU64 = AtomicU64::new(1);

#[derive(Clone, Debug, Serialize)]
pub struct SimLed {
    pub effect: &'static str,
    pub primary: String,
    pub secondary: String,
    pub period_ms: u16,
    pub brightness: u8,
    pub ttl_seconds: u8,
}

#[derive(Clone, Debug)]
struct Lease {
    led: SimLed,
    owner: u64,
    expires: Option<Instant>,
}

#[derive(Debug)]
struct SimState {
    leases: [Option<Lease>; LED_COUNT as usize],
    battery_percent: u8,
    charging: bool,
}

impl Default for SimState {
    fn default() -> Self {
        Self {
            leases: array::from_fn(|_| None),
            battery_percent: 83,
            charging: true,
        }
    }
}

impl SimState {
    fn expire(&mut self) {
        let now = Instant::now();
        for lease in &mut self.leases {
            if lease
                .as_ref()
                .is_some_and(|value| value.expires.is_some_and(|expires| expires <= now))
            {
                *lease = None;
            }
        }
    }

    fn clear_owner(&mut self, owner: u64) {
        for lease in &mut self.leases {
            if lease.as_ref().is_some_and(|lease| lease.owner == owner) {
                *lease = None;
            }
        }
    }
}

#[derive(Clone, Debug, Deserialize)]
#[serde(tag = "type", rename_all = "snake_case", deny_unknown_fields)]
enum SimCommand {
    Control {
        control: u8,
        event: String,
        value: i16,
    },
    Telemetry {
        battery_percent: u8,
        charging: bool,
    },
    Snapshot,
}

#[derive(Clone, Debug, Serialize)]
struct Snapshot {
    leds: Vec<Option<SimLed>>,
    battery_percent: u8,
    charging: bool,
}

#[derive(Clone, Copy, Debug)]
struct ControlFrame {
    control: u8,
    event: EventType,
    value: i16,
}

pub async fn run(device_addr: SocketAddr, control_addr: SocketAddr) -> Result<()> {
    let device_listener = TcpListener::bind(device_addr)
        .await
        .context("bind simulator device endpoint")?;
    let control_listener = TcpListener::bind(control_addr)
        .await
        .context("bind simulator control endpoint")?;
    let state = Arc::new(Mutex::new(SimState::default()));
    let (control_tx, _) = broadcast::channel(32);

    let control_state = state.clone();
    let control_events = control_tx.clone();
    tokio::spawn(async move {
        loop {
            let Ok((stream, _)) = control_listener.accept().await else {
                break;
            };
            let state = control_state.clone();
            let events = control_events.clone();
            tokio::spawn(async move {
                let _ = handle_control_client(stream, state, events).await;
            });
        }
    });

    loop {
        let (stream, _) = device_listener
            .accept()
            .await
            .context("accept simulator transport")?;
        let connection_id = NEXT_DEVICE_CONNECTION.fetch_add(1, Ordering::Relaxed);
        let state = state.clone();
        let events = control_tx.subscribe();
        tokio::spawn(async move {
            let _ = handle_device(stream, state, events, connection_id).await;
        });
    }
}

async fn handle_device(
    stream: TcpStream,
    state: Arc<Mutex<SimState>>,
    mut controls: broadcast::Receiver<ControlFrame>,
    connection_id: u64,
) -> Result<()> {
    stream.set_nodelay(true)?;
    let (mut reader, writer) = stream.into_split();
    let (tx, mut rx) = mpsc::channel::<[u8; PACKET_SIZE]>(32);
    let writer_task = tokio::spawn(async move {
        let mut writer = writer;
        while let Some(frame) = rx.recv().await {
            writer.write_all(&frame).await?;
        }
        Result::<()>::Ok(())
    });
    let mut telemetry = time::interval(Duration::from_secs(1));
    telemetry.set_missed_tick_behavior(time::MissedTickBehavior::Skip);
    let mut event_sequence = 0_u8;

    loop {
        let mut frame = [0; PACKET_SIZE];
        tokio::select! {
            read = reader.read_exact(&mut frame) => {
                if read.is_err() { break; }
                let packet = match Packet::decode(&frame) {
                    Ok(packet) => packet,
                    Err(error) => {
                        let status = match error {
                            ProtocolError::BadVersion => AckStatus::BadVersion,
                            ProtocolError::PayloadTooLong => AckStatus::BadLength,
                            _ => AckStatus::BadValue,
                        };
                        tx.send(ack(event_sequence, frame[2], status)).await?;
                        event_sequence = event_sequence.wrapping_add(1);
                        continue;
                    }
                };
                let reply = handle_request(packet, &state, connection_id).await;
                tx.send(reply).await?;
            }
            _ = telemetry.tick() => {
                let mut locked = state.lock().await;
                locked.expire();
                let flags = u8::from(locked.charging) | 0x02;
                let payload = [locked.battery_percent, flags, 0xE4, 0x0E];
                let packet = Packet::new(MessageType::Telemetry, event_sequence, &payload)?;
                event_sequence = event_sequence.wrapping_add(1);
                tx.send(packet.encode()).await?;
            }
            event = controls.recv() => {
                match event {
                    Ok(event) => {
                        let mut payload = [0; 4];
                        payload[0] = event.control;
                        payload[1] = event.event as u8;
                        payload[2..4].copy_from_slice(&event.value.to_le_bytes());
                        tx.send(Packet::new(MessageType::ControlEvent, event_sequence, &payload)?.encode()).await?;
                        event_sequence = event_sequence.wrapping_add(1);
                    }
                    Err(broadcast::error::RecvError::Lagged(_)) => continue,
                    Err(broadcast::error::RecvError::Closed) => break,
                }
            }
        }
    }
    state.lock().await.clear_owner(connection_id);
    drop(tx);
    writer_task.await??;
    Ok(())
}

async fn handle_request(
    packet: Packet,
    state: &Arc<Mutex<SimState>>,
    connection_id: u64,
) -> [u8; PACKET_SIZE] {
    let result = match packet.kind {
        value if value == MessageType::GetInfo as u8 => {
            if packet.length != 0 {
                Err(AckStatus::BadLength)
            } else {
                let mut payload = [0; 14];
                payload[0] = PROTOCOL_MINOR;
                payload[1..4].copy_from_slice(&[0, 1, 0]);
                payload[4..8].copy_from_slice(
                    &(CAPABILITY_RGB
                        | CAPABILITY_BATTERY
                        | CAPABILITY_USB
                        | CAPABILITY_BLE
                        | CAPABILITY_STUDIO
                        | CAPABILITY_BOOTLOADER)
                        .to_le_bytes(),
                );
                payload[8] = CONTROLS.len() as u8;
                payload[9] = LED_COUNT;
                payload[10..12].copy_from_slice(&250_u16.to_le_bytes());
                payload[12..14].copy_from_slice(&120_u16.to_le_bytes());
                return Packet::new(MessageType::Info, packet.sequence, &payload)
                    .expect("fixed info")
                    .encode();
            }
        }
        value if value == MessageType::SetLed as u8 => {
            apply_led(packet, state, connection_id).await
        }
        value if value == MessageType::SetAll as u8 => {
            apply_all(packet, state, connection_id).await
        }
        value if value == MessageType::ReleaseLed as u8 => {
            release_led(packet, state, connection_id).await
        }
        value if value == MessageType::EnterBootloader as u8 => {
            if packet.length != 4 {
                Err(AckStatus::BadLength)
            } else if &packet.payload[..4] != b"OMUF" {
                Err(AckStatus::BadValue)
            } else {
                Ok(())
            }
        }
        _ => Err(AckStatus::BadValue),
    };
    ack(
        packet.sequence,
        packet.sequence,
        result.err().unwrap_or(AckStatus::Ok),
    )
}

async fn apply_led(
    packet: Packet,
    state: &Arc<Mutex<SimState>>,
    connection_id: u64,
) -> Result<(), AckStatus> {
    if packet.length != 12 {
        return Err(AckStatus::BadLength);
    }
    let control = packet.payload[0];
    if control >= LED_COUNT {
        return Err(AckStatus::BadControl);
    }
    let (led, expires) = decode_led(&packet.payload[1..12])?;
    state.lock().await.leases[usize::from(control)] = Some(Lease {
        led,
        expires,
        owner: connection_id,
    });
    Ok(())
}

async fn apply_all(
    packet: Packet,
    state: &Arc<Mutex<SimState>>,
    connection_id: u64,
) -> Result<(), AckStatus> {
    if packet.length != 11 {
        return Err(AckStatus::BadLength);
    }
    let (led, expires) = decode_led(&packet.payload[..11])?;
    state.lock().await.leases.fill(Some(Lease {
        led,
        expires,
        owner: connection_id,
    }));
    Ok(())
}

fn decode_led(payload: &[u8]) -> Result<(SimLed, Option<Instant>), AckStatus> {
    let effect = Effect::from_byte(payload[0]).map_err(|_| AckStatus::BadEffect)?;
    let primary = Rgb(payload[1], payload[2], payload[3]);
    let secondary = Rgb(payload[4], payload[5], payload[6]);
    let period_ms = u16::from_le_bytes([payload[7], payload[8]]);
    let brightness = payload[9];
    let ttl_seconds = payload[10];
    let valid_period = match effect {
        Effect::Off | Effect::Solid => period_ms == 0,
        _ => (100..=60_000).contains(&period_ms),
    };
    if !valid_period || (effect != Effect::Pulse && secondary != Rgb::default()) {
        return Err(AckStatus::BadValue);
    }
    let led = SimLed {
        effect: effect.name(),
        primary: primary.to_string(),
        secondary: secondary.to_string(),
        period_ms,
        brightness,
        ttl_seconds,
    };
    let expires =
        (ttl_seconds != 0).then(|| Instant::now() + Duration::from_secs(u64::from(ttl_seconds)));
    Ok((led, expires))
}

async fn release_led(
    packet: Packet,
    state: &Arc<Mutex<SimState>>,
    connection_id: u64,
) -> Result<(), AckStatus> {
    if packet.length != 1 {
        return Err(AckStatus::BadLength);
    }
    let control = packet.payload[0];
    let mut state = state.lock().await;
    if control == u8::MAX {
        for lease in &mut state.leases {
            if lease
                .as_ref()
                .is_some_and(|lease| lease.owner == connection_id)
            {
                *lease = None;
            }
        }
    } else if control < LED_COUNT {
        let lease = &mut state.leases[usize::from(control)];
        if lease
            .as_ref()
            .is_some_and(|lease| lease.owner == connection_id)
        {
            *lease = None;
        }
    } else {
        return Err(AckStatus::BadControl);
    }
    Ok(())
}

fn ack(sequence: u8, acknowledged: u8, status: AckStatus) -> [u8; PACKET_SIZE] {
    Packet::new(MessageType::Ack, sequence, &[acknowledged, status as u8])
        .expect("fixed ack")
        .encode()
}

async fn handle_control_client(
    stream: TcpStream,
    state: Arc<Mutex<SimState>>,
    events: broadcast::Sender<ControlFrame>,
) -> Result<()> {
    let (reader, mut writer) = stream.into_split();
    let mut lines = BufReader::new(reader).lines();
    while let Some(line) = lines.next_line().await? {
        if line.len() > 65_536 || line.contains('\0') {
            bail!("invalid control framing");
        }
        match serde_json::from_str::<SimCommand>(&line)? {
            SimCommand::Control {
                control,
                event,
                value,
            } => {
                if usize::from(control) >= CONTROLS.len() {
                    bail!("control must be 0..{}", CONTROLS.len() - 1);
                }
                let event = match event.as_str() {
                    "press" => EventType::Press,
                    "release" => EventType::Release,
                    "rotate" => EventType::Rotate,
                    _ => bail!("event must be press, release, or rotate"),
                };
                let _ = events.send(ControlFrame {
                    control,
                    event,
                    value,
                });
                writer.write_all(b"{\"ok\":true}\n").await?;
            }
            SimCommand::Telemetry {
                battery_percent,
                charging,
            } => {
                if battery_percent > 100 {
                    bail!("battery_percent must be 0..100");
                }
                let mut state = state.lock().await;
                state.battery_percent = battery_percent;
                state.charging = charging;
                writer.write_all(b"{\"ok\":true}\n").await?;
            }
            SimCommand::Snapshot => {
                let mut state = state.lock().await;
                state.expire();
                let snapshot = Snapshot {
                    leds: state
                        .leases
                        .iter()
                        .map(|lease| lease.as_ref().map(|lease| lease.led.clone()))
                        .collect(),
                    battery_percent: state.battery_percent,
                    charging: state.charging,
                };
                writer
                    .write_all(serde_json::to_string(&snapshot)?.as_bytes())
                    .await?;
                writer.write_all(b"\n").await?;
            }
        }
    }
    Ok(())
}

pub fn validate_frame(frame: &[u8]) -> Result<()> {
    if frame.len() != PACKET_SIZE {
        bail!("frame must contain {PACKET_SIZE} bytes");
    }
    if frame[0] != PROTOCOL_MAJOR || usize::from(frame[3]) > MAX_PAYLOAD {
        bail!("malformed frame");
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use open_micro_protocol::AllLedRequest;

    #[tokio::test]
    async fn info_reports_the_canonical_identity_and_capabilities() {
        let state = Arc::new(Mutex::new(SimState::default()));
        let response = handle_request(Packet::get_info(7), &state, 1).await;
        let packet = Packet::decode(&response).unwrap();
        assert_eq!(packet.sequence, 7);
        let info = packet.info().unwrap();
        assert_eq!(info.control_count as usize, CONTROLS.len());
        assert_eq!(info.led_count, LED_COUNT);
        assert_eq!(info.capabilities, 0x3f);
    }

    #[tokio::test]
    async fn set_all_updates_every_lease_and_acknowledges_sequence() {
        let state = Arc::new(Mutex::new(SimState::default()));
        let command = Packet::set_all(
            42,
            AllLedRequest {
                effect: Effect::Solid,
                primary: Rgb(1, 2, 3),
                secondary: Rgb::default(),
                period_ms: 0,
                brightness: 100,
                ttl_seconds: 15,
            },
        )
        .unwrap();
        let response = Packet::decode(&handle_request(command, &state, 1).await).unwrap();
        assert_eq!(response.ack().unwrap(), (42, AckStatus::Ok));
        let state = state.lock().await;
        assert!(state.leases.iter().all(Option::is_some));
        assert_eq!(state.leases[0].as_ref().unwrap().led.primary, "#010203");
        assert_eq!(state.leases[0].as_ref().unwrap().owner, 1);
    }

    #[tokio::test]
    async fn disconnect_only_clears_the_owning_connections_leases() {
        let state = Arc::new(Mutex::new(SimState::default()));
        let first = Packet::set_all(
            1,
            AllLedRequest {
                effect: Effect::Solid,
                primary: Rgb(10, 20, 30),
                secondary: Rgb::default(),
                period_ms: 0,
                brightness: 100,
                ttl_seconds: 15,
            },
        )
        .unwrap();
        handle_request(first, &state, 1).await;
        let second = Packet::set_led(
            2,
            open_micro_protocol::LedRequest {
                control: 0,
                effect: Effect::Solid,
                primary: Rgb(40, 50, 60),
                secondary: Rgb::default(),
                period_ms: 0,
                brightness: 100,
                ttl_seconds: 15,
            },
        )
        .unwrap();
        handle_request(second, &state, 2).await;

        state.lock().await.clear_owner(1);
        let state = state.lock().await;
        assert_eq!(state.leases[0].as_ref().unwrap().owner, 2);
        assert!(state.leases[1..].iter().all(Option::is_none));
    }
}
