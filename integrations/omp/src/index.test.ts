// SPDX-FileCopyrightText: 2026 Open Micro Contributors
// SPDX-License-Identifier: Apache-2.0

import assert from "node:assert/strict";
import test from "node:test";
import {
  DEFAULT_COMMAND_LIGHTS,
  DEFAULT_PROMPTS,
  parseNamedColor,
  parseOpenMicroConfig,
} from "./config.js";
import { clientIdForSession, stepThinkingLevel } from "./index.js";

test("thinking levels clamp and normalize inherit", () => {
  assert.equal(stepThinkingLevel("inherit", 1), "high");
  assert.equal(stepThinkingLevel(undefined, -1), "low");
  assert.equal(stepThinkingLevel("off", -1), "off");
  assert.equal(stepThinkingLevel("max", 1), "max");
  assert.equal(stepThinkingLevel("high", 1), "xhigh");
  assert.equal(stepThinkingLevel("xhigh", 1), "max");
  assert.equal(stepThinkingLevel("xhigh", -1), "high");
});

test("joystick prompts can be replaced or disabled", () => {
  const prompts = parseOpenMicroConfig({ joystick: { up: "Inspect it.", right: false } }).prompts;
  assert.equal(prompts.up, "Inspect it.");
  assert.equal(prompts.right, false);
  assert.equal(prompts.down, DEFAULT_PROMPTS.down);
  assert.throws(() => parseOpenMicroConfig({ joystick: { diagonal: "invalid" } }));
  assert.throws(() => parseOpenMicroConfig({ joystick: { up: "" } }));
  assert.equal(
    parseOpenMicroConfig({ joystick: { up: "é".repeat(2048) } }).prompts.up,
    "é".repeat(2048),
  );
  assert.throws(() => parseOpenMicroConfig({ joystick: { up: "é".repeat(2049) } }));
});

test("command lights accept only exact named colors and known controls", () => {
  assert.equal(parseNamedColor("blue"), "#4D8DFF");
  for (const invalid of ["Blue", " blue", "blue ", "#4D8DFF", "toString", "constructor"]) {
    assert.throws(() => parseNamedColor(invalid));
  }
  const config = parseOpenMicroConfig({
    joystick: {},
    command_lights: {
      "command-1": "blue",
      microphone: false,
    },
  });
  assert.equal(config.commandLights["command-1"], "#4D8DFF");
  assert.equal(config.commandLights.microphone, false);
  assert.equal(config.commandLights["command-2"], DEFAULT_COMMAND_LIGHTS["command-2"]);
  assert.throws(() => parseOpenMicroConfig({
    joystick: {},
    command_lights: { touch: "white" },
  }));
  assert.throws(() => parseOpenMicroConfig({
    joystick: {},
    command_lights: { "command-1": "BLUE" },
  }));
});

test("session identifiers are valid IPC client identifiers", () => {
  assert.equal(clientIdForSession("abc/def"), "omp:abc-def");
  assert.match(clientIdForSession(""), /^[A-Za-z0-9._:-]{1,128}$/);
});
