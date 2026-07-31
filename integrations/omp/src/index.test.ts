// SPDX-FileCopyrightText: 2026 Open Micro Contributors
// SPDX-License-Identifier: Apache-2.0

import assert from "node:assert/strict";
import test from "node:test";
import {
  DEFAULT_COMMAND_LIGHTS,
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


test("command lights accept only exact named colors and known controls", () => {
  assert.equal(parseNamedColor("blue"), "#4D8DFF");
  for (const invalid of ["Blue", " blue", "blue ", "#4D8DFF", "toString", "constructor"]) {
    assert.throws(() => parseNamedColor(invalid));
  }
  const config = parseOpenMicroConfig({
    command_lights: {
      "command-1": "blue",
      microphone: false,
    },
  });
  assert.equal(config.commandLights["command-1"], "#4D8DFF");
  assert.equal(config.commandLights.microphone, false);
  assert.equal(config.commandLights["command-2"], DEFAULT_COMMAND_LIGHTS["command-2"]);
  assert.throws(() => parseOpenMicroConfig({
    command_lights: { touch: "white" },
  }));
  assert.throws(() => parseOpenMicroConfig({
    command_lights: { "command-1": "BLUE" },
  }));
  assert.throws(() => parseOpenMicroConfig({ prompts: {} }));
});

test("session identifiers are valid IPC client identifiers", () => {
  assert.equal(clientIdForSession("abc/def"), "omp:abc-def");
  assert.match(clientIdForSession(""), /^[A-Za-z0-9._:-]{1,128}$/);
});
