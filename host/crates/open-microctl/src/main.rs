// SPDX-FileCopyrightText: 2026 Open Micro Contributors
// SPDX-License-Identifier: Apache-2.0

use anyhow::{Context, Result, bail};
use clap::{Args, Parser, Subcommand};
use open_micro_protocol::{
    ClientKind, Effect, IPC_VERSION, IpcMessage, LedRequest, Register, ReleaseLed, Rgb, SetLed,
    VersionOnly, control_id,
};
use std::{env, path::PathBuf, str::FromStr, time::Duration};
use tokio::io::{AsyncBufReadExt, AsyncRead, AsyncWrite, AsyncWriteExt, BufReader};

#[derive(Parser)]
#[command(
    name = "open-microctl",
    about = "Inspect and control the Open Micro daemon"
)]
struct Cli {
    #[arg(long)]
    socket: Option<PathBuf>,
    #[arg(long)]
    state: Option<PathBuf>,
    #[command(subcommand)]
    command: Command,
}

#[derive(Subcommand)]
enum Command {
    List,
    Doctor,
    Profile,
    Led {
        #[command(subcommand)]
        command: LedCommand,
    },
    Bootloader,
}

#[derive(Subcommand)]
enum LedCommand {
    Set(SetArgs),
    Release { control: String },
}

#[derive(Args)]
struct SetArgs {
    control: String,
    #[arg(long)]
    effect: String,
    #[arg(long)]
    primary: String,
    #[arg(long, default_value = "#000000")]
    secondary: String,
    #[arg(long, default_value_t = 0)]
    period: u16,
    #[arg(long, default_value_t = 255)]
    brightness: u8,
    #[arg(long, default_value_t = 15)]
    ttl: u8,
}

#[cfg(unix)]
fn default_endpoint() -> PathBuf {
    if let Some(endpoint) = env::var_os("OPEN_MICRO_SOCKET") {
        return PathBuf::from(endpoint);
    }
    #[cfg(target_os = "linux")]
    if let Some(runtime) = env::var_os("XDG_RUNTIME_DIR") {
        return PathBuf::from(runtime).join("open-micro.sock");
    }
    let uid = unsafe { libc::geteuid() };
    env::var_os("TMPDIR")
        .map(PathBuf::from)
        .unwrap_or_else(env::temp_dir)
        .join(format!("open-micro-{uid}.sock"))
}

#[cfg(windows)]
fn default_endpoint() -> PathBuf {
    if let Some(endpoint) = env::var_os("OPEN_MICRO_SOCKET") {
        return PathBuf::from(endpoint);
    }
    PathBuf::from(r"\\.\pipe\open-micro")
}

#[tokio::main]
async fn main() -> Result<()> {
    let cli = Cli::parse();
    let state_path = cli.state;
    let endpoint = cli.socket.unwrap_or_else(default_endpoint);
    match cli.command {
        Command::Profile => print_profile(state_path.as_deref()),
        command => connect_and_run(&endpoint, command).await,
    }
}

#[cfg(unix)]
async fn connect_and_run(endpoint: &std::path::Path, command: Command) -> Result<()> {
    let stream = tokio::net::UnixStream::connect(endpoint)
        .await
        .with_context(|| format!("connect to {}; is open-microd running?", endpoint.display()))?;
    run(stream, command).await
}

#[cfg(windows)]
async fn connect_and_run(endpoint: &std::path::Path, command: Command) -> Result<()> {
    let stream = tokio::net::windows::named_pipe::ClientOptions::new()
        .open(endpoint.to_string_lossy().as_ref())
        .with_context(|| format!("connect to {}; is open-microd running?", endpoint.display()))?;
    run(stream, command).await
}

async fn run<S>(stream: S, command: Command) -> Result<()>
where
    S: AsyncRead + AsyncWrite + Unpin,
{
    let (reader, mut writer) = tokio::io::split(stream);
    let mut reader = BufReader::new(reader);
    let initial = read_message(&mut reader)
        .await
        .context("daemon did not send device state")?;
    let device = match initial {
        IpcMessage::DeviceState(value) => value,
        IpcMessage::Error(value) => bail!("{}: {}", value.code, value.message),
        _ => bail!("unexpected daemon greeting"),
    };

    register(&mut reader, &mut writer).await?;

    match command {
        Command::List => {
            println!(
                "device: {} transport={} battery={} charging={}",
                if device.connected {
                    "connected"
                } else {
                    "disconnected"
                },
                device.transport.as_deref().unwrap_or("none"),
                device
                    .battery_percent
                    .map(|value| format!("{value}%"))
                    .unwrap_or_else(|| "unknown".into()),
                device.charging
            );
            for control in open_micro_protocol::CONTROLS {
                println!(
                    "{:>2} {:<18} {}",
                    control.id,
                    control.name,
                    if control.led { "led" } else { "input" }
                );
            }
        }
        Command::Doctor => {
            println!("ipc: ok");
            if device.connected {
                println!(
                    "device: ok ({})",
                    device.transport.as_deref().unwrap_or("unknown")
                );
            } else {
                bail!("device: disconnected");
            }
        }
        Command::Led { command } => match command {
            LedCommand::Set(args) => {
                let control = led_control(&args.control)?;
                let effect = Effect::from_str(&args.effect).map_err(anyhow::Error::msg)?;
                let primary = Rgb::from_str(&args.primary).map_err(anyhow::Error::msg)?;
                let secondary = Rgb::from_str(&args.secondary).map_err(anyhow::Error::msg)?;
                open_micro_protocol::Packet::set_led(
                    0,
                    LedRequest {
                        control,
                        effect,
                        primary,
                        secondary,
                        period_ms: args.period,
                        brightness: args.brightness,
                        ttl_seconds: args.ttl,
                    },
                )
                .map_err(anyhow::Error::msg)?;
                send(
                    &mut writer,
                    &IpcMessage::SetLed(SetLed {
                        v: IPC_VERSION,
                        control,
                        effect: effect.name().into(),
                        primary: primary.to_string(),
                        secondary: Some(secondary.to_string()),
                        period_ms: args.period,
                        brightness: args.brightness,
                        ttl_seconds: args.ttl,
                    }),
                )
                .await?;
                reject_immediate_error(&mut reader).await?;
                println!(
                    "set {} for {}s",
                    open_micro_protocol::CONTROLS[usize::from(control)].name,
                    args.ttl
                );
            }
            LedCommand::Release { control } => {
                let control = led_control(&control)?;
                send(
                    &mut writer,
                    &IpcMessage::ReleaseLed(ReleaseLed {
                        v: IPC_VERSION,
                        control,
                    }),
                )
                .await?;
                reject_immediate_error(&mut reader).await?;
                println!(
                    "released {}",
                    open_micro_protocol::CONTROLS[usize::from(control)].name
                );
            }
        },
        Command::Bootloader => {
            if device.transport.as_deref() != Some("usb") {
                bail!("bootloader requires an active USB transport");
            }
            send(
                &mut writer,
                &IpcMessage::Bootloader(VersionOnly { v: IPC_VERSION }),
            )
            .await?;
            reject_immediate_error(&mut reader).await?;
            println!("bootloader request sent");
        }
        Command::Profile => unreachable!(),
    }
    Ok(())
}

fn led_control(value: &str) -> Result<u8> {
    let control = control_id(value).map_err(anyhow::Error::msg)?;
    if control >= open_micro_protocol::LED_COUNT {
        bail!("control has no LED");
    }
    Ok(control)
}

async fn register<R, W>(reader: &mut BufReader<R>, writer: &mut W) -> Result<()>
where
    R: AsyncRead + Unpin,
    W: AsyncWrite + Unpin,
{
    let client_id = format!("cli-{}", std::process::id());
    send(
        writer,
        &IpcMessage::Register(Register {
            v: IPC_VERSION,
            client_id: client_id.clone(),
            label: "open-microctl".into(),
            kind: ClientKind::Cli,
        }),
    )
    .await?;
    loop {
        match read_message(reader).await? {
            IpcMessage::Registered(value) if value.client_id == client_id => return Ok(()),
            IpcMessage::Error(value) => bail!("{}: {}", value.code, value.message),
            _ => continue,
        }
    }
}

async fn reject_immediate_error<R>(reader: &mut BufReader<R>) -> Result<()>
where
    R: AsyncRead + Unpin,
{
    match tokio::time::timeout(Duration::from_millis(150), read_message(reader)).await {
        Ok(Ok(IpcMessage::Error(value))) => bail!("{}: {}", value.code, value.message),
        Ok(Err(error)) => Err(error),
        _ => Ok(()),
    }
}

async fn send<W>(writer: &mut W, message: &IpcMessage) -> Result<()>
where
    W: AsyncWrite + Unpin,
{
    let mut line = serde_json::to_vec(message)?;
    line.push(b'\n');
    writer.write_all(&line).await?;
    Ok(())
}

async fn read_message<R>(reader: &mut BufReader<R>) -> Result<IpcMessage>
where
    R: AsyncRead + Unpin,
{
    let mut line = String::new();
    let count = reader.read_line(&mut line).await?;
    if count == 0 {
        bail!("daemon closed the connection");
    }
    if line.len() > 65_537 || !line.ends_with('\n') {
        bail!("invalid daemon framing");
    }
    line.pop();
    open_micro_protocol::parse_ipc_line(&line).map_err(anyhow::Error::msg)
}

fn print_profile(path: Option<&std::path::Path>) -> Result<()> {
    let path = path
        .map(std::path::Path::to_path_buf)
        .unwrap_or_else(open_microd::state::default_path);
    let state = open_microd::state::load(&path)?;
    for (name, entry) in [
        ("idle", &state.profile.idle),
        ("thinking", &state.profile.thinking),
        ("running", &state.profile.running),
        ("waiting", &state.profile.waiting),
        ("done", &state.profile.done),
        ("error", &state.profile.error),
    ] {
        println!(
            "{name:<8} {:<7} {} {}ms brightness={}",
            entry.effect, entry.primary, entry.period_ms, entry.brightness
        );
    }
    println!(
        "lease={}s refresh={}ms",
        state.settings.device_lease_seconds, state.settings.refresh_ms
    );
    if let Some(firmware) = state.firmware {
        println!(
            "firmware={} protocol=1.{} capabilities=0x{:08X} transport={}",
            firmware.version, firmware.protocol_minor, firmware.capabilities, firmware.transport
        );
    }
    Ok(())
}
