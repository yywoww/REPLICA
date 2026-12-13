import { type BrowserWindow, ipcMain } from "electron";
import { appendFileSync } from "node:fs";
import { performance } from "node:perf_hooks";

const PIPE_ENV = "AGENT_TELEMETRY_PIPE";
const IPC_CHANNEL = "agent-telemetry:input";
const CLOCK = "element-main";
let configured = false;
const t0 = performance.now();

function nowMs(): number {
    return Math.round((performance.now() - t0) * 1000) / 1000;
}

function telemetryEnabled(): boolean {
    return Boolean(process.env[PIPE_ENV]);
}

function keyClass(key: string): string {
    if (key === "Enter" || key === "Return") return "enter";
    if (key === "Escape") return "escape";
    if (key === "Backspace" || key === "Delete") return "deletion";
    if (key.startsWith("Arrow")) return "navigation";
    if (["Shift", "Control", "Alt", "Meta"].includes(key)) return "modifier";
    return key.length === 1 ? "character" : "other";
}

function write(event: Record<string, unknown>): void {
    const pipe = process.env[PIPE_ENV];
    if (!pipe) return;

    try {
        appendFileSync(pipe, JSON.stringify(event) + "\n");
    } catch (error) {
        console.warn("Telemetry output disabled:", error instanceof Error ? error.message : String(error));
    }
}

function installRendererChannel(): void {
    ipcMain.on(IPC_CHANNEL, (_event, payload: Record<string, unknown>) => {
        const layer = payload.layer === "action" || payload.layer === "metadata" ? payload.layer : "input";
        write({ ...payload, layer, inputSource: layer === "input" ? "renderer-dom" : undefined,
            clock: CLOCK, at: nowMs() });
    });
}

export function attachTelemetry(window: BrowserWindow): void {
    if (!telemetryEnabled()) return;
    if (!configured) {
        installRendererChannel();
        configured = true;
        write({
            layer: "metadata",
            name: "session_start",
            clock: CLOCK,
            at: nowMs(),
            detail: {
                application: "Element",
                framework: "Electron",
                profile: process.env.AGENT_TELEMETRY_PROFILE || "matrix-im-v1",
            },
        });
    }

    window.webContents.on("before-input-event", (_event, input) => {
        write({
            layer: "input",
            kind: input.type === "keyUp" ? "keyup" : "keydown",
            inputSource: "main-pre-dispatch",
            clock: CLOCK,
            at: nowMs(),
            key: { keyClass: keyClass(input.key), repeat: Boolean(input.isAutoRepeat) },
            modifiers: {
                alt: Boolean(input.alt),
                ctrl: Boolean(input.control),
                meta: Boolean(input.meta),
                shift: Boolean(input.shift),
            },
        });
    });
    window.webContents.once("did-start-loading", () => {
        write({
            layer: "metadata",
            name: "renderer_load_started",
            clock: CLOCK,
            at: nowMs(),
            detail: { surface: "matrix-webapp" },
        });
    });
    window.webContents.once("did-finish-load", () => {
        write({
            layer: "metadata",
            name: "renderer_ready",
            clock: CLOCK,
            at: nowMs(),
            detail: { surface: "matrix-webapp" },
        });
    });
}
