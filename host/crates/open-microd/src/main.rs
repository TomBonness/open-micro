// SPDX-FileCopyrightText: 2026 Open Micro Contributors
// SPDX-License-Identifier: Apache-2.0

use anyhow::{Context, Result};
use clap::{Parser, ValueEnum};
use open_microd::{ipc, transport::TransportMode};
use std::{net::SocketAddr, path::PathBuf};

#[derive(Clone, Copy, Debug, ValueEnum)]
enum Mode {
    Auto,
    Usb,
    Ble,
    Sim,
}

impl From<Mode> for TransportMode {
    fn from(value: Mode) -> Self {
        match value {
            Mode::Auto => Self::Auto,
            Mode::Usb => Self::Usb,
            Mode::Ble => Self::Ble,
            Mode::Sim => Self::Sim,
        }
    }
}

#[derive(Parser)]
#[command(
    name = "open-microd",
    about = "Open Micro transport and local IPC daemon"
)]
struct Args {
    #[arg(long, value_enum, default_value = "auto")]
    transport: Mode,
    #[arg(long)]
    socket: Option<PathBuf>,
    #[arg(long, default_value = "127.0.0.1:47950")]
    sim_addr: String,
    #[arg(long)]
    state: Option<PathBuf>,
}

#[tokio::main]
async fn main() -> Result<()> {
    let args = Args::parse();
    let endpoint = args.socket.unwrap_or_else(ipc::default_endpoint);
    let sim_addr: SocketAddr = args.sim_addr.parse().context("invalid --sim-addr")?;
    if let Some(state) = args.state {
        open_microd::run_with_state(&endpoint, args.transport.into(), sim_addr, &state).await
    } else {
        open_microd::run(&endpoint, args.transport.into(), sim_addr).await
    }
}
