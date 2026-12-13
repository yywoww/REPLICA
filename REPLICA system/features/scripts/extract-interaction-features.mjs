#!/usr/bin/env node

// This stage constructs Input-to-Action interactions. Window-level feature
// extraction is intentionally implemented only in build-window-features.py.

import fs from "node:fs";
import path from "node:path";
import { createHash } from "node:crypto";

const EXCLUDED_ACTIONS = new Set([
  "element.activate", "field.focus", "message.editor_focus", "navigation.open",
  "navigation.route_change", "panel.open", "panel.close", "product.list_visible",
  "renderer_ready", "settings.toggle",
]);

const BUSINESS_ACTIONS = new Set([
  "conversation.open", "conversation.open_direct", "conversation.open_group",
  "conversation.open_room", "conversation.search_open", "conversation.search_submit",
  "conversation.info_open", "conversation.mark_read", "conversation.notification_toggle",
  "conversation.pin_toggle", "message.send", "message.scroll_history",
  "message.status_check", "composer.emoji_open", "product.list_open",
  "product.search_open", "product.search_submit", "product.open", "search.open",
  "search.submit", "sku.panel_open", "sku.select", "favorite.add",
  "favorite.remove", "cart.open", "cart.add", "cart.quantity_change",
  "cart.selection_change", "cart.clear", "cart.remove", "category.open",
  "checkout.open", "image_preview.open", "image_preview.close", "discount.edit",
  "customer.panel_open", "customer.search", "customer.select", "customer.clear",
  "draft.list_open", "draft.save", "draft.restore", "draft.delete",
  "payment.method_select", "payment.amount_enter", "payment.complete",
  "payment.cancel", "timeline.open", "notifications.open", "profile.open",
  "status.interact", "status.reply", "status.boost", "status.unboost",
  "status.favorite", "status.unfavorite", "status.bookmark", "status.unbookmark",
  "status.publish", "status.delete", "account.follow", "social.mutate",
]);

const ACTION_ALIASES = new Map([
  ["message_send_requested", "message.send"],
  ["cart_item_added", "cart.add"],
  ["checkout_requested", "checkout.open"],
  ["item_selected", "product.open"],
]);

function parseArgs(argv) {
  const options = {inputs: [], out: null, includeFailedRuns: false, includePreBoundary: false};
  for (let index = 0; index < argv.length; index += 1) {
    const arg = argv[index];
    if (arg === "--include-failed-runs") { options.includeFailedRuns = true; continue; }
    if (arg === "--include-pre-boundary") { options.includePreBoundary = true; continue; }
    const value = argv[++index];
    if (!value) throw new Error(`missing value for ${arg}`);
    if (arg === "--input") options.inputs.push(path.resolve(value));
    else if (arg === "--out") options.out = path.resolve(value);
    else throw new Error(`unknown option: ${arg}`);
  }
  if (!options.inputs.length || !options.out) {
    throw new Error("usage: extract-interaction-features.mjs --input RUN_ROOT [--input RUN_ROOT] --out OUTPUT");
  }
  return options;
}

function* walk(directory) {
  if (!fs.existsSync(directory)) return;
  for (const entry of fs.readdirSync(directory, {withFileTypes: true})) {
    const full = path.join(directory, entry.name);
    if (entry.isDirectory()) yield* walk(full);
    else if ((entry.isFile() || entry.isSymbolicLink()) && entry.name === "telemetry.jsonl") yield full;
  }
}

function readJson(file, fallback = {}) {
  try { return JSON.parse(fs.readFileSync(file, "utf8")); } catch { return fallback; }
}

function numericTime(event) {
  const at = Number(event.at);
  return Number.isFinite(at) ? at : Number(event.seq ?? 0);
}

function readJsonl(file) {
  return fs.readFileSync(file, "utf8").split(/\n+/).filter(Boolean).map((line) => JSON.parse(line))
    .sort((left, right) => Number(left.seq ?? 0) - Number(right.seq ?? 0) || numericTime(left) - numericTime(right));
}

function inferController(value) {
  const lower = String(value).toLowerCase();
  return ["human", "codex", "hermes", "openclaw"].find((name) => lower.includes(name)) ?? "unknown";
}

function inferApp(value) {
  const lower = String(value).toLowerCase();
  return ["store-pos", "element", "openim", "litemall", "tokodon"].find((name) => lower.includes(name)) ?? "unknown";
}

function inferTask(value) {
  const match = String(value).match(/(?:^|[-_/])([EOLPT]\d{2})(?:[-_/]|$)/i);
  return match ? match[1].toUpperCase() : "unknown";
}

function runMetadata(telemetryFile) {
  const runDirectory = path.dirname(telemetryFile);
  const manifest = readJson(path.join(runDirectory, "manifest.json"));
  return {
    app: inferApp(manifest.app ?? manifest.application ?? runDirectory),
    controller: inferController(manifest.actorId ?? manifest.controller ?? runDirectory),
    taskId: String(manifest.taskId ?? inferTask(runDirectory)),
    runId: String(manifest.runId ?? path.basename(runDirectory)),
    result: String(manifest.result ?? "unknown"),
  };
}

function actionId(event) {
  const raw = String(event.detail?.actionId ?? event.data?.actionId ?? event.actionId ?? event.name ?? "");
  return ACTION_ALIASES.get(raw) ?? raw;
}

function isBusinessAction(event) {
  if (event.layer !== "action") return false;
  const id = actionId(event);
  return !EXCLUDED_ACTIONS.has(id) && BUSINESS_ACTIONS.has(id);
}

function postBoundaryEvents(runDirectory, events, includePreBoundary) {
  if (includePreBoundary) return events;
  const boundary = readJson(path.join(runDirectory, "collection-boundary.json"));
  const sequence = Number(boundary.seq ?? boundary.firstIncludedSequence);
  if (Number.isFinite(sequence)) return events.filter((event) => Number(event.seq ?? sequence) >= sequence);
  const recordedAt = Date.parse(boundary.recordedAt ?? "");
  if (!Number.isFinite(recordedAt)) return events;
  return events.filter((event) => {
    const receivedAt = Date.parse(event.receivedAt ?? "");
    return !Number.isFinite(receivedAt) || receivedAt >= recordedAt;
  });
}

function stableId(value) {
  return createHash("sha256").update(String(value)).digest("hex").slice(0, 16);
}

function interactionsForFile(telemetryFile, options) {
  const runDirectory = path.dirname(telemetryFile);
  const metadata = runMetadata(telemetryFile);
  if (!options.includeFailedRuns && metadata.result !== "success") return [];
  const events = postBoundaryEvents(runDirectory, readJsonl(telemetryFile), options.includePreBoundary);
  const interactions = [];
  let previousActionIndex = -1;
  for (let index = 0; index < events.length; index += 1) {
    const actionEvent = events[index];
    if (!isBusinessAction(actionEvent)) continue;
    const inputs = events.slice(previousActionIndex + 1, index).filter((event) => event.layer === "input");
    const action = actionId(actionEvent);
    interactions.push({
      schemaVersion: "replica-interaction-v1",
      interactionId: stableId(`${metadata.runId}|${actionEvent.seq ?? index}|${action}`),
      ...metadata,
      interactionIndex: interactions.length + 1,
      inputs,
      action,
      actionEvent,
    });
    previousActionIndex = index;
  }
  return interactions;
}

function csv(rows) {
  const headers = Object.keys(rows[0] ?? {empty: ""});
  const quote = (value) => `"${String(value ?? "").replaceAll('"', '""')}"`;
  return `${headers.join(",")}\n${rows.map((row) => headers.map((header) => quote(row[header])).join(",")).join("\n")}\n`;
}

const options = parseArgs(process.argv.slice(2));
const telemetryFiles = [...new Set(options.inputs.flatMap((input) => [...walk(input)]))];
const interactions = telemetryFiles.flatMap((file) => interactionsForFile(file, options));
const counts = new Map();
for (const row of interactions) {
  const key = `${row.app}|${row.controller}|${row.taskId}|${row.runId}`;
  counts.set(key, (counts.get(key) ?? 0) + 1);
}
const coverage = [...counts].map(([key, interactionCount]) => {
  const [app, controller, taskId, runId] = key.split("|");
  return {app, controller, task_id: taskId, run_id: runId, interactions: interactionCount};
});

fs.mkdirSync(options.out, {recursive: true});
fs.writeFileSync(path.join(options.out, "interactions.jsonl"), interactions.map((row) => JSON.stringify(row)).join("\n") + (interactions.length ? "\n" : ""));
fs.writeFileSync(path.join(options.out, "interaction-counts-by-run.csv"), csv(coverage));
fs.writeFileSync(path.join(options.out, "summary.json"), JSON.stringify({
  schemaVersion: "replica-interaction-summary-v1",
  telemetryFiles: telemetryFiles.length,
  interactions: interactions.length,
  runs: coverage.length,
  note: "Window-level normalized features are produced by build-window-features.py.",
}, null, 2) + "\n");
console.log(`constructed ${interactions.length} interactions from ${telemetryFiles.length} telemetry files`);
