// SPDX-FileCopyrightText: 2026 Open Micro Contributors
// SPDX-License-Identifier: Apache-2.0

import { createConnection, type Socket } from "node:net";
import { tmpdir } from "node:os";
import { join } from "node:path";
import type {
  ClientMessage,
  ControlEventName,
  DaemonMessage,
  HostState,
  IpcMessage,
} from "./generated/ipc.js";
import { parseIpcMessage } from "./generated/ipc.js";

const CLIENT_MESSAGE_TYPES: Readonly<Record<ClientMessage["type"], true>> = Object.freeze({
  register: true,
  unregister: true,
  agent_state: true,
  set_led: true,
  release_led: true,
  subscribe_controls: true,
  heartbeat: true,
  bootloader: true,
});
const DAEMON_MESSAGE_TYPES: Readonly<Record<DaemonMessage["type"], true>> = Object.freeze({
  registered: true,
  device_state: true,
  control_event: true,
  selected: true,
  error: true,
});

export interface ControlInput {
  control: number;
  event: ControlEventName;
  value: number;
}

export interface LedUpdate {
  effect: "off" | "solid" | "breathe" | "blink" | "pulse" | "rainbow";
  primary: string;
  secondary?: string;
  periodMs: number;
  brightness: number;
}

export type OpenMicroStatus =
  | { type: "connection"; connected: boolean }
  | { type: "registration"; slot: number | null }
  | {
    type: "device";
    connected: boolean;
    transport: "usb" | "ble" | "sim" | null;
    batteryPercent: number | null;
    charging: boolean;
  }
  | { type: "selection"; selected: boolean; slot: number | null };

export interface ClientOptions {
  endpoint?: string;
  clientId: string;
  label: string;
  kind?: "agent" | "producer";
  onControl: (input: ControlInput) => void;
  onStatus?: (status: OpenMicroStatus) => void;
  warn: (message: string) => void;
  refreshMs?: number;
  retryBaseMs?: number;
  retryMaxMs?: number;
  leaseSeconds?: number;
}

interface ResolvedClientOptions {
  endpoint: string;
  clientId: string;
  label: string;
  kind: "agent" | "producer";
  onControl: (input: ControlInput) => void;
  onStatus?: (status: OpenMicroStatus) => void;
  warn: (message: string) => void;
  refreshMs: number;
  retryBaseMs: number;
  retryMaxMs: number;
  leaseSeconds: number;
}

export function parseDaemonMessage(line: string): DaemonMessage {
  const message: IpcMessage = parseIpcMessage(line);
  if (!Object.hasOwn(DAEMON_MESSAGE_TYPES, message.type)) {
    throw new Error(`invalid daemon message direction: ${message.type}`);
  }
  return message as DaemonMessage;
}

export function encodeClientMessage(message: ClientMessage): string {
  const encoded = JSON.stringify(message);
  const parsed = parseIpcMessage(encoded);
  if (!Object.hasOwn(CLIENT_MESSAGE_TYPES, parsed.type)) {
    throw new Error(`invalid client message direction: ${parsed.type}`);
  }
  return `${encoded}\n`;
}

export function defaultEndpoint(): string {
  if (process.platform === "win32") return String.raw`\\.\pipe\open-micro`;
  if (process.platform === "linux" && process.env.XDG_RUNTIME_DIR) {
    return join(process.env.XDG_RUNTIME_DIR, "open-micro.sock");
  }
  return join(tmpdir(), `open-micro-${process.getuid?.() ?? 0}.sock`);
}

export class OpenMicroClient {
  readonly #options: ResolvedClientOptions;
  readonly #desiredLights = new Map<number, Readonly<LedUpdate>>();
  readonly #ownedLights = new Set<number>();
  readonly #pendingReleases = new Set<number>();
  #socket: Socket | undefined;
  #buffer = "";
  #retryTimer: NodeJS.Timeout | undefined;
  #refreshTimer: NodeJS.Timeout | undefined;
  #retryMs: number;
  #stopped = true;
  #registered = false;
  #connected = false;
  #failureReported = false;
  #deviceFailureReported = false;
  #state: HostState = "idle";
  #detail: string | undefined;

  constructor(options: ClientOptions) {
    const refreshMs = options.refreshMs ?? 5_000;
    const retryBaseMs = options.retryBaseMs ?? 250;
    const retryMaxMs = options.retryMaxMs ?? 30_000;
    const leaseSeconds = options.leaseSeconds ?? 15;
    if (!Number.isInteger(refreshMs) || refreshMs < 1) throw new Error("refreshMs must be a positive integer");
    if (!Number.isInteger(retryBaseMs) || retryBaseMs < 1) throw new Error("retryBaseMs must be a positive integer");
    if (!Number.isInteger(retryMaxMs) || retryMaxMs < retryBaseMs) {
      throw new Error("retryMaxMs must be an integer greater than or equal to retryBaseMs");
    }
    if (!Number.isInteger(leaseSeconds) || leaseSeconds < 1 || leaseSeconds > 255) {
      throw new Error("leaseSeconds must be an integer from 1 to 255");
    }
    this.#options = {
      endpoint: options.endpoint ?? defaultEndpoint(),
      clientId: options.clientId,
      label: options.label,
      kind: options.kind ?? "agent",
      onControl: options.onControl,
      ...(options.onStatus ? { onStatus: options.onStatus } : {}),
      warn: options.warn,
      refreshMs,
      retryBaseMs,
      retryMaxMs,
      leaseSeconds,
    };
    this.#retryMs = retryBaseMs;
    encodeClientMessage({
      v: 1,
      type: "register",
      client_id: this.#options.clientId,
      label: this.#options.label,
      kind: this.#options.kind,
    });
  }

  start(): void {
    if (!this.#stopped) return;
    this.#stopped = false;
    this.#connect();
  }

  setState(state: HostState, detail?: string): void {
    this.#state = state;
    this.#detail = detail?.slice(0, 512);
    if (this.#registered) this.#sendState();
  }

  setLight(control: number, update?: LedUpdate): void {
    if (update === undefined) {
      this.#desiredLights.delete(control);
      if (!this.#ownedLights.has(control)) return;
      this.#pendingReleases.add(control);
      if (this.#registered && this.#send({ v: 1, type: "release_led", control })) {
        this.#ownedLights.delete(control);
        this.#pendingReleases.delete(control);
      }
      return;
    }
    const message = this.#lightMessage(control, update);
    encodeClientMessage(message);
    this.#desiredLights.set(control, Object.freeze({ ...update }));
    this.#pendingReleases.delete(control);
    if (this.#registered && this.#send(message)) this.#ownedLights.add(control);
  }

  stop(): void {
    if (this.#stopped) return;
    this.#stopped = true;
    clearTimeout(this.#retryTimer);
    clearInterval(this.#refreshTimer);
    this.#retryTimer = undefined;
    this.#refreshTimer = undefined;
    if (this.#registered) {
      for (const control of [...this.#ownedLights].sort((left, right) => left - right)) {
        this.#send({ v: 1, type: "release_led", control });
      }
      if (this.#options.kind === "agent") {
        this.#send({
          v: 1,
          type: "subscribe_controls",
          client_id: this.#options.clientId,
          enabled: false,
        });
      }
      this.#send({ v: 1, type: "unregister", client_id: this.#options.clientId });
    }
    this.#registered = false;
    this.#ownedLights.clear();
    this.#pendingReleases.clear();
    this.#socket?.end();
  }

  #connect(): void {
    if (this.#stopped || this.#socket) return;
    const socket = createConnection(this.#options.endpoint);
    this.#socket = socket;
    socket.setNoDelay(true);
    socket.setEncoding("utf8");
    socket.on("connect", () => {
      this.#connected = true;
      this.#options.onStatus?.({ type: "connection", connected: true });
      this.#send({
        v: 1,
        type: "register",
        client_id: this.#options.clientId,
        label: this.#options.label,
        kind: this.#options.kind,
      });
    });
    socket.on("data", (chunk: string) => this.#receive(chunk));
    socket.on("error", (error) => this.#reportFailure(`Open Micro daemon unavailable: ${error.message}`));
    socket.on("close", () => {
      if (this.#socket === socket) this.#socket = undefined;
      const wasConnected = this.#connected;
      this.#connected = false;
      this.#registered = false;
      this.#buffer = "";
      clearInterval(this.#refreshTimer);
      this.#refreshTimer = undefined;
      if (wasConnected || !this.#stopped) {
        this.#options.onStatus?.({ type: "connection", connected: false });
      }
      if (!this.#stopped) {
        if (wasConnected) this.#reportFailure("Open Micro daemon connection closed; reconnecting");
        this.#scheduleReconnect();
      }
    });
  }

  #receive(chunk: string): void {
    this.#buffer += chunk;
    for (;;) {
      const newline = this.#buffer.indexOf("\n");
      if (newline < 0) {
        if (this.#buffer.length > 65_536) {
          this.#reportFailure("Open Micro daemon sent an oversized IPC frame");
          this.#socket?.destroy();
        }
        return;
      }
      const line = this.#buffer.slice(0, newline);
      this.#buffer = this.#buffer.slice(newline + 1);
      try {
        this.#handleMessage(parseDaemonMessage(line));
      } catch (error) {
        this.#reportFailure(`Open Micro daemon sent invalid IPC: ${error instanceof Error ? error.message : String(error)}`);
        this.#socket?.destroy();
        return;
      }
    }
  }

  #handleMessage(message: DaemonMessage): void {
    switch (message.type) {
      case "registered": {
        if (message.client_id !== this.#options.clientId) throw new Error("registration client_id does not match");
        const firstRegistration = !this.#registered;
        this.#registered = true;
        this.#failureReported = false;
        this.#retryMs = this.#options.retryBaseMs;
        if (firstRegistration) {
          if (this.#options.kind === "agent") {
            this.#send({
              v: 1,
              type: "subscribe_controls",
              client_id: this.#options.clientId,
              enabled: true,
            });
            this.#sendState();
          }
          this.#restoreLights();
          this.#refreshTimer ??= setInterval(() => this.#refresh(), this.#options.refreshMs);
        }
        this.#options.onStatus?.({ type: "registration", slot: message.slot });
        break;
      }
      case "control_event":
        if (message.selected_client_id === this.#options.clientId) {
          this.#options.onControl({ control: message.control, event: message.event, value: message.value });
        }
        break;
      case "device_state":
        this.#options.onStatus?.({
          type: "device",
          connected: message.connected,
          transport: message.transport,
          batteryPercent: message.battery_percent,
          charging: message.charging,
        });
        if (message.connected) {
          this.#deviceFailureReported = false;
        } else if (!this.#deviceFailureReported) {
          this.#deviceFailureReported = true;
          this.#options.warn("Open Micro device is disconnected; waiting for the daemon to reconnect it");
        }
        break;
      case "selected":
        this.#options.onStatus?.({
          type: "selection",
          selected: message.client_id === this.#options.clientId,
          slot: message.slot,
        });
        break;
      case "error":
        this.#reportFailure(`Open Micro daemon rejected a message (${message.code}): ${message.message}`);
        break;
    }
  }

  #sendState(): void {
    const message: ClientMessage = this.#detail === undefined
      ? { v: 1, type: "agent_state", client_id: this.#options.clientId, state: this.#state }
      : {
        v: 1,
        type: "agent_state",
        client_id: this.#options.clientId,
        state: this.#state,
        detail: this.#detail,
      };
    this.#send(message);
  }

  #lightMessage(control: number, update: LedUpdate): Extract<ClientMessage, { type: "set_led" }> {
    return {
      v: 1,
      type: "set_led",
      control,
      effect: update.effect,
      primary: update.primary,
      ...(update.secondary === undefined ? {} : { secondary: update.secondary }),
      period_ms: update.periodMs,
      brightness: update.brightness,
      ttl_seconds: this.#options.leaseSeconds,
    };
  }

  #restoreLights(): void {
    for (const control of [...this.#pendingReleases].sort((left, right) => left - right)) {
      if (this.#send({ v: 1, type: "release_led", control })) {
        this.#ownedLights.delete(control);
        this.#pendingReleases.delete(control);
      }
    }
    for (const [control, update] of [...this.#desiredLights].sort(([left], [right]) => left - right)) {
      if (this.#send(this.#lightMessage(control, update))) this.#ownedLights.add(control);
    }
  }

  #refresh(): void {
    if (!this.#registered) return;
    this.#send({ v: 1, type: "heartbeat", client_id: this.#options.clientId });
    for (const [control, update] of this.#desiredLights) {
      if (this.#send(this.#lightMessage(control, update))) this.#ownedLights.add(control);
    }
  }

  #send(message: ClientMessage): boolean {
    const socket = this.#socket;
    if (!socket || socket.destroyed || !socket.writable) return false;
    try {
      socket.write(encodeClientMessage(message));
      return true;
    } catch (error) {
      this.#reportFailure(`Open Micro IPC send failed: ${error instanceof Error ? error.message : String(error)}`);
      socket.destroy();
      return false;
    }
  }

  #scheduleReconnect(): void {
    if (this.#retryTimer || this.#stopped) return;
    const delay = this.#retryMs;
    this.#retryMs = Math.min(this.#retryMs * 2, this.#options.retryMaxMs);
    this.#retryTimer = setTimeout(() => {
      this.#retryTimer = undefined;
      this.#connect();
    }, delay);
  }

  #reportFailure(message: string): void {
    if (this.#failureReported) return;
    this.#failureReported = true;
    this.#options.warn(message);
  }
}
