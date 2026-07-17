// SPDX-FileCopyrightText: 2026 Open Micro Contributors
// SPDX-License-Identifier: Apache-2.0

import type { ExtensionAPI, ExtensionContext } from "@oh-my-pi/pi-coding-agent";
import {
  AgentRegistry,
  type AgentRef,
  type RegistryEvent,
} from "@oh-my-pi/pi-coding-agent/registry/agent-registry";
import {
  OpenMicroClient,
  type ControlInput,
  type OpenMicroStatus,
} from "./client.js";
import {
  COMMAND_LIGHTS,
  loadOpenMicroConfig,
  type Direction,
  type OpenMicroConfig,
} from "./config.js";
import type { HostState } from "./generated/ipc.js";

export const THINKING_LEVELS = ["off", "minimal", "low", "medium", "high", "xhigh", "max"] as const;
type ConcreteThinkingLevel = (typeof THINKING_LEVELS)[number];

const STATUS_KEY = "open-micro";

export function stepThinkingLevel(current: string | undefined, delta: -1 | 1): ConcreteThinkingLevel {
  const normalized = current === undefined || current === "inherit" ? "medium" : current;
  const index = THINKING_LEVELS.indexOf(normalized as ConcreteThinkingLevel);
  const base = index < 0 ? THINKING_LEVELS.indexOf("medium") : index;
  const next = Math.max(0, Math.min(THINKING_LEVELS.length - 1, base + delta));
  return THINKING_LEVELS[next] ?? "medium";
}

export function clientIdForSession(sessionId: string): string {
  const normalized = sessionId.replace(/[^A-Za-z0-9._:-]/g, "-").slice(0, 120);
  return `omp:${normalized || "session"}`;
}

export default function openMicroExtension(pi: ExtensionAPI): void {
  const loaded = loadOpenMicroConfig(process.env.OPEN_MICRO_OMP_CONFIG);
  if (loaded.error) pi.logger.warn("Invalid Open Micro OMP config; using defaults", { error: loaded.error.message });
  const config = loaded.config;
  const clients = new Map<string, OpenMicroClient>();
  const agentClientIds = new Map<string, string>();
  const loggedWarnings = new Set<string>();
  let context: ExtensionContext | undefined;
  let primaryClientId: string | undefined;
  let turnError = false;
  let unsubscribeRegistry: (() => void) | undefined;

  const warn = (message: string): void => {
    if (loggedWarnings.has(message)) return;
    loggedWarnings.add(message);
    pi.logger.warn(message);
  };

  const setPrimaryState = (state: HostState, detail?: string): void => {
    if (primaryClientId) clients.get(primaryClientId)?.setState(state, detail);
  };

  const notifyThinkingLevel = (level: ConcreteThinkingLevel): void => {
    context?.ui.notify(`Thinking level: ${level}`, "info");
  };

  const handlePrimaryControl = (input: ControlInput): void => {
    if ((input.control === 13 || input.control === 14) && input.event === "rotate") {
      const level = stepThinkingLevel(pi.getThinkingLevel(), input.control === 14 ? 1 : -1);
      pi.setThinkingLevel(level as Parameters<ExtensionAPI["setThinkingLevel"]>[0]);
      notifyThinkingLevel(level);
      return;
    }
    const prompt = promptForControl(input, config);
    if (prompt !== undefined) pi.sendUserMessage(prompt);
  };

  const handleAgentControl = (ref: AgentRef, input: ControlInput): void => {
    const session = ref.session;
    if (!session) return;
    if ((input.control === 13 || input.control === 14) && input.event === "rotate") {
      const level = stepThinkingLevel(session.thinkingLevel, input.control === 14 ? 1 : -1);
      session.setThinkingLevel(level as Parameters<typeof session.setThinkingLevel>[0]);
      notifyThinkingLevel(level);
      return;
    }
    const prompt = promptForControl(input, config);
    if (prompt !== undefined) {
      void session.sendUserMessage(prompt).catch((error: unknown) => {
        warn(`Open Micro could not deliver a joystick prompt to ${ref.displayName}: ${String(error)}`);
      });
    }
  };

  const handleStatus = (status: OpenMicroStatus): void => {
    const ui = context?.ui;
    if (!ui) return;
    switch (status.type) {
      case "connection":
        ui.setStatus(STATUS_KEY, status.connected ? "Open Micro: daemon connected" : "Open Micro: reconnecting");
        break;
      case "registration":
        if (status.slot === null) ui.setStatus(STATUS_KEY, "Open Micro: all agent lights are occupied");
        break;
      case "device": {
        if (!status.connected) {
          ui.setStatus(STATUS_KEY, "Open Micro: device disconnected");
          break;
        }
        const battery = status.batteryPercent === null ? "" : ` · ${status.batteryPercent}%`;
        const charging = status.charging ? " · charging" : "";
        ui.setStatus(STATUS_KEY, `Open Micro: ${status.transport ?? "connected"}${battery}${charging}`);
        break;
      }
      case "selection":
        if (status.selected) ui.notify("Open Micro selected this agent", "info");
        break;
    }
  };

  const createClient = (
    sessionId: string,
    label: string,
    onControl: (input: ControlInput) => void,
    primary: boolean,
    kind: "agent" | "producer" = "agent",
  ): OpenMicroClient => {
    const clientId = clientIdForSession(sessionId);
    const existing = clients.get(clientId);
    if (existing) return existing;
    const client = new OpenMicroClient({
      ...(process.env.OPEN_MICRO_SOCKET ? { endpoint: process.env.OPEN_MICRO_SOCKET } : {}),
      clientId,
      label: label.slice(0, 128) || "OMP agent",
      onControl,
      kind,
      ...(primary ? { onStatus: handleStatus } : {}),
      warn,
    });
    clients.set(clientId, client);
    client.start();
    return client;
  };

  const restoreAgent = (ref: AgentRef, fromStatusChange = false): void => {
    if (ref.kind === "advisor") return;
    const previousClientId = agentClientIds.get(ref.id);
    if (ref.status === "parked" || ref.status === "aborted") {
      if (previousClientId) {
        clients.get(previousClientId)?.stop();
        clients.delete(previousClientId);
        agentClientIds.delete(ref.id);
      }
      return;
    }
    const session = ref.session;
    if (!session) return;
    const clientId = clientIdForSession(session.sessionManager.getSessionId());
    if (clientId === primaryClientId) return;
    if (previousClientId && previousClientId !== clientId) {
      clients.get(previousClientId)?.stop();
      clients.delete(previousClientId);
    }
    agentClientIds.set(ref.id, clientId);
    const client = createClient(
      session.sessionManager.getSessionId(),
      ref.displayName || ref.id,
      (input) => handleAgentControl(ref, input),
      false,
    );
    if (ref.status === "running") {
      client.setState("thinking", ref.activity);
    } else {
      client.setState(fromStatusChange ? "done" : "idle");
    }
  };

  const handleRegistryEvent = (event: RegistryEvent): void => {
    if (event.type === "removed") {
      const clientId = agentClientIds.get(event.ref.id);
      if (clientId) {
        clients.get(clientId)?.stop();
        clients.delete(clientId);
        agentClientIds.delete(event.ref.id);
      }
      return;
    }
    restoreAgent(event.ref, event.type === "status_changed");
  };

  const shutdown = (): void => {
    unsubscribeRegistry?.();
    unsubscribeRegistry = undefined;
    for (const client of clients.values()) client.stop();
    clients.clear();
    agentClientIds.clear();
    primaryClientId = undefined;
    context?.ui.setStatus(STATUS_KEY, undefined);
    context = undefined;
  };

  pi.on("session_start", (_event, ctx) => {
    shutdown();
    context = ctx;
    turnError = false;
    loggedWarnings.clear();
    const sessionId = ctx.sessionManager.getSessionId();
    const label = pi.getSessionName() ?? `OMP ${sessionId.slice(0, 8)}`;
    primaryClientId = clientIdForSession(sessionId);
    const client = createClient(sessionId, label, handlePrimaryControl, true);
    client.setState("idle");
    const commandLights = [...COMMAND_LIGHTS].filter(([name]) => config.commandLights[name] !== false);
    if (commandLights.length > 0) {
      const lightClient = createClient(
        `${sessionId}:command-lights`,
        `${label} command lights`,
        () => undefined,
        false,
        "producer",
      );
      for (const [name, control] of commandLights) {
        const color = config.commandLights[name];
        if (color === false) continue;
        lightClient.setLight(control, {
          effect: "solid",
          primary: color,
          periodMs: 0,
          brightness: 96,
        });
      }
    }
    const registry = AgentRegistry.global();
    unsubscribeRegistry = registry.onChange(handleRegistryEvent);
    for (const ref of registry.list()) restoreAgent(ref);
  });

  pi.on("agent_start", () => {
    turnError = false;
    setPrimaryState("thinking");
  });
  pi.on("tool_execution_start", (event) => setPrimaryState("running", event.toolName));
  pi.on("tool_approval_requested", (event) => setPrimaryState("waiting", event.toolName));
  pi.on("tool_approval_resolved", (event) => setPrimaryState("running", event.toolName));
  pi.on("tool_execution_end", (event) => {
    if (event.isError) {
      turnError = true;
      setPrimaryState("error", event.toolName);
    } else {
      setPrimaryState("thinking", event.toolName);
    }
  });
  pi.on("auto_retry_start", () => setPrimaryState("waiting", "automatic retry"));
  pi.on("auto_retry_end", () => setPrimaryState(turnError ? "error" : "thinking"));
  pi.on("agent_end", () => setPrimaryState(turnError ? "error" : "done"));
  pi.on("session_shutdown", shutdown);
}

function promptForControl(input: ControlInput, config: OpenMicroConfig): string | undefined {
  if (input.event !== "press") return undefined;
  const directions: Partial<Record<number, Direction>> = {
    16: "up",
    17: "right",
    18: "down",
    19: "left",
    20: "center",
  };
  const direction = directions[input.control];
  if (!direction) return undefined;
  const prompt = config.prompts[direction];
  return prompt === false ? undefined : prompt;
}
