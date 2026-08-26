const emit = (layer: string, type: string, data: object = {}) => window.electronAPI?.telemetry({ layer, type, data });
let inputSequence = 0;
let pointerSequence = 0;
let wheelSequence = 0;
let scrollSequence = 0;
let clickSequence = 0;
let lastPointer: { x: number; y: number } | null = null;

type Bounds = { left: number; top: number; width: number; height: number };
type TargetInfo = { tag?: string; role?: string; stableId?: string; targetClass?: string; controlKind?: string };
type TargetPayload = { target?: TargetInfo; targetBounds?: Bounds; windowBounds?: Bounds; deviceScaleFactor?: number };
type ActionPayload = TargetPayload & { actionId: string; category: string; actionSource: string };

const ACTION_SELECTOR = 'button,a,input,textarea,select,[role="button"],[role="link"],[role="tab"],[role="menuitem"],[role="checkbox"],[role="switch"],[contenteditable="true"],[tabindex]';
const MOVE_MIN_MS = 25;

function round(value: number): number { return Math.round(Number(value || 0) * 100) / 100; }
function rectOf(el: Element | null | undefined): Bounds | undefined {
  if (!el || typeof el.getBoundingClientRect !== 'function') return undefined;
  const rect = el.getBoundingClientRect();
  if (!rect || rect.width <= 0 || rect.height <= 0) return undefined;
  return { left: round(rect.left), top: round(rect.top), width: round(rect.width), height: round(rect.height) };
}
function currentWindowBounds(): Bounds { return { left: 0, top: 0, width: round(window.innerWidth), height: round(window.innerHeight) }; }
function classToken(el: Element | null | undefined): string | undefined {
  const value = typeof (el as HTMLElement | undefined)?.className === 'string' ? (el as HTMLElement).className : '';
  return value.split(/\s+/).find(Boolean);
}
function textHint(el: Element | null | undefined): string {
  if (!el) return '';
  return [
    el.getAttribute?.('aria-label'), el.getAttribute?.('title'), el.getAttribute?.('placeholder'),
    el.getAttribute?.('data-action'), el.getAttribute?.('data-testid'), el.getAttribute?.('class'), (el as HTMLElement).id, classToken(el),
    String(el.textContent || '').slice(0, 80),
  ].filter(Boolean).join(' ').replace(/\s+/g, ' ').toLowerCase();
}
function controlFor(node: EventTarget | Element | null): Element | null {
  const el = node instanceof Element ? node : null;
  return el?.closest?.(ACTION_SELECTOR) || el;
}
function target(node: EventTarget | Element | null): TargetPayload {
  const el = controlFor(node);
  if (!el || !el.getAttribute) return { windowBounds: currentWindowBounds(), deviceScaleFactor: window.devicePixelRatio || 1 };
  const role = el.getAttribute('role') || undefined;
  const tag = el.tagName?.toLowerCase();
  const controlKind = role || tag || 'unknown';
  return {
    target: { tag, role, stableId: (el as HTMLElement).id || el.getAttribute('data-testid') || undefined, targetClass: classToken(el), controlKind },
    targetBounds: rectOf(el),
    windowBounds: currentWindowBounds(),
    deviceScaleFactor: window.devicePixelRatio || 1,
  };
}
function valueSnapshot(node: EventTarget | Element | null): Record<string, unknown> | undefined {
  const el = controlFor(node) as HTMLInputElement | HTMLTextAreaElement | HTMLElement | null;
  if (!el) return undefined;
  if ('value' in el) {
    const value = String((el as HTMLInputElement | HTMLTextAreaElement).value || '');
    return { valueLength: value.length };
  }
  if (el.isContentEditable) {
    const value = String(el.textContent || '');
    return { valueLength: value.length };
  }
  return undefined;
}
function keyClass(e: KeyboardEvent): string {
  if (e.key === 'Enter') return 'enter';
  if (e.key === 'Escape') return 'escape';
  if (e.key === 'Tab') return 'tab';
  if (e.key === 'Backspace' || e.key === 'Delete') return 'deletion';
  if (e.key.startsWith('Arrow')) return 'navigation';
  if (['Shift', 'Control', 'Alt', 'Meta'].includes(e.key)) return 'modifier';
  return e.key.length === 1 ? 'character' : 'other';
}
function pointerData(e: PointerEvent): Record<string, unknown> {
  const current = { x: round(e.clientX), y: round(e.clientY) };
  const movement = lastPointer ? { dx: round(current.x - lastPointer.x), dy: round(current.y - lastPointer.y) } : { dx: 0, dy: 0 };
  lastPointer = current;
  return {
    pointerSequence: ++pointerSequence,
    pointerType: e.pointerType,
    button: e.button,
    buttons: e.buttons,
    x: current.x,
    y: current.y,
    pageX: round(e.pageX),
    pageY: round(e.pageY),
    screenX: round(e.screenX),
    screenY: round(e.screenY),
    movementX: round(e.movementX),
    movementY: round(e.movementY),
    dx: movement.dx,
    dy: movement.dy,
  };
}
function actionFor(node: EventTarget | null, source: string, app: 'openim' | 'store-pos'): ActionPayload | null {
  const el = controlFor(node);
  const hint = textHint(el);
  const role = el?.getAttribute?.('role') || '';
  const tag = el?.tagName?.toLowerCase?.() || '';
  const routePath = location.pathname.toLowerCase();
  let actionId: string | undefined;
  let category: string | undefined;
  if (/send/.test(hint)) { actionId = 'message.send'; category = 'messaging'; }
  else if (/search/.test(hint) || /search/.test(routePath)) { actionId = source === 'keyboard-enter' ? 'conversation.search_submit' : 'conversation.search_open'; category = 'messaging_navigation'; }
  else if (/profile|info|detail/.test(hint)) { actionId = 'conversation.info_open'; category = 'messaging_navigation'; }
  else if (/read|unread/.test(hint)) { actionId = 'conversation.mark_read'; category = 'messaging_state'; }
  else if (/pin/.test(hint)) { actionId = 'conversation.pin_toggle'; category = 'messaging_state'; }
  else if (/lab group|group/.test(hint)) { actionId = 'conversation.open_group'; category = 'messaging_navigation'; }
  else if (/openim beta|friend|contact|chat|conversation/.test(hint)) { actionId = 'conversation.open'; category = 'messaging_navigation'; }
  else if (/emoji/.test(hint)) { actionId = 'composer.emoji_open'; category = 'composer'; }
  else if (/message status|sent/.test(hint)) { actionId = 'message.status_check'; category = 'messaging_state'; }
  return actionId ? { actionId, category: category!, actionSource: source, ...target(el) } : null;
}

function input(type: string, data: Record<string, unknown>) { emit('input', type, data); }
function action(node: EventTarget | null, source: string) {
  const detail = actionFor(node, source, 'openim');
  if (detail) emit('action', 'invoked', detail);
}
export function installTelemetry() {
  emit('metadata', 'renderer_ready', { surface: 'openim-webapp' });
  document.addEventListener('pointerdown', e => input('pointer_down', { ...pointerData(e), modifiers: { meta: e.metaKey, ctrl: e.ctrlKey, alt: e.altKey, shift: e.shiftKey }, ...target(e.target) }), true);
  document.addEventListener('pointerup', e => input('pointer_up', { ...pointerData(e), modifiers: { meta: e.metaKey, ctrl: e.ctrlKey, alt: e.altKey, shift: e.shiftKey }, ...target(e.target) }), true);
  let lastMoveAt = 0;
  document.addEventListener('pointermove', e => { const t = performance.now(); if (t - lastMoveAt < MOVE_MIN_MS) return; lastMoveAt = t; input('pointer_move', { ...pointerData(e), ...target(e.target) }); }, { capture: true, passive: true });
  document.addEventListener('wheel', e => input('wheel', { wheelSequence: ++wheelSequence, deltaX: round(e.deltaX), deltaY: round(e.deltaY), deltaZ: round(e.deltaZ), deltaMode: e.deltaMode, scrollLeft: round(window.scrollX), scrollTop: round(window.scrollY), modifiers: { meta: e.metaKey, ctrl: e.ctrlKey, alt: e.altKey, shift: e.shiftKey }, ...target(e.target) }), { capture: true, passive: true });
  document.addEventListener('scroll', e => input('scroll', { scrollSequence: ++scrollSequence, scrollLeft: round(window.scrollX), scrollTop: round(window.scrollY), targetScrollLeft: round((e.target as Element | null)?.scrollLeft || 0), targetScrollTop: round((e.target as Element | null)?.scrollTop || 0), ...target(e.target) }), { capture: true, passive: true });
  document.addEventListener('keydown', e => { input('key_down', { inputSequence: ++inputSequence, keyClass: keyClass(e), repeat: e.repeat, meta: e.metaKey, ctrl: e.ctrlKey, alt: e.altKey, shift: e.shiftKey, value: valueSnapshot(e.target), ...target(e.target) }); if (e.key === 'Enter') action(e.target, 'keyboard-enter'); }, true);
  document.addEventListener('keyup', e => input('key_up', { inputSequence: ++inputSequence, keyClass: keyClass(e), repeat: e.repeat, meta: e.metaKey, ctrl: e.ctrlKey, alt: e.altKey, shift: e.shiftKey, value: valueSnapshot(e.target), ...target(e.target) }), true);
  document.addEventListener('beforeinput', e => input('text_intent', { inputSequence: ++inputSequence, inputType: e.inputType, dataLength: (e.data || '').length, isComposing: e.isComposing, value: valueSnapshot(e.target), ...target(e.target) }), true);
  document.addEventListener('compositionend', e => input('text_intent', { inputSequence: ++inputSequence, inputType: 'insertCompositionText', isComposing: false, dataLength: e.data?.length || 0, value: valueSnapshot(e.target), ...target(e.target) }), true);
  document.addEventListener('focus', e => input('focus', { ...target(e.target) }), true);
  document.addEventListener('click', e => { input('click', { clickSequence: ++clickSequence, ...pointerData(e as PointerEvent), modifiers: { meta: e.metaKey, ctrl: e.ctrlKey, alt: e.altKey, shift: e.shiftKey }, ...target(e.target) }); action(e.target, 'pointer-click'); }, true);
}
