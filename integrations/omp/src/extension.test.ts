// SPDX-FileCopyrightText: 2026 Open Micro Contributors
// SPDX-License-Identifier: Apache-2.0

import type { ExtensionAPI, ExtensionContext } from "@oh-my-pi/pi-coding-agent";
import { AgentRegistry } from "@oh-my-pi/pi-coding-agent/registry/agent-registry";
import type { AgentSession } from "@oh-my-pi/pi-coding-agent/session/agent-session";
import assert from "node:assert/strict";
import { EventEmitter, once } from "node:events";
import { mkdtemp, rm, writeFile } from "node:fs/promises";
import { createServer, type Server, type Socket } from "node:net";
import { tmpdir } from "node:os";
import { join } from "node:path";
import test from "node:test";
import openMicroExtension, { clientIdForSession } from "./index.js";

interface WireRecord {
  socket: Socket;
  message: Record<string, unknown>;
}

interface ExtensionDaemon {
  endpoint: string;
  directory: string;
  events: EventEmitter;
  messages: WireRecord[];
  server: Server;
  sockets: Socket[];
}

async function startExtensionDaemon(): Promise<ExtensionDaemon> {
  const directory = await mkdtemp(join(tmpdir(), "open-micro-extension-test-"));
  const endpoint = join(directory, "daemon.sock");
  const events = new EventEmitter();
  const messages: WireRecord[] = [];
  const sockets: Socket[] = [];
  const server = createServer((socket) => {
    sockets.push(socket);
    socket.setEncoding("utf8");
    let buffer = "";
    socket.on("data", (chunk: string) => {
      buffer += chunk;
      for (;;) {
        const newline = buffer.indexOf("\n");
        if (newline < 0) break;
        const line = buffer.slice(0, newline);
        buffer = buffer.slice(newline + 1);
        const message = JSON.parse(line) as Record<string, unknown>;
        const record = { socket, message };
        messages.push(record);
        events.emit("message", record);
        if (message.type === "register") {
          socket.write(`${JSON.stringify({
            v: 1,
            type: "registered",
            client_id: message.client_id,
            slot: message.client_id === clientIdForSession("main-session") ? 0 : 1,
          })}\n`);
        }
      }
    });
  });
  server.listen(endpoint);
  await once(server, "listening");
  return { endpoint, directory, events, messages, server, sockets };
}

function waitForWire(
  daemon: ExtensionDaemon,
  predicate: (record: WireRecord) => boolean,
  after = 0,
): Promise<WireRecord> {
  const existing = daemon.messages.slice(after).find(predicate);
  if (existing) return Promise.resolve(existing);
  const { promise, resolve } = Promise.withResolvers<WireRecord>();
  const listener = (record: WireRecord): void => {
    if (daemon.messages.indexOf(record) < after || !predicate(record)) return;
    daemon.events.off("message", listener);
    resolve(record);
  };
  daemon.events.on("message", listener);
  return promise;
}

async function stopExtensionDaemon(daemon: ExtensionDaemon): Promise<void> {
  for (const socket of daemon.sockets) socket.destroy();
  const { promise, resolve, reject } = Promise.withResolvers<void>();
  daemon.server.close((error) => error ? reject(error) : resolve());
  await promise;
  await rm(daemon.directory, { recursive: true, force: true });
}

test("extension restores agents, maps lifecycle states, routes controls, and unregisters", async () => {
  const daemon = await startExtensionDaemon();
  const previousEndpoint = process.env.OPEN_MICRO_SOCKET;
  const previousConfig = process.env.OPEN_MICRO_OMP_CONFIG;
  const configPath = join(daemon.directory, "omp.json");
  await writeFile(configPath, JSON.stringify({ joystick: {}, command_lights: { "command-1": "blue" } }));
  process.env.OPEN_MICRO_OMP_CONFIG = configPath;
  process.env.OPEN_MICRO_SOCKET = daemon.endpoint;
  AgentRegistry.resetGlobalForTests();
  const registry = AgentRegistry.global();
  const subThinking: string[] = [];
  const subPrompts: string[] = [];
  const subSession = {
    sessionManager: { getSessionId: () => "sub-session" },
    thinkingLevel: "low",
    setThinkingLevel: (level: string) => subThinking.push(level),
    sendUserMessage: async (prompt: string) => { subPrompts.push(prompt); },
  } as unknown as AgentSession;
  registry.register({
    id: "Worker",
    displayName: "Worker",
    kind: "sub",
    session: subSession,
    status: "idle",
  });

  const handlers = new Map<string, (...args: never[]) => unknown>();
  const thinking: string[] = [];
  const prompts: string[] = [];
  const thinkingChanged = Promise.withResolvers<void>();
  const promptSent = Promise.withResolvers<void>();
  const notifications: string[] = [];
  const statuses: Array<string | undefined> = [];
  const warnings: string[] = [];
  let currentThinking: string | undefined;
  const pi = {
    on: (event: string, handler: (...args: never[]) => unknown) => { handlers.set(event, handler); },
    logger: { warn: (message: string) => { warnings.push(message); } },
    getThinkingLevel: () => currentThinking,
    setThinkingLevel: (level: string) => {
      currentThinking = level;
      thinking.push(level);
      thinkingChanged.resolve();
    },
    getSessionName: () => "Primary",
    sendUserMessage: (prompt: string) => {
      prompts.push(prompt);
      promptSent.resolve();
    },
  } as unknown as ExtensionAPI;
  const context = {
    sessionManager: { getSessionId: () => "main-session" },
    ui: {
      notify: (message: string) => { notifications.push(message); },
      setStatus: (_key: string, text: string | undefined) => { statuses.push(text); },
    },
  } as unknown as ExtensionContext;
  const mainClientId = clientIdForSession("main-session");
  const subClientId = clientIdForSession("sub-session");
  const commandLightClientId = clientIdForSession("main-session:command-lights");

  const emit = (event: string, payload: object = {}): unknown => {
    const handler = handlers.get(event);
    assert.ok(handler, `missing ${event} handler`);
    return handler(payload as never);
  };
  const expectMainState = async (event: string, payload: object, state: string): Promise<WireRecord> => {
    const after = daemon.messages.length;
    const pending = waitForWire(
      daemon,
      (record) => record.message.type === "agent_state"
        && record.message.client_id === mainClientId
        && record.message.state === state,
      after,
    );
    emit(event, payload);
    return pending;
  };

  openMicroExtension(pi);
  try {
    const mainRegistered = waitForWire(
      daemon,
      (record) => record.message.type === "register" && record.message.client_id === mainClientId,
    );
    const subRegistered = waitForWire(
      daemon,
      (record) => record.message.type === "register" && record.message.client_id === subClientId,
    );
    const commandClientRegistered = waitForWire(
      daemon,
      (record) => record.message.type === "register"
        && record.message.client_id === commandLightClientId
        && record.message.kind === "producer",
    );
    const sessionStart = handlers.get("session_start");
    assert.ok(sessionStart);
    sessionStart({} as never, context as never);
    const [, , commandRegistration] = await Promise.all([mainRegistered, subRegistered, commandClientRegistered]);
    const commandLight = await waitForWire(
      daemon,
      (record) => record.socket === commandRegistration.socket && record.message.type === "set_led",
    );
    assert.equal(commandLight.message.control, 6);
    assert.equal(
      daemon.messages.some(
        (record) => record.socket === commandRegistration.socket && record.message.type === "agent_state",
      ),
      false,
    );
    await waitForWire(
      daemon,
      (record) => record.message.type === "agent_state"
        && record.message.client_id === subClientId
        && record.message.state === "idle",
    );

    let after = daemon.messages.length;
    const subThinkingState = waitForWire(
      daemon,
      (record) => record.message.type === "agent_state"
        && record.message.client_id === subClientId
        && record.message.state === "thinking",
      after,
    );
    registry.setStatus("Worker", "running");
    await subThinkingState;

    after = daemon.messages.length;
    const subDoneState = waitForWire(
      daemon,
      (record) => record.message.type === "agent_state"
        && record.message.client_id === subClientId
        && record.message.state === "done",
      after,
    );
    registry.setStatus("Worker", "idle");
    await subDoneState;

    await expectMainState("agent_start", {}, "thinking");
    await expectMainState("tool_execution_start", { toolName: "bash" }, "running");
    await expectMainState("tool_approval_requested", { toolName: "bash" }, "waiting");
    await expectMainState("tool_approval_resolved", { toolName: "bash" }, "running");
    await expectMainState("tool_execution_end", { toolName: "bash", isError: false }, "thinking");
    await expectMainState("tool_execution_end", { toolName: "edit", isError: true }, "error");
    await expectMainState("auto_retry_start", {}, "waiting");
    await expectMainState("auto_retry_end", {}, "error");
    await expectMainState("agent_end", {}, "error");
    await expectMainState("agent_start", {}, "thinking");
    await expectMainState("agent_end", {}, "done");

    const mainSocket = (await mainRegistered).socket;
    mainSocket.write(`${JSON.stringify({
      v: 1,
      type: "control_event",
      control: 14,
      event: "rotate",
      value: 1,
      selected_client_id: mainClientId,
    })}\n`);
    await thinkingChanged.promise;
    assert.equal(thinking.at(-1), "high");
    assert.equal(notifications.at(-1), "Thinking level: high");

    mainSocket.write(`${JSON.stringify({
      v: 1,
      type: "control_event",
      control: 16,
      event: "press",
      value: 1,
      selected_client_id: mainClientId,
    })}\n`);
    await promptSent.promise;
    assert.match(prompts[0] ?? "", /Review the current changes/);

    const subUnregistered = waitForWire(
      daemon,
      (record) => record.message.type === "unregister" && record.message.client_id === subClientId,
      daemon.messages.length,
    );
    registry.detachSession("Worker");
    registry.setStatus("Worker", "parked");
    await subUnregistered;

    const mainUnregistered = waitForWire(
      daemon,
      (record) => record.message.type === "unregister" && record.message.client_id === mainClientId,
      daemon.messages.length,
    );
    emit("session_shutdown");
    await mainUnregistered;
    assert.equal(statuses.at(-1), undefined);
    assert.deepEqual(subThinking, []);
    assert.deepEqual(subPrompts, []);
    assert.deepEqual(warnings, []);
  } finally {
    emit("session_shutdown");
    AgentRegistry.resetGlobalForTests();
    if (previousConfig === undefined) delete process.env.OPEN_MICRO_OMP_CONFIG;
    else process.env.OPEN_MICRO_OMP_CONFIG = previousConfig;
    if (previousEndpoint === undefined) delete process.env.OPEN_MICRO_SOCKET;
    else process.env.OPEN_MICRO_SOCKET = previousEndpoint;
    await stopExtensionDaemon(daemon);
  }
});
