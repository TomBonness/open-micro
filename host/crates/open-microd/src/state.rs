// SPDX-FileCopyrightText: 2026 Open Micro Contributors
// SPDX-License-Identifier: Apache-2.0

use anyhow::{Context, Result, bail};
use open_micro_protocol::{
    DeviceInfo, Effect, HOST_LEASE_SECONDS, HOST_REFRESH_SECONDS, HostState, LedRequest, Packet,
    Rgb,
};
use serde::{Deserialize, Serialize};
use std::{
    env, fs,
    path::{Path, PathBuf},
    str::FromStr,
};

pub const STATE_VERSION: u8 = 1;
pub const DEFAULT_DEVICE_LEASE_SECONDS: u8 = HOST_LEASE_SECONDS as u8;
pub const DEFAULT_REFRESH_MS: u64 = HOST_REFRESH_SECONDS * 1_000;

#[derive(Clone, Debug, Deserialize, Eq, PartialEq, Serialize)]
#[serde(deny_unknown_fields)]
pub struct ProfileEntry {
    pub effect: String,
    pub primary: String,
    pub secondary: String,
    pub period_ms: u16,
    pub brightness: u8,
}

impl ProfileEntry {
    pub fn led(&self, control: u8, ttl_seconds: u8) -> Result<LedRequest> {
        let request = LedRequest {
            control,
            effect: Effect::from_str(&self.effect).map_err(anyhow::Error::msg)?,
            primary: Rgb::from_str(&self.primary).map_err(anyhow::Error::msg)?,
            secondary: Rgb::from_str(&self.secondary).map_err(anyhow::Error::msg)?,
            period_ms: self.period_ms,
            brightness: self.brightness,
            ttl_seconds,
        };
        Packet::set_led(0, request).map_err(anyhow::Error::msg)?;
        Ok(request)
    }
}

#[derive(Clone, Debug, Deserialize, Eq, PartialEq, Serialize)]
#[serde(deny_unknown_fields)]
pub struct HostProfile {
    pub idle: ProfileEntry,
    pub thinking: ProfileEntry,
    pub running: ProfileEntry,
    pub waiting: ProfileEntry,
    pub done: ProfileEntry,
    pub error: ProfileEntry,
}

impl HostProfile {
    pub fn entry(&self, state: HostState) -> &ProfileEntry {
        match state {
            HostState::Idle => &self.idle,
            HostState::Thinking => &self.thinking,
            HostState::Running => &self.running,
            HostState::Waiting => &self.waiting,
            HostState::Done => &self.done,
            HostState::Error => &self.error,
        }
    }
}

impl Default for HostProfile {
    fn default() -> Self {
        fn entry(effect: &str, primary: &str, period_ms: u16, brightness: u8) -> ProfileEntry {
            ProfileEntry {
                effect: effect.into(),
                primary: primary.into(),
                secondary: "#000000".into(),
                period_ms,
                brightness,
            }
        }
        Self {
            idle: entry("solid", "#202020", 0, 64),
            thinking: entry("breathe", "#4D8DFF", 1_400, 255),
            running: entry("pulse", "#31C7D9", 800, 255),
            waiting: entry("blink", "#FF9F0A", 900, 255),
            done: entry("solid", "#30D158", 0, 255),
            error: entry("blink", "#FF453A", 700, 255),
        }
    }
}

#[derive(Clone, Debug, Deserialize, Eq, PartialEq, Serialize)]
#[serde(deny_unknown_fields)]
pub struct HostSettings {
    pub device_lease_seconds: u8,
    pub refresh_ms: u64,
}

impl Default for HostSettings {
    fn default() -> Self {
        Self {
            device_lease_seconds: DEFAULT_DEVICE_LEASE_SECONDS,
            refresh_ms: DEFAULT_REFRESH_MS,
        }
    }
}

#[derive(Clone, Debug, Deserialize, Eq, PartialEq, Serialize)]
#[serde(deny_unknown_fields)]
pub struct FirmwareMetadata {
    pub protocol_minor: u8,
    pub version: String,
    pub capabilities: u32,
    pub control_count: u8,
    pub led_count: u8,
    pub max_usb_led_ma: u16,
    pub max_battery_led_ma: u16,
    pub transport: String,
}

impl FirmwareMetadata {
    pub fn from_info(info: DeviceInfo, transport: &str) -> Self {
        Self {
            protocol_minor: info.protocol_minor,
            version: format!(
                "{}.{}.{}",
                info.firmware_major, info.firmware_minor, info.firmware_patch
            ),
            capabilities: info.capabilities,
            control_count: info.control_count,
            led_count: info.led_count,
            max_usb_led_ma: info.max_usb_led_ma,
            max_battery_led_ma: info.max_battery_led_ma,
            transport: transport.into(),
        }
    }
}

#[derive(Clone, Debug, Deserialize, Eq, PartialEq, Serialize)]
#[serde(deny_unknown_fields)]
pub struct PersistentState {
    pub version: u8,
    pub profile: HostProfile,
    pub settings: HostSettings,
    #[serde(default)]
    pub firmware: Option<FirmwareMetadata>,
}

impl Default for PersistentState {
    fn default() -> Self {
        Self {
            version: STATE_VERSION,
            profile: HostProfile::default(),
            settings: HostSettings::default(),
            firmware: None,
        }
    }
}

impl PersistentState {
    pub fn validate(&self) -> Result<()> {
        if self.version != STATE_VERSION {
            bail!("unsupported host state version {}", self.version);
        }
        if self.settings.device_lease_seconds == 0 {
            bail!("device_lease_seconds must be 1..255");
        }
        let lease_ms = u64::from(self.settings.device_lease_seconds) * 1_000;
        if self.settings.refresh_ms == 0 || self.settings.refresh_ms >= lease_ms {
            bail!("refresh_ms must be positive and shorter than the device lease");
        }
        for state in [
            HostState::Idle,
            HostState::Thinking,
            HostState::Running,
            HostState::Waiting,
            HostState::Done,
            HostState::Error,
        ] {
            self.profile
                .entry(state)
                .led(0, self.settings.device_lease_seconds)
                .with_context(|| format!("invalid {state:?} profile"))?;
        }
        Ok(())
    }
}

pub fn default_path() -> PathBuf {
    if let Some(path) = env::var_os("OPEN_MICRO_STATE") {
        return PathBuf::from(path);
    }
    #[cfg(target_os = "windows")]
    if let Some(path) = env::var_os("LOCALAPPDATA") {
        return PathBuf::from(path).join("Open Micro").join("state.json");
    }
    #[cfg(target_os = "macos")]
    if let Some(path) = env::var_os("HOME") {
        return PathBuf::from(path)
            .join("Library")
            .join("Application Support")
            .join("Open Micro")
            .join("state.json");
    }
    if let Some(path) = env::var_os("XDG_STATE_HOME") {
        return PathBuf::from(path).join("open-micro").join("state.json");
    }
    if let Some(path) = env::var_os("HOME") {
        return PathBuf::from(path)
            .join(".local")
            .join("state")
            .join("open-micro")
            .join("state.json");
    }
    env::temp_dir().join("open-micro-state.json")
}

pub fn load(path: &Path) -> Result<PersistentState> {
    if !path.exists() {
        let state = PersistentState::default();
        save(path, &state)?;
        return Ok(state);
    }
    let bytes = fs::read(path).with_context(|| format!("read host state {}", path.display()))?;
    let state: PersistentState = serde_json::from_slice(&bytes)
        .with_context(|| format!("parse host state {}", path.display()))?;
    state.validate()?;
    Ok(state)
}

pub fn save(path: &Path, state: &PersistentState) -> Result<()> {
    state.validate()?;
    if let Some(parent) = path.parent() {
        fs::create_dir_all(parent)
            .with_context(|| format!("create host state directory {}", parent.display()))?;
    }
    let mut bytes = serde_json::to_vec_pretty(state)?;
    bytes.push(b'\n');
    let file_name = path
        .file_name()
        .and_then(|value| value.to_str())
        .unwrap_or("state.json");
    let temporary = path.with_file_name(format!(".{file_name}.{}.tmp", std::process::id()));
    fs::write(&temporary, bytes)
        .with_context(|| format!("write host state {}", temporary.display()))?;
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        fs::set_permissions(&temporary, fs::Permissions::from_mode(0o600))?;
    }
    fs::rename(&temporary, path)
        .with_context(|| format!("replace host state {}", path.display()))?;
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn state_round_trip_is_strict_and_deterministic() {
        let directory = tempfile::tempdir().unwrap();
        let path = directory.path().join("state.json");
        let state = load(&path).unwrap();
        let first = fs::read(&path).unwrap();
        save(&path, &state).unwrap();
        assert_eq!(fs::read(&path).unwrap(), first);
        let mut invalid = state;
        invalid.settings.refresh_ms = 15_000;
        assert!(save(&path, &invalid).is_err());
    }

    #[test]
    fn firmware_metadata_preserves_device_identity() {
        let metadata = FirmwareMetadata::from_info(
            DeviceInfo {
                protocol_minor: 0,
                firmware_major: 0,
                firmware_minor: 1,
                firmware_patch: 0,
                capabilities: 0x3f,
                control_count: 16,
                led_count: 13,
                max_usb_led_ma: 250,
                max_battery_led_ma: 120,
            },
            "usb",
        );
        assert_eq!(metadata.version, "0.1.0");
        assert_eq!(metadata.transport, "usb");
    }
}
