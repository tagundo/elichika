"use strict";

const fs = require("fs");
const { bindEarlyCameraRoles } = require("./bind-early-camera-roles.cjs");
const fixture = require("../camera1-floor-onset.json");

try {
  const source = JSON.parse(fs.readFileSync(0, "utf8"));
  process.stdout.write(JSON.stringify(bindEarlyCameraRoles({ ...source, fixture })) + "\n");
} catch (error) {
  process.stderr.write(String(error?.message || error).slice(0, 240) + "\n");
  process.exitCode = 1;
}
