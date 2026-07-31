// SPDX-FileCopyrightText: 2026 Open Micro Contributors
// SPDX-License-Identifier: Apache-2.0

import assert from "node:assert/strict";
import { EventEmitter, once } from "node:events";
import { mkdtemp, rm } from "node:fs/promises";
import { createServer, type Server, type Socket } from "node:net";
import { tmpdir } from "node:os";
import { join } from "node:path";
import test from "node:test";
import {
  encodeClientMessage,
  OpenMicroClient,
  parseDaemonMessage,
  type ControlInput,
  type OpenMicroStatus,
} from "./client.js";

interface ReceivedMessage {
  connection: number;
  message: Record<string, unknown>;
}

interface MockDaemon {
  endpoint: string;
  messages: ReceivedMessage[];
  sockets: Socket[];
  server: Server;
  directory: string;
  events: EventEmitter;
}

function waitForMessage(
  mock: MockDaemon,
  predicate: (record: ReceivedMessage) => boolean,
): Promise<ReceivedMessage> {
  const existing = mock.messages.find(predicate);
  if (existing) return Promise.resolve(existing);
  const { promise, resolve } = Promise.withResolvers<ReceivedMessage>();
  const listener = (record: ReceivedMessage): void => {
    if (!predicate(record)) return;
    mock.events.off("message", listener);
    resolve(record);
  };
  mock.events.on("message", listener);
  return promise;
}

function waitForConnection(mock: MockDaemon, connection: number): Promise<void> {
  if (mock.sockets.length >= connection) return Promise.resolve();
  const { promise, resolve } = Promise.withResolvers<void>();
  const listener = (connected: number): void => {
    if (connected < connection) return;
    mock.events.off("connection", listener);
    resolve();
  };
  mock.events.on("connection", listener);
  return promise;
}

async function startMockDaemon(onRegistered?: (socket: Socket, connection: number) => void): Promise<MockDaemon> {
  const directory = await mkdtemp(join(tmpdir(), "open-micro-omp-test-"));
  const endpoint = join(directory, "daemon.sock");
  const messages: ReceivedMessage[] = [];
  const sockets: Socket[] = [];
  const events = new EventEmitter();
  const server = createServer((socket) => {
    const connection = sockets.push(socket);
    events.emit("connection", connection);
    let buffer = "";
    socket.setEncoding("utf8");
    socket.write(`${JSON.stringify({
      v: 1,
      type: "device_state",
      connected: true,
      transport: "sim",
      battery_percent: 73,
      charging: false,
    })}\n`);
    socket.on("data", (chunk: string) => {
      buffer += chunk;
      for (;;) {
        const newline = buffer.indexOf("\n");
        if (newline < 0) break;
        const line = buffer.slice(0, newline);
        buffer = buffer.slice(newline + 1);
        const message = JSON.parse(line) as Record<string, unknown>;
        const record = { connection, message };
        messages.push(record);
        events.emit("message", record);
        if (message.type === "register") {
          socket.write(`${JSON.stringify({
            v: 1,
            type: "registered",
            client_id: message.client_id,
            slot: 2,
          })}\n`);
          onRegistered?.(socket, connection);
        }
      }
    });
  });
  server.listen(endpoint);
  await once(server, "listening");
  return { endpoint, messages, sockets, server, directory, events };
}

async function stopMockDaemon(mock: MockDaemon): Promise<void> {
  for (const socket of mock.sockets) socket.destroy();
  const { promise, resolve, reject } = Promise.withResolvers<void>();
  mock.server.close((error) => error ? reject(error) : resolve());
  await promise;
  await rm(mock.directory, { recursive: true, force: true });
}

function matchingMessages(
  mock: MockDaemon,
  type: string,
  connection?: number,
): ReceivedMessage[] {
  return mock.messages.filter((record) => (
    record.message.type === type && (connection === undefined || record.connection === connection)
  ));
}

test("IPC parsing enforces schema and message direction", () => {
  const device = parseDaemonMessage(JSON.stringify({
    v: 1,
    type: "device_state",
    connected: true,
    transport: "usb",
    battery_percent: 100,
    charging: true,
  }));
  assert.equal(device.type, "device_state");
  assert.throws(() => parseDaemonMessage(JSON.stringify({
    v: 1,
    type: "heartbeat",
    client_id: "omp:test",
  })), /direction/);
  assert.throws(() => parseDaemonMessage(JSON.stringify({
    v: 1,
    type: "selected",
    client_id: "omp:test",
    slot: 2,
    extra: true,
  })), /invalid selected/);
  assert.throws(() => parseDaemonMessage("{not-json"));
  assert.throws(() => parseDaemonMessage(JSON.stringify({
    v: 1,
    type: "control_event",
    control: 14,
    event: "rotate",
    value: 32768,
    selected_client_id: null,
  })), /invalid control_event/);
  assert.throws(() => parseDaemonMessage(JSON.stringify({
    v: 1,
    type: "control_event",
    control: 16,
    event: "press",
    value: 1,
    selected_client_id: null,
  })), /invalid control_event/);

  const encoded = encodeClientMessage({
    v: 1,
    type: "agent_state",
    client_id: "omp:test",
    state: "thinking",
  });
  assert.ok(encoded.endsWith("\n"));
  assert.throws(() => encodeClientMessage({
    v: 1,
    type: "set_led",
    control: 6,
    effect: "solid",
    primary: "blue",
    period_ms: 0,
    brightness: 255,
    ttl_seconds: 15,
  }), /invalid set_led/);
});

test("client registers, refreshes leases, routes selected controls, and cleans up", async () => {
  const mock = await startMockDaemon();
  const controls: ControlInput[] = [];
  const controlRouted = Promise.withResolvers<void>();
  const statuses: OpenMicroStatus[] = [];
  const warnings: string[] = [];
  const client = new OpenMicroClient({
    endpoint: mock.endpoint,
    clientId: "omp:lifecycle",
    label: "Lifecycle test",
    onControl: (input) => {
      controls.push(input);
      controlRouted.resolve();
    },
    onStatus: (status) => statuses.push(status),
    warn: (message) => warnings.push(message),
    refreshMs: 20,
    retryBaseMs: 10,
    retryMaxMs: 20,
    leaseSeconds: 1,
  });
  client.setState("running", "bash");
  client.setLight(6, {
    effect: "solid",
    primary: "#4D8DFF",
    periodMs: 0,
    brightness: 96,
  });
  client.setLight(7);

  try {
    client.start();
    await waitForMessage(mock, (record) => record.message.type === "set_led");
    const firstConnection = mock.messages.filter((record) => record.connection === 1).map((record) => record.message.type);
    assert.equal(firstConnection[0], "register");
    assert.ok(firstConnection.indexOf("subscribe_controls") > firstConnection.indexOf("register"));
    assert.ok(firstConnection.indexOf("agent_state") > firstConnection.indexOf("subscribe_controls"));
    assert.deepEqual(matchingMessages(mock, "agent_state")[0]?.message, {
      v: 1,
      type: "agent_state",
      client_id: "omp:lifecycle",
      state: "running",
      detail: "bash",
    });
    assert.equal(matchingMessages(mock, "set_led")[0]?.message.ttl_seconds, 1);

    const socket = mock.sockets[0];
    assert.ok(socket);
    socket.write(`${JSON.stringify({
      v: 1,
      type: "control_event",
      control: 14,
      event: "rotate",
      value: 1,
      selected_client_id: "omp:someone-else",
    })}\n`);
    socket.write(`${JSON.stringify({
      v: 1,
      type: "control_event",
      control: 14,
      event: "rotate",
      value: 1,
      selected_client_id: "omp:lifecycle",
    })}\n`);
    await controlRouted.promise;
    assert.deepEqual(controls[0], { control: 14, event: "rotate", value: 1 });

    // This integration scenario intentionally observes the client's real refresh interval.
    await waitForMessage(mock, (record) => record.message.type === "heartbeat");
    assert.ok(statuses.some((status) => status.type === "connection" && status.connected));
    assert.ok(statuses.some((status) => status.type === "device" && status.connected && status.transport === "sim"));
    assert.deepEqual(warnings, []);
    assert.equal(matchingMessages(mock, "release_led").length, 0);

    const unregistered = waitForMessage(mock, (record) => record.message.type === "unregister");
    client.stop();
    await unregistered;
    assert.deepEqual(matchingMessages(mock, "release_led")[0]?.message, {
      v: 1,
      type: "release_led",
      control: 6,
    });
    assert.ok(matchingMessages(mock, "subscribe_controls").some((record) => record.message.enabled === false));
  } finally {
    client.stop();
    await stopMockDaemon(mock);
  }
});

test("invalid daemon traffic reconnects and restores state and owned lights", async () => {
  // This integration scenario intentionally observes the client's real retry timer.
  const mock = await startMockDaemon((socket, connection) => {
    if (connection === 1) {
      socket.write(`${JSON.stringify({ v: 1, type: "heartbeat", client_id: "omp:retry" })}\n`);
    }
  });
  const warnings: string[] = [];
  const statuses: OpenMicroStatus[] = [];
  const client = new OpenMicroClient({
    endpoint: mock.endpoint,
    clientId: "omp:retry",
    label: "Retry test",
    onControl: () => undefined,
    onStatus: (status) => statuses.push(status),
    warn: (message) => warnings.push(message),
    refreshMs: 30,
    retryBaseMs: 10,
    retryMaxMs: 20,
    leaseSeconds: 1,
  });
  client.setState("waiting", "approval");
  client.setLight(11, {
    effect: "blink",
    primary: "#FF9F0A",
    periodMs: 900,
    brightness: 255,
  });

  try {
    client.start();
    await waitForConnection(mock, 2);
    await waitForMessage(
      mock,
      (record) => record.connection === 2 && record.message.type === "set_led",
    );
    assert.equal(matchingMessages(mock, "agent_state", 2)[0]?.message.state, "waiting");
    assert.equal(matchingMessages(mock, "set_led", 2)[0]?.message.control, 11);
    assert.equal(warnings.filter((message) => message.includes("invalid IPC")).length, 1);
    assert.ok(statuses.some((status) => status.type === "connection" && !status.connected));
    assert.ok(statuses.filter((status) => status.type === "connection" && status.connected).length >= 2);
  } finally {
    client.stop();
    await stopMockDaemon(mock);
  }
});
