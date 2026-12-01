"use strict";

const fs = require("fs");
const { bindEarlyCameraRoles } = require("./bind-early-camera-roles.cjs");
const fixture = require("../camera1-floor-onset.json");
const {bindFloor4774} = require("./bind-floor-4774.cjs");

try {
  const source = JSON.parse(fs.readFileSync(0, "utf8"));
  const bind = source.caseKey === "floor4774" ? bindFloor4774 : bindEarlyCameraRoles;
  process.stdout.write(JSON.stringify(bind({ ...source, fixture })) + "\n");
} catch (error) {
  process.stderr.write(String(error?.message || error).slice(0, 240) + "\n");
  process.exitCode = 1;
}
