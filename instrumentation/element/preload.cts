/*
Copyright 2024 New Vector Ltd.
Copyright 2018, 2019 , 2021 New Vector Ltd

SPDX-License-Identifier: AGPL-3.0-only OR GPL-3.0-only OR LicenseRef-Element-Commercial
Please see LICENSE files in the repository root for full details.
*/

// This file is compiled to CommonJS rather than ESM otherwise the browser chokes on the import statement.

import { ipcRenderer, contextBridge, IpcRendererEvent } from "electron";

// Expose only expected IPC wrapper APIs to the renderer process to avoid
// handing out generalised messaging access.

const CHANNELS = [
    "app_onAction",
    "before-quit",
    "check_updates",
    "install_update",
    "ipcCall",
    "ipcReply",
    "loudNotification",
    "preferences",
    "seshat",
    "seshatReply",
    "setBadgeCount",
    "update-downloaded",
    "userDownloadCompleted",
    "userDownloadAction",
    "openDesktopCapturerSourcePicker",
    "userAccessToken",
    "homeserverUrl",
    "serverSupportedVersions",
    "showToast",
];

contextBridge.exposeInMainWorld("electron", {
    on(channel: string, listener: (event: IpcRendererEvent, ...args: any[]) => void): void {
        if (!CHANNELS.includes(channel)) {
            console.error(`Unknown IPC channel ${channel} ignored`);
            return;
        }
        ipcRenderer.on(channel, listener);
    },
    send(channel: string, ...args: any[]): void {
        if (!CHANNELS.includes(channel)) {
            console.error(`Unknown IPC channel ${channel} ignored`);
            return;
        }
        ipcRenderer.send(channel, ...args);
    },

    async initialise(): Promise<{
        protocol: string;
        sessionId: string;
        config: IConfigOptions;
        supportedSettings: Record<string, boolean>;
        supportsBadgeOverlay: boolean;
    }> {
        ipcRenderer.emit("initialise");
        const [{ protocol, sessionId }, config, supportedSettings] = await Promise.all([
            ipcRenderer.invoke("getProtocol"),
            ipcRenderer.invoke("getConfig"),
            ipcRenderer.invoke("getSupportedSettings"),
        ]);
        return { protocol, sessionId, config, supportedSettings, supportsBadgeOverlay: process.platform === "win32" };
    },

    async setSettingValue(settingName: string, value: any): Promise<void> {
        return ipcRenderer.invoke("setSettingValue", settingName, value);
    },
    async getSettingValue(settingName: string): Promise<any> {
        return ipcRenderer.invoke("getSettingValue", settingName);
    },
});

const telemetryChannel = "agent-telemetry:input";
const telemetryStartedAt = Date.now();
const ACTION_SELECTOR = "button,[role=button],a,input,textarea,select,[role=tab],[role=menuitem],[role=checkbox],[role=switch],[role=textbox],[contenteditable=true],[aria-label],[title],[data-testid],[tabindex]";
let lastPointerMoveAt = 0;

interface TelemetryEvent { target: unknown; }
interface PointerTelemetryEvent extends TelemetryEvent {
    clientX: number; clientY: number; button: number; buttons: number; pointerType: string;
    altKey: boolean; ctrlKey: boolean; metaKey: boolean; shiftKey: boolean;
}
interface WheelTelemetryEvent extends PointerTelemetryEvent { deltaX: number; deltaY: number; deltaMode: number; }
interface InputTelemetryEvent extends TelemetryEvent { inputType: string; data: string | null; }
interface KeyboardTelemetryEvent extends TelemetryEvent { key: string; code?: string; shiftKey: boolean; isComposing: boolean; altKey: boolean; ctrlKey: boolean; metaKey: boolean; }
interface LocationLike { href: string; pathname?: string; hash?: string; }
interface RectLike { left: number; top: number; width: number; height: number; }
interface GuiElement {
    tagName?: string;
    textContent?: string | null;
    className?: unknown;
    id?: string;
    isContentEditable?: boolean;
    closest(selector: string): GuiElement | null;
    getAttribute(name: string): string | null;
    getBoundingClientRect(): RectLike;
}
interface BrowserLike { scrollX: number; scrollY: number; innerWidth: number; innerHeight: number; devicePixelRatio: number; location: LocationLike; Element?: new (...args: any[]) => unknown; addEventListener(type: string, listener: (event: any) => void, options?: unknown): void; }

const browser = globalThis as unknown as BrowserLike;

function telemetryNowMs(): number { return Date.now() - telemetryStartedAt; }
function round(value: number): number { return Math.round(value * 100) / 100; }
function isElement(value: unknown): value is GuiElement {
    return typeof browser.Element !== "undefined" && value instanceof browser.Element;
}
function controlFor(value: unknown): GuiElement | undefined {
    const element = isElement(value) ? value : undefined;
    return element?.closest(ACTION_SELECTOR) || element;
}
function classToken(element: GuiElement | undefined): string | undefined {
    const value = typeof element?.className === "string" ? element.className : "";
    return value.split(/\s+/).find(Boolean);
}
function rectFor(element: GuiElement | undefined): Record<string, number> | undefined {
    if (!element) return undefined;
    const rect = element.getBoundingClientRect();
    if (rect.width <= 0 || rect.height <= 0) return undefined;
    return { left: round(rect.left), top: round(rect.top), width: round(rect.width), height: round(rect.height) };
}
function windowBounds(): Record<string, number> { return { left: 0, top: 0, width: round(browser.innerWidth), height: round(browser.innerHeight) }; }
function targetFields(value: unknown): Record<string, unknown> {
    const element = controlFor(value);
    if (!element) return { windowBounds: windowBounds(), deviceScaleFactor: browser.devicePixelRatio || 1 };
    return {
        target: {
            tag: element.tagName?.toLowerCase(),
            role: element.getAttribute("role") || undefined,
            stableId: element.id || element.getAttribute("data-testid") || undefined,
            targetClass: classToken(element),
            controlKind: element.getAttribute("role") || element.tagName?.toLowerCase(),
        },
        targetBounds: rectFor(element),
        windowBounds: windowBounds(),
        deviceScaleFactor: browser.devicePixelRatio || 1,
    };
}
function hintText(value: unknown): string {
    const element = controlFor(value);
    if (!element) return "";
    return [
        element.getAttribute("aria-label"), element.getAttribute("title"), element.getAttribute("placeholder"),
        element.getAttribute("data-testid"), element.id, classToken(element),
        (element.textContent || "").slice(0, 80),
    ].filter(Boolean).join(" ").replace(/\s+/g, " ").toLowerCase();
}
function telemetryModifiers(event: PointerTelemetryEvent | KeyboardTelemetryEvent): Record<string, boolean> {
    return { alt: Boolean(event.altKey), ctrl: Boolean(event.ctrlKey), meta: Boolean(event.metaKey), shift: Boolean(event.shiftKey) };
}
function keyClass(event: KeyboardTelemetryEvent): string {
    if (event.key === "Enter") return "enter";
    if (event.key === "Escape") return "escape";
    if (event.key === "Tab") return "tab";
    if (event.key === "Backspace" || event.key === "Delete") return "deletion";
    if (event.key.startsWith("Arrow")) return "navigation";
    if (["Shift", "Control", "Alt", "Meta"].includes(event.key)) return "modifier";
    return event.key.length === 1 ? "character" : "other";
}
function sendTelemetry(kind: string, fields: Record<string, unknown>): void {
    ipcRenderer.send(telemetryChannel, { kind, clock: "element-renderer", at: telemetryNowMs(), ...fields });
}
function sendAction(detail: Record<string, unknown>): void {
    ipcRenderer.send(telemetryChannel, { layer: "action", name: "invoked", clock: "element-renderer", at: telemetryNowMs(), detail });
}
function isComposer(value: unknown): boolean {
    const element = controlFor(value);
    return Boolean(element?.isContentEditable || element?.getAttribute("role") === "textbox" || element?.tagName === "TEXTAREA");
}
function actionFor(value: unknown, source: string): Record<string, unknown> | null {
    const hint = hintText(value);
    const element = controlFor(value);
    const tag = element?.tagName?.toLowerCase() || "";
    const role = element?.getAttribute("role") || "";
    let actionId: string | undefined;
    let category: string | undefined;
    if (/send/.test(hint)) { actionId = "message.send"; category = "messaging"; }
    else if (/search/.test(hint)) { actionId = source === "keyboard-enter" ? "conversation.search_submit" : "conversation.search_open"; category = "messaging_navigation"; }
    else if (/room info|people|members|info|detail|profile/.test(hint)) { actionId = "conversation.info_open"; category = "messaging_navigation"; }
    else if (/mark.*read|read|unread/.test(hint)) { actionId = "conversation.mark_read"; category = "messaging_state"; }
    else if (/problem discussion|room/.test(hint)) { actionId = "conversation.open_room"; category = "messaging_navigation"; }
    else if (/researcher|direct|dm/.test(hint)) { actionId = "conversation.open_direct"; category = "messaging_navigation"; }
    else if (/notification|mute/.test(hint)) { actionId = "conversation.notification_toggle"; category = "messaging_state"; }
    else if (/message status|sent/.test(hint)) { actionId = "message.status_check"; category = "messaging_state"; }
    else if (/emoji/.test(hint)) { actionId = "composer.emoji_open"; category = "composer"; }
    return actionId ? { actionId, category, actionSource: source, ...targetFields(value) } : null;
}

function installTelemetry(): void {
    const options = { capture: true, passive: true };
    browser.addEventListener("pointerdown", (event: TelemetryEvent) => {
        const pointer = event as PointerTelemetryEvent;
        sendTelemetry("pointerdown", { pointer: { x: pointer.clientX, y: pointer.clientY, button: pointer.button, buttons: pointer.buttons, pointerType: pointer.pointerType }, modifiers: telemetryModifiers(pointer), ...targetFields(pointer.target) });
    }, options);
    browser.addEventListener("pointermove", (event: TelemetryEvent) => {
        const pointer = event as PointerTelemetryEvent;
        if (telemetryNowMs() - lastPointerMoveAt < 25) return;
        lastPointerMoveAt = telemetryNowMs();
        sendTelemetry("pointermove", { pointer: { x: pointer.clientX, y: pointer.clientY, buttons: pointer.buttons, pointerType: pointer.pointerType }, ...targetFields(pointer.target) });
    }, options);
    browser.addEventListener("pointerup", (event: TelemetryEvent) => {
        const pointer = event as PointerTelemetryEvent;
        sendTelemetry("pointerup", { pointer: { x: pointer.clientX, y: pointer.clientY, button: pointer.button, buttons: pointer.buttons, pointerType: pointer.pointerType }, modifiers: telemetryModifiers(pointer), ...targetFields(pointer.target) });
    }, options);
    browser.addEventListener("wheel", (event: TelemetryEvent) => {
        const wheel = event as WheelTelemetryEvent;
        sendTelemetry("wheel", { wheel: { deltaX: wheel.deltaX, deltaY: wheel.deltaY, deltaMode: ["pixel", "line", "page"][wheel.deltaMode] || "pixel" }, modifiers: telemetryModifiers(wheel), ...targetFields(wheel.target) });
    }, options);
    browser.addEventListener("scroll", () => sendTelemetry("scroll", { scroll: { left: browser.scrollX, top: browser.scrollY }, windowBounds: windowBounds(), deviceScaleFactor: browser.devicePixelRatio || 1 }), options);
    browser.addEventListener("beforeinput", (event: TelemetryEvent) => {
        const input = event as InputTelemetryEvent;
        sendTelemetry("input", { text: { inputType: input.inputType || undefined, dataLength: (input.data || "").length }, ...targetFields(input.target) });
    }, options);
    browser.addEventListener("focus", (event: TelemetryEvent) => sendTelemetry("focus", targetFields(event.target)), options);
    browser.addEventListener("click", (event: TelemetryEvent) => { const action = actionFor(event.target, "pointer-click"); if (action) sendAction(action); }, options);
    browser.addEventListener("submit", (event: TelemetryEvent) => { const action = actionFor(event.target, "form-submit"); if (action) sendAction(action); }, options);
    browser.addEventListener("keydown", (event: TelemetryEvent) => {
        const keyboard = event as KeyboardTelemetryEvent;
        sendTelemetry("keydown", { key: { class: keyClass(keyboard), repeat: false }, modifiers: telemetryModifiers(keyboard), ...targetFields(keyboard.target) });
        if (keyboard.key === "Enter" && !keyboard.shiftKey && !keyboard.isComposing) {
            const action = isComposer(keyboard.target) ? { actionId: "message.send", category: "messaging", actionSource: "keyboard-enter", ...targetFields(keyboard.target) } : actionFor(keyboard.target, "keyboard-enter");
            if (action) sendAction(action);
        }
    }, options);
    browser.addEventListener("DOMContentLoaded", () => {
        ipcRenderer.send(telemetryChannel, { layer: "metadata", name: "renderer_ready", clock: "element-renderer", at: telemetryNowMs(), detail: { surface: "matrix-webapp" } });
    }, { once: true });
}

installTelemetry();
