// SPDX-FileCopyrightText: 2026 Open Micro Contributors
// SPDX-License-Identifier: Apache-2.0

use anyhow::{Context, Result};
use clap::Parser;
use std::net::SocketAddr;

#[derive(Parser)]
#[command(
    name = "open-micro-sim",
    about = "Open Micro packet and control simulator"
)]
struct Args {
    #[arg(long, default_value = "127.0.0.1:47950")]
    device_addr: String,
    #[arg(long, default_value = "127.0.0.1:47951")]
    control_addr: String,
}

#[tokio::main]
async fn main() -> Result<()> {
    let args = Args::parse();
    let device_addr: SocketAddr = args.device_addr.parse().context("invalid --device-addr")?;
    let control_addr: SocketAddr = args
        .control_addr
        .parse()
        .context("invalid --control-addr")?;
    open_micro_sim::run(device_addr, control_addr).await
}
