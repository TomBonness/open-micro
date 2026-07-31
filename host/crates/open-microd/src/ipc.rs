// SPDX-FileCopyrightText: 2026 Open Micro Contributors
// SPDX-License-Identifier: Apache-2.0

use anyhow::{Context, Result, bail};
use open_micro_protocol::{ErrorMessage, IPC_VERSION, IpcMessage, parse_ipc_line};
use std::{
    env,
    path::{Path, PathBuf},
    sync::atomic::{AtomicU64, Ordering},
};
use tokio::{
    io::{AsyncRead, AsyncReadExt, AsyncWrite, AsyncWriteExt},
    sync::mpsc,
};

pub const MAX_LINE: usize = 65_536;
static NEXT_CONNECTION: AtomicU64 = AtomicU64::new(1);

#[derive(Debug)]
pub enum ConnectionEvent {
    Opened {
        id: u64,
        sender: mpsc::Sender<IpcMessage>,
    },
    Message {
        id: u64,
        message: IpcMessage,
    },
    Closed {
        id: u64,
    },
}

#[cfg(unix)]
pub fn default_endpoint() -> PathBuf {
    if let Some(endpoint) = env::var_os("OPEN_MICRO_SOCKET") {
        return PathBuf::from(endpoint);
    }
    #[cfg(target_os = "linux")]
    if let Some(runtime) = env::var_os("XDG_RUNTIME_DIR") {
        return PathBuf::from(runtime).join("open-micro.sock");
    }
    let temp = env::var_os("TMPDIR")
        .map(PathBuf::from)
        .unwrap_or_else(env::temp_dir);
    let uid = unsafe { libc::geteuid() };
    temp.join(format!("open-micro-{uid}.sock"))
}

#[cfg(windows)]
pub fn default_endpoint() -> PathBuf {
    if let Some(endpoint) = env::var_os("OPEN_MICRO_SOCKET") {
        return PathBuf::from(endpoint);
    }
    PathBuf::from(r"\\.\pipe\open-micro")
}

#[cfg(unix)]
pub async fn serve(endpoint: &Path) -> Result<mpsc::Receiver<ConnectionEvent>> {
    use std::{
        io::ErrorKind,
        os::unix::{
            fs::{FileTypeExt, PermissionsExt},
            net::{UnixListener as StdUnixListener, UnixStream as StdUnixStream},
        },
    };
    use tokio::net::UnixListener;

    if let Ok(metadata) = std::fs::symlink_metadata(endpoint) {
        if !metadata.file_type().is_socket() {
            bail!(
                "IPC endpoint exists and is not a socket: {}",
                endpoint.display()
            );
        }
        match StdUnixStream::connect(endpoint) {
            Ok(_) => bail!("IPC endpoint is already served: {}", endpoint.display()),
            Err(error) if error.kind() == ErrorKind::ConnectionRefused => {
                std::fs::remove_file(endpoint).context("remove stale IPC socket")?;
            }
            Err(error) if error.kind() == ErrorKind::NotFound => {}
            Err(error) => {
                return Err(error)
                    .with_context(|| format!("probe existing IPC socket {}", endpoint.display()));
            }
        }
    }
    if let Some(parent) = endpoint.parent() {
        std::fs::create_dir_all(parent).context("create IPC directory")?;
    }
    let listener =
        StdUnixListener::bind(endpoint).with_context(|| format!("bind {}", endpoint.display()))?;
    std::fs::set_permissions(endpoint, std::fs::Permissions::from_mode(0o600))
        .context("set IPC mode 0600")?;
    listener.set_nonblocking(true)?;
    let listener = UnixListener::from_std(listener)?;
    let (events_tx, events_rx) = mpsc::channel(256);
    tokio::spawn(async move {
        loop {
            let Ok((stream, _)) = listener.accept().await else {
                break;
            };
            spawn_connection(stream, events_tx.clone());
        }
    });
    Ok(events_rx)
}

#[cfg(windows)]
pub async fn serve(endpoint: &Path) -> Result<mpsc::Receiver<ConnectionEvent>> {
    use tokio::net::windows::named_pipe::ServerOptions;
    let name = endpoint.to_string_lossy().into_owned();
    let (events_tx, events_rx) = mpsc::channel(256);
    tokio::spawn(async move {
        let mut first = true;
        loop {
            let mut options = ServerOptions::new();
            if first {
                options.first_pipe_instance(true);
                first = false;
            }
            let Ok(server) = options.create(&name) else {
                break;
            };
            if server.connect().await.is_err() {
                continue;
            }
            spawn_connection(server, events_tx.clone());
        }
    });
    Ok(events_rx)
}

fn spawn_connection<S>(stream: S, events: mpsc::Sender<ConnectionEvent>)
where
    S: AsyncRead + AsyncWrite + Send + Unpin + 'static,
{
    let id = NEXT_CONNECTION.fetch_add(1, Ordering::Relaxed);
    let (reader, writer) = tokio::io::split(stream);
    let (out_tx, mut out_rx) = mpsc::channel::<IpcMessage>(64);
    let error_tx = out_tx.clone();
    let opened = events.clone();
    tokio::spawn(async move {
        let mut writer = writer;
        while let Some(message) = out_rx.recv().await {
            let Ok(mut line) = serde_json::to_vec(&message) else {
                break;
            };
            line.push(b'\n');
            if writer.write_all(&line).await.is_err() {
                break;
            }
        }
        let _ = writer.shutdown().await;
    });
    tokio::spawn(async move {
        if opened
            .send(ConnectionEvent::Opened { id, sender: out_tx })
            .await
            .is_err()
        {
            return;
        }
        if let Err(error) = read_messages(id, reader, &opened).await {
            let _ = error_tx
                .send(IpcMessage::Error(ErrorMessage {
                    v: IPC_VERSION,
                    code: "invalid_request".into(),
                    message: error.to_string().chars().take(512).collect(),
                }))
                .await;
        }
        let _ = opened.send(ConnectionEvent::Closed { id }).await;
    });
}

async fn read_messages<R>(
    id: u64,
    mut reader: R,
    events: &mpsc::Sender<ConnectionEvent>,
) -> Result<()>
where
    R: AsyncRead + Unpin,
{
    let mut line = Vec::with_capacity(1024);
    let mut byte = [0_u8; 1];
    loop {
        line.clear();
        loop {
            let count = reader.read(&mut byte).await?;
            if count == 0 {
                if line.is_empty() {
                    return Ok(());
                }
                bail!("IPC line missing newline");
            }
            if byte[0] == b'\n' {
                break;
            }
            if byte[0] == 0 || line.len() >= MAX_LINE {
                bail!("invalid IPC framing");
            }
            line.push(byte[0]);
        }
        let text = std::str::from_utf8(&line).context("IPC is not UTF-8")?;
        let message = parse_ipc_line(text).map_err(anyhow::Error::msg)?;
        if let IpcMessage::SetLed(value) = &message
            && value.period_ms > 60_000
        {
            bail!("period_ms must be 0..60000");
        }
        events
            .send(ConnectionEvent::Message { id, message })
            .await
            .context("daemon stopped")?;
    }
}

#[cfg(all(test, unix))]
mod tests {
    use super::*;
    use open_micro_protocol::{ClientKind, IpcMessage, Register};
    use std::os::unix::fs::PermissionsExt;
    use tokio::{
        io::{AsyncBufReadExt, AsyncWriteExt, BufReader},
        net::UnixStream,
    };

    #[tokio::test]
    async fn socket_is_private_and_frames_lines() {
        let directory = tempfile::tempdir().unwrap();
        let endpoint = directory.path().join("open-micro.sock");
        let mut events = serve(&endpoint).await.unwrap();
        assert_eq!(
            std::fs::metadata(&endpoint).unwrap().permissions().mode() & 0o777,
            0o600
        );
        let mut client = UnixStream::connect(&endpoint).await.unwrap();
        client.write_all(b"{\"type\":\"register\",\"v\":1,\"client_id\":\"test\",\"label\":\"Test\",\"kind\":\"agent\"}\n").await.unwrap();
        assert!(matches!(
            events.recv().await,
            Some(ConnectionEvent::Opened { .. })
        ));
        let Some(ConnectionEvent::Message {
            message:
                IpcMessage::Register(Register {
                    kind: ClientKind::Agent,
                    ..
                }),
            ..
        }) = events.recv().await
        else {
            panic!("missing register")
        };
    }

    #[tokio::test]
    async fn active_socket_is_never_unlinked() {
        let directory = tempfile::tempdir().unwrap();
        let endpoint = directory.path().join("open-micro.sock");
        let _events = serve(&endpoint).await.unwrap();

        let error = serve(&endpoint).await.unwrap_err();
        assert!(error.to_string().contains("already served"));
        UnixStream::connect(&endpoint).await.unwrap();
    }

    #[tokio::test]
    async fn malformed_request_receives_an_error_before_close() {
        let directory = tempfile::tempdir().unwrap();
        let endpoint = directory.path().join("open-micro.sock");
        let _events = serve(&endpoint).await.unwrap();
        let mut client = UnixStream::connect(&endpoint).await.unwrap();
        client
            .write_all(b"{\"v\":1,\"type\":\"unknown\"}\n")
            .await
            .unwrap();
        let mut response = String::new();
        BufReader::new(client)
            .read_line(&mut response)
            .await
            .unwrap();
        let message = open_micro_protocol::parse_ipc_line(response.trim_end()).unwrap();
        let IpcMessage::Error(error) = message else {
            panic!("expected protocol error");
        };
        assert_eq!(error.code, "invalid_request");
    }
}
