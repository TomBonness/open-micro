// SPDX-FileCopyrightText: 2026 Open Micro Contributors
// SPDX-License-Identifier: Apache-2.0

import { createConnection } from "node:net";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { setTimeout as sleep } from "node:timers/promises";

const argument = (name: string): string | undefined => {
  const index = process.argv.indexOf(name);
  return index >= 0 ? process.argv[index + 1] : undefined;
};
const endpoint = argument("--socket") ?? process.env.OPEN_MICRO_SOCKET ?? (
  process.platform === "win32"
    ? String.raw`\\.\pipe\open-micro`
    : process.platform === "linux" && process.env.XDG_RUNTIME_DIR
      ? join(process.env.XDG_RUNTIME_DIR, "open-micro.sock")
      : join(tmpdir(), `open-micro-${process.getuid?.() ?? 0}.sock`)
);
const holdMs = Number.parseInt(argument("--hold-ms") ?? "1000", 10);
if (!Number.isInteger(holdMs) || holdMs < 50 || holdMs > 60_000) throw new Error("--hold-ms must be 50..60000");

const clientId = `example:${process.pid}`;
const socket = createConnection(endpoint);
socket.setEncoding("utf8");
const send = (message: object): void => { socket.write(`${JSON.stringify(message)}\n`); };
let buffer = "";

const connected = Promise.withResolvers<void>();
socket.once("connect", connected.resolve);
socket.once("error", connected.reject);
await connected.promise;
send({ v: 1, type: "register", client_id: clientId, label: "Generic state producer", kind: "agent" });

const registered = Promise.withResolvers<void>();
socket.on("data", (chunk: string) => {
  buffer += chunk;
  for (;;) {
    const newline = buffer.indexOf("\n");
    if (newline < 0) return;
    const message = JSON.parse(buffer.slice(0, newline)) as { type?: string; client_id?: string; code?: string; message?: string };
    buffer = buffer.slice(newline + 1);
    if (message.type === "registered" && message.client_id === clientId) registered.resolve();
    if (message.type === "error") registered.reject(new Error(`${message.code}: ${message.message}`));
  }
});
socket.once("error", registered.reject);
await registered.promise;

const heartbeat = setInterval(() => send({ v: 1, type: "heartbeat", client_id: clientId }), 5_000);
for (const state of ["idle", "thinking", "running", "waiting", "done", "error"] as const) {
  console.log(state);
  send({ v: 1, type: "agent_state", client_id: clientId, state, detail: "generic IPC example" });
  await sleep(holdMs);
}
clearInterval(heartbeat);
send({ v: 1, type: "unregister", client_id: clientId });
socket.end();
