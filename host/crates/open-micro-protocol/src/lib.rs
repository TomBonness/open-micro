// SPDX-FileCopyrightText: 2026 Open Micro Contributors
// SPDX-License-Identifier: Apache-2.0

pub mod generated;
pub mod ipc_generated;

pub use generated::*;
pub use ipc_generated::*;

use std::{fmt, str::FromStr};

#[derive(Clone, Copy, Debug, Default, Eq, PartialEq)]
pub struct Rgb(pub u8, pub u8, pub u8);

impl FromStr for Rgb {
    type Err = ProtocolError;

    fn from_str(value: &str) -> Result<Self, Self::Err> {
        if value.len() != 7
            || !value.starts_with('#')
            || !value[1..].bytes().all(|b| b.is_ascii_hexdigit())
        {
            return Err(ProtocolError::InvalidColor);
        }
        Ok(Self(
            u8::from_str_radix(&value[1..3], 16).map_err(|_| ProtocolError::InvalidColor)?,
            u8::from_str_radix(&value[3..5], 16).map_err(|_| ProtocolError::InvalidColor)?,
            u8::from_str_radix(&value[5..7], 16).map_err(|_| ProtocolError::InvalidColor)?,
        ))
    }
}

impl fmt::Display for Rgb {
    fn fmt(&self, formatter: &mut fmt::Formatter<'_>) -> fmt::Result {
        write!(formatter, "#{:02X}{:02X}{:02X}", self.0, self.1, self.2)
    }
}

impl FromStr for Effect {
    type Err = ProtocolError;

    fn from_str(value: &str) -> Result<Self, Self::Err> {
        match value {
            "off" => Ok(Self::Off),
            "solid" => Ok(Self::Solid),
            "breathe" => Ok(Self::Breathe),
            "blink" => Ok(Self::Blink),
            "pulse" => Ok(Self::Pulse),
            "rainbow" => Ok(Self::Rainbow),
            _ => Err(ProtocolError::InvalidEffect),
        }
    }
}

impl Effect {
    pub const fn name(self) -> &'static str {
        match self {
            Self::Off => "off",
            Self::Solid => "solid",
            Self::Breathe => "breathe",
            Self::Blink => "blink",
            Self::Pulse => "pulse",
            Self::Rainbow => "rainbow",
        }
    }

    pub fn from_byte(value: u8) -> Result<Self, ProtocolError> {
        match value {
            0 => Ok(Self::Off),
            1 => Ok(Self::Solid),
            2 => Ok(Self::Breathe),
            3 => Ok(Self::Blink),
            4 => Ok(Self::Pulse),
            5 => Ok(Self::Rainbow),
            _ => Err(ProtocolError::InvalidEffect),
        }
    }
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub struct LedRequest {
    pub control: u8,
    pub effect: Effect,
    pub primary: Rgb,
    pub secondary: Rgb,
    pub period_ms: u16,
    pub brightness: u8,
    pub ttl_seconds: u8,
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub struct AllLedRequest {
    pub effect: Effect,
    pub primary: Rgb,
    pub secondary: Rgb,
    pub period_ms: u16,
    pub brightness: u8,
    pub ttl_seconds: u8,
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub struct DeviceInfo {
    pub protocol_minor: u8,
    pub firmware_major: u8,
    pub firmware_minor: u8,
    pub firmware_patch: u8,
    pub capabilities: u32,
    pub control_count: u8,
    pub led_count: u8,
    pub max_usb_led_ma: u16,
    pub max_battery_led_ma: u16,
}

pub const CAPABILITY_RGB: u32 = 1 << 0;
pub const CAPABILITY_BATTERY: u32 = 1 << 1;
pub const CAPABILITY_USB: u32 = 1 << 2;
pub const CAPABILITY_BLE: u32 = 1 << 3;
pub const CAPABILITY_STUDIO: u32 = 1 << 4;
pub const CAPABILITY_BOOTLOADER: u32 = 1 << 5;

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub struct Telemetry {
    pub battery_percent: u8,
    pub flags: u8,
    pub battery_mv: u16,
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub struct ControlInput {
    pub control: u8,
    pub event: EventType,
    pub value: i16,
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub struct Packet {
    pub kind: u8,
    pub sequence: u8,
    pub length: u8,
    pub payload: [u8; MAX_PAYLOAD],
}

impl Packet {
    pub fn new(kind: MessageType, sequence: u8, payload: &[u8]) -> Result<Self, ProtocolError> {
        if payload.len() > MAX_PAYLOAD {
            return Err(ProtocolError::PayloadTooLong);
        }
        let mut data = [0; MAX_PAYLOAD];
        data[..payload.len()].copy_from_slice(payload);
        Ok(Self {
            kind: kind as u8,
            sequence,
            length: payload.len() as u8,
            payload: data,
        })
    }

    pub fn decode(frame: &[u8]) -> Result<Self, ProtocolError> {
        if frame.len() != PACKET_SIZE {
            return Err(ProtocolError::BadFrameSize);
        }
        if frame[0] != PROTOCOL_MAJOR {
            return Err(ProtocolError::BadVersion);
        }
        if usize::from(frame[3]) > MAX_PAYLOAD {
            return Err(ProtocolError::PayloadTooLong);
        }
        let mut payload = [0; MAX_PAYLOAD];
        payload.copy_from_slice(&frame[4..]);
        Ok(Self {
            kind: frame[1],
            sequence: frame[2],
            length: frame[3],
            payload,
        })
    }

    pub fn encode(self) -> [u8; PACKET_SIZE] {
        let mut frame = [0; PACKET_SIZE];
        frame[0] = PROTOCOL_MAJOR;
        frame[1] = self.kind;
        frame[2] = self.sequence;
        frame[3] = self.length;
        let payload_len = usize::from(self.length).min(MAX_PAYLOAD);
        frame[4..4 + payload_len].copy_from_slice(&self.payload[..payload_len]);
        frame
    }

    pub fn get_info(sequence: u8) -> Self {
        Self::new(MessageType::GetInfo, sequence, &[]).expect("empty payload fits")
    }

    pub fn set_led(sequence: u8, request: LedRequest) -> Result<Self, ProtocolError> {
        let LedRequest {
            control,
            effect,
            primary,
            secondary,
            period_ms,
            brightness,
            ttl_seconds,
        } = request;
        if control >= LED_COUNT {
            return Err(ProtocolError::InvalidControl);
        }
        validate_led(effect, secondary, period_ms)?;
        let mut payload = [0; 12];
        payload[0] = control;
        payload[1] = effect as u8;
        payload[2..5].copy_from_slice(&[primary.0, primary.1, primary.2]);
        payload[5..8].copy_from_slice(&[secondary.0, secondary.1, secondary.2]);
        payload[8..10].copy_from_slice(&period_ms.to_le_bytes());
        payload[10] = brightness;
        payload[11] = ttl_seconds;
        Self::new(MessageType::SetLed, sequence, &payload)
    }

    pub fn set_all(sequence: u8, request: AllLedRequest) -> Result<Self, ProtocolError> {
        validate_led(request.effect, request.secondary, request.period_ms)?;
        let mut payload = [0; 11];
        payload[0] = request.effect as u8;
        payload[1..4].copy_from_slice(&[request.primary.0, request.primary.1, request.primary.2]);
        payload[4..7].copy_from_slice(&[
            request.secondary.0,
            request.secondary.1,
            request.secondary.2,
        ]);
        payload[7..9].copy_from_slice(&request.period_ms.to_le_bytes());
        payload[9] = request.brightness;
        payload[10] = request.ttl_seconds;
        Self::new(MessageType::SetAll, sequence, &payload)
    }

    pub fn release_led(sequence: u8, control: u8) -> Result<Self, ProtocolError> {
        if control >= LED_COUNT && control != u8::MAX {
            return Err(ProtocolError::InvalidControl);
        }
        Self::new(MessageType::ReleaseLed, sequence, &[control])
    }

    pub fn enter_bootloader(sequence: u8) -> Self {
        Self::new(MessageType::EnterBootloader, sequence, b"OMUF").expect("fixed payload fits")
    }

    pub fn ack(&self) -> Result<(u8, AckStatus), ProtocolError> {
        if self.kind != MessageType::Ack as u8 || self.length != 2 {
            return Err(ProtocolError::UnexpectedPacket);
        }
        let status = match self.payload[1] {
            0 => AckStatus::Ok,
            1 => AckStatus::BadVersion,
            2 => AckStatus::BadLength,
            3 => AckStatus::BadControl,
            4 => AckStatus::BadEffect,
            5 => AckStatus::BadValue,
            6 => AckStatus::Forbidden,
            _ => return Err(ProtocolError::InvalidStatus),
        };
        Ok((self.payload[0], status))
    }

    pub fn info(&self) -> Result<DeviceInfo, ProtocolError> {
        if self.kind != MessageType::Info as u8 || self.length != 14 {
            return Err(ProtocolError::UnexpectedPacket);
        }
        Ok(DeviceInfo {
            protocol_minor: self.payload[0],
            firmware_major: self.payload[1],
            firmware_minor: self.payload[2],
            firmware_patch: self.payload[3],
            capabilities: u32::from_le_bytes([
                self.payload[4],
                self.payload[5],
                self.payload[6],
                self.payload[7],
            ]),
            control_count: self.payload[8],
            led_count: self.payload[9],
            max_usb_led_ma: u16::from_le_bytes([self.payload[10], self.payload[11]]),
            max_battery_led_ma: u16::from_le_bytes([self.payload[12], self.payload[13]]),
        })
    }

    pub fn telemetry(&self) -> Result<Telemetry, ProtocolError> {
        if self.kind != MessageType::Telemetry as u8 || self.length != 4 {
            return Err(ProtocolError::UnexpectedPacket);
        }
        if self.payload[0] > 100 {
            return Err(ProtocolError::InvalidValue);
        }
        Ok(Telemetry {
            battery_percent: self.payload[0],
            flags: self.payload[1],
            battery_mv: u16::from_le_bytes([self.payload[2], self.payload[3]]),
        })
    }

    pub fn control_input(&self) -> Result<ControlInput, ProtocolError> {
        if self.kind != MessageType::ControlEvent as u8 || self.length != 4 {
            return Err(ProtocolError::UnexpectedPacket);
        }
        let control = self.payload[0];
        if usize::from(control) >= CONTROLS.len() {
            return Err(ProtocolError::InvalidControl);
        }
        let event = match self.payload[1] {
            value if value == EventType::Press as u8 => EventType::Press,
            value if value == EventType::Release as u8 => EventType::Release,
            value if value == EventType::Rotate as u8 => EventType::Rotate,
            _ => return Err(ProtocolError::InvalidValue),
        };
        Ok(ControlInput {
            control,
            event,
            value: i16::from_le_bytes([self.payload[2], self.payload[3]]),
        })
    }
}

fn validate_led(effect: Effect, secondary: Rgb, period_ms: u16) -> Result<(), ProtocolError> {
    let valid_period = match effect {
        Effect::Off | Effect::Solid => period_ms == 0,
        _ => (100..=60_000).contains(&period_ms),
    };
    if !valid_period || (effect != Effect::Pulse && secondary != Rgb::default()) {
        return Err(ProtocolError::InvalidValue);
    }
    Ok(())
}

pub fn control_id(value: &str) -> Result<u8, ProtocolError> {
    if let Ok(id) = value.parse::<u8>() {
        return CONTROLS
            .iter()
            .find(|control| control.id == id)
            .map(|control| control.id)
            .ok_or(ProtocolError::InvalidControl);
    }
    CONTROLS
        .iter()
        .find(|control| control.name == value)
        .map(|control| control.id)
        .ok_or(ProtocolError::InvalidControl)
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum ProtocolError {
    BadFrameSize,
    BadVersion,
    PayloadTooLong,
    InvalidColor,
    InvalidEffect,
    InvalidControl,
    InvalidValue,
    InvalidStatus,
    UnexpectedPacket,
}

impl fmt::Display for ProtocolError {
    fn fmt(&self, formatter: &mut fmt::Formatter<'_>) -> fmt::Result {
        write!(
            formatter,
            "{}",
            match self {
                Self::BadFrameSize => "packet must be exactly 20 bytes",
                Self::BadVersion => "unsupported protocol version",
                Self::PayloadTooLong => "payload exceeds 16 bytes",
                Self::InvalidColor => "color must be exactly #RRGGBB",
                Self::InvalidEffect => "unknown effect",
                Self::InvalidControl => "unknown control",
                Self::InvalidValue => "value is outside the protocol range",
                Self::InvalidStatus => "unknown ACK status",
                Self::UnexpectedPacket => "unexpected packet type or length",
            }
        )
    }
}

impl std::error::Error for ProtocolError {}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn set_led_golden_vector() {
        let packet = Packet::set_led(
            7,
            LedRequest {
                control: 2,
                effect: Effect::Breathe,
                primary: Rgb(0x4d, 0x8d, 0xff),
                secondary: Rgb::default(),
                period_ms: 1400,
                brightness: 255,
                ttl_seconds: 15,
            },
        )
        .unwrap();
        assert_eq!(
            packet.encode(),
            [
                1, 0x10, 7, 12, 2, 2, 0x4d, 0x8d, 0xff, 0, 0, 0, 0x78, 0x05, 255, 15, 0, 0, 0, 0
            ]
        );
        assert_eq!(Packet::decode(&packet.encode()).unwrap(), packet);
    }

    #[test]
    fn led_limits_match_the_wire_contract() {
        let valid = LedRequest {
            control: 0,
            effect: Effect::Breathe,
            primary: Rgb::default(),
            secondary: Rgb::default(),
            period_ms: 60_000,
            brightness: 0,
            ttl_seconds: 0,
        };
        assert!(Packet::set_led(0, valid).is_ok());
        assert!(
            Packet::set_led(
                0,
                LedRequest {
                    period_ms: 0,
                    brightness: 255,
                    ttl_seconds: 15,
                    ..valid
                }
            )
            .is_err()
        );
        assert!(
            Packet::set_led(
                0,
                LedRequest {
                    effect: Effect::Solid,
                    period_ms: 100,
                    brightness: 255,
                    ttl_seconds: 15,
                    ..valid
                }
            )
            .is_err()
        );
        assert!(
            Packet::set_led(
                0,
                LedRequest {
                    effect: Effect::Blink,
                    secondary: Rgb(1, 2, 3),
                    period_ms: 100,
                    brightness: 255,
                    ttl_seconds: 15,
                    ..valid
                }
            )
            .is_err()
        );
    }

    #[test]
    fn get_info_and_info_response_round_trip() {
        assert_eq!(
            Packet::get_info(9).encode(),
            [1, 1, 9, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0]
        );
        let info = Packet::new(
            MessageType::Info,
            9,
            &[1, 1, 2, 3, 0x3f, 0, 0, 0, 16, 13, 250, 0, 120, 0],
        )
        .unwrap()
        .info()
        .unwrap();
        assert_eq!(
            info,
            DeviceInfo {
                protocol_minor: 1,
                firmware_major: 1,
                firmware_minor: 2,
                firmware_patch: 3,
                capabilities: 0x3f,
                control_count: 16,
                led_count: 13,
                max_usb_led_ma: 250,
                max_battery_led_ma: 120,
            }
        );
    }

    #[test]
    fn set_all_uses_the_canonical_eleven_byte_payload() {
        let packet = Packet::set_all(
            10,
            AllLedRequest {
                effect: Effect::Pulse,
                primary: Rgb(1, 2, 3),
                secondary: Rgb(4, 5, 6),
                period_ms: 800,
                brightness: 200,
                ttl_seconds: 15,
            },
        )
        .unwrap();
        assert_eq!(packet.kind, MessageType::SetAll as u8);
        assert_eq!(packet.length, 11);
        assert_eq!(
            &packet.encode()[..15],
            &[1, 0x11, 10, 11, 4, 1, 2, 3, 4, 5, 6, 0x20, 0x03, 200, 15]
        );
    }

    #[test]
    fn strict_color_and_control_parsing() {
        assert_eq!("#31C7D9".parse::<Rgb>().unwrap(), Rgb(0x31, 0xc7, 0xd9));
        assert!("31C7D9".parse::<Rgb>().is_err());
        assert_eq!(control_id("agent-6").unwrap(), 5);
        assert_eq!(control_id("15").unwrap(), 15);
        assert!(control_id("16").is_err());
    }

    #[test]
    fn response_decoders_validate_type_length_and_values() {
        let ack = Packet::new(MessageType::Ack, 8, &[7, AckStatus::Forbidden as u8]).unwrap();
        assert_eq!(ack.ack().unwrap(), (7, AckStatus::Forbidden));
        let telemetry = Packet::new(MessageType::Telemetry, 9, &[83, 3, 0x74, 0x0E]).unwrap();
        assert_eq!(
            telemetry.telemetry().unwrap(),
            Telemetry {
                battery_percent: 83,
                flags: 3,
                battery_mv: 3700,
            }
        );
        let control = Packet::new(
            MessageType::ControlEvent,
            10,
            &[14, EventType::Rotate as u8, 0xff, 0xff],
        )
        .unwrap();
        assert_eq!(
            control.control_input().unwrap(),
            ControlInput {
                control: 14,
                event: EventType::Rotate,
                value: -1,
            }
        );
    }

    #[test]
    fn ipc_control_event_matches_control_and_signed_wire_bounds() {
        let accepted = r#"{"v":1,"type":"control_event","control":14,"event":"rotate","value":32767,"selected_client_id":null}"#;
        assert!(parse_ipc_line(accepted).is_ok());
        let rejected = r#"{"v":1,"type":"control_event","control":14,"event":"rotate","value":32768,"selected_client_id":null}"#;
        assert!(parse_ipc_line(rejected).is_err());
        let obsolete_control = r#"{"v":1,"type":"control_event","control":16,"event":"press","value":1,"selected_client_id":null}"#;
        assert!(parse_ipc_line(obsolete_control).is_err());
    }

    #[test]
    fn encoding_canonicalizes_unused_payload_bytes() {
        let mut frame = [0xff; PACKET_SIZE];
        frame[0] = PROTOCOL_MAJOR;
        frame[1] = MessageType::GetInfo as u8;
        frame[2] = 3;
        frame[3] = 0;
        let encoded = Packet::decode(&frame).unwrap().encode();
        assert_eq!(encoded, Packet::get_info(3).encode());
    }

    #[test]
    fn malformed_frames_are_rejected() {
        assert_eq!(Packet::decode(&[0; 19]), Err(ProtocolError::BadFrameSize));
        let mut frame = [0; 20];
        frame[0] = 2;
        assert_eq!(Packet::decode(&frame), Err(ProtocolError::BadVersion));
    }
}
