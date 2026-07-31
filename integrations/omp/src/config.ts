// SPDX-FileCopyrightText: 2026 Open Micro Contributors
// SPDX-License-Identifier: Apache-2.0

import { readFileSync } from "node:fs";
import { homedir } from "node:os";
import { join } from "node:path";

export const COMMAND_LIGHTS = [
  ["command-1", 6],
  ["command-2", 7],
  ["command-3", 8],
  ["command-4", 9],
  ["microphone", 10],
  ["command-6", 11],
] as const;
export type CommandLightName = (typeof COMMAND_LIGHTS)[number][0];
export type CommandLightMap = Readonly<Record<CommandLightName, string | false>>;

export const NAMED_COLORS = Object.freeze({
  black: "#000000",
  white: "#FFFFFF",
  gray: "#202020",
  blue: "#4D8DFF",
  cyan: "#31C7D9",
  amber: "#FF9F0A",
  green: "#30D158",
  red: "#FF453A",
  purple: "#BF5AF2",
});
export type NamedColor = keyof typeof NAMED_COLORS;

export const DEFAULT_COMMAND_LIGHTS: CommandLightMap = Object.freeze({
  "command-1": false,
  "command-2": false,
  "command-3": false,
  "command-4": false,
  microphone: false,
  "command-6": false,
});

export interface OpenMicroConfig {
  commandLights: CommandLightMap;
}

export const DEFAULT_CONFIG: OpenMicroConfig = Object.freeze({
  commandLights: DEFAULT_COMMAND_LIGHTS,
});

export const DEFAULT_CONFIG_PATH = join(homedir(), ".config", "open-micro", "omp.json");

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

export function parseNamedColor(value: unknown): string {
  if (typeof value !== "string" || !Object.hasOwn(NAMED_COLORS, value)) {
    throw new Error(`color must be one of: ${Object.keys(NAMED_COLORS).join(", ")}`);
  }
  return NAMED_COLORS[value as NamedColor];
}

function parseCommandLights(value: unknown): CommandLightMap {
  if (!isRecord(value)) throw new Error("command_lights must be an object");
  if (Object.keys(value).some((key) => !COMMAND_LIGHTS.some(([name]) => name === key))) {
    throw new Error("configuration contains an unknown command light");
  }
  const lights: Record<CommandLightName, string | false> = { ...DEFAULT_COMMAND_LIGHTS };
  for (const [name] of COMMAND_LIGHTS) {
    const configured = value[name];
    if (configured === undefined || configured === false) {
      if (configured === false) lights[name] = false;
      continue;
    }
    lights[name] = parseNamedColor(configured);
  }
  return Object.freeze(lights);
}

export function parseOpenMicroConfig(value: unknown): OpenMicroConfig {
  if (!isRecord(value)) throw new Error("configuration must be an object");
  if (Object.keys(value).some((key) => key !== "command_lights")) {
    throw new Error("configuration contains an unknown field");
  }
  return Object.freeze({
    commandLights: value.command_lights === undefined
      ? DEFAULT_COMMAND_LIGHTS
      : parseCommandLights(value.command_lights),
  });
}

export function loadOpenMicroConfig(path = DEFAULT_CONFIG_PATH): { config: OpenMicroConfig; error?: Error } {
  try {
    return { config: parseOpenMicroConfig(JSON.parse(readFileSync(path, "utf8")) as unknown) };
  } catch (error) {
    const failure = error instanceof Error ? error : new Error(String(error));
    if ((failure as NodeJS.ErrnoException).code === "ENOENT") return { config: DEFAULT_CONFIG };
    return { config: DEFAULT_CONFIG, error: failure };
  }
}
