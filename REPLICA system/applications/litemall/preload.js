// Litemall telemetry preload for the Electron renderer.
const { ipcRenderer } = require('electron');

const CHANNEL = 'agent-telemetry:input';
const t0 = performance.now();
const nowMs = () => Math.round((performance.now() - t0) * 1000) / 1000;

const ACTION_SELECTOR = 'button,a,input,textarea,select,[role="button"],[role="link"],[role="tab"],[role="menuitem"],[role="checkbox"],[role="switch"],[contenteditable="true"],[tabindex]';
const OPERATION_SELECTOR = [
  ACTION_SELECTOR, '.van-sku-row__item', '.van-goods-action-button', '.van-goods-action-icon',
  '.van-stepper__plus', '.van-stepper__minus', '.van-card', '.van-tab', '.van-image-preview', 'form',
].join(',');
const MOVE_MIN_MS = 25;
let inputSequence = 0;
let pointerSequence = 0;
let wheelSequence = 0;
let scrollSequence = 0;
let clickSequence = 0;
let lastPointer = null;

function round(value) { return Math.round(Number(value || 0) * 100) / 100; }
function rectOf(el) {
  if (!el || typeof el.getBoundingClientRect !== 'function') return undefined;
  const rect = el.getBoundingClientRect();
  if (!rect || rect.width <= 0 || rect.height <= 0) return undefined;
  return { left: round(rect.left), top: round(rect.top), width: round(rect.width), height: round(rect.height) };
}
function windowBounds() { return { left: 0, top: 0, width: round(window.innerWidth), height: round(window.innerHeight) }; }
function classToken(el) {
  const value = typeof el?.className === 'string' ? el.className : '';
  return value.split(/\s+/).find(Boolean);
}
function textHint(el) {
  if (!el) return '';
  return [
    el.getAttribute?.('aria-label'), el.getAttribute?.('title'), el.getAttribute?.('placeholder'),
    el.getAttribute?.('data-action'), el.getAttribute?.('data-testid'), el.getAttribute?.('class'), el.id, classToken(el),
    String(el.textContent || '').slice(0, 80),
  ].filter(Boolean).join(' ').replace(/\s+/g, ' ').toLowerCase();
}
function controlFor(node) {
  const el = node instanceof Element ? node : null;
  return el?.closest?.(ACTION_SELECTOR) || el;
}
function target(node) {
  const el = controlFor(node);
  if (!el || !el.getAttribute) return {};
  const role = el.getAttribute('role') || undefined;
  const tag = el.tagName?.toLowerCase();
  const controlKind = role || tag || 'unknown';
  return {
    target: {
      tag, role,
      stableId: el.id || el.getAttribute('data-testid') || undefined,
      targetClass: classToken(el),
      controlKind,
    },
    targetBounds: rectOf(el),
    windowBounds: windowBounds(),
    deviceScaleFactor: window.devicePixelRatio || 1,
  };
}
function elementValueSnapshot(node) {
  const el = controlFor(node);
  if (!el) return undefined;
  if ('value' in el) return { valueLength: String(el.value || '').length };
  if (el.isContentEditable) {
    const value = String(el.textContent || '');
    return { valueLength: value.length };
  }
  return undefined;
}
function pointerPayload(e) {
  const current = { x: round(e.clientX), y: round(e.clientY) };
  const movement = lastPointer ? { dx: round(current.x - lastPointer.x), dy: round(current.y - lastPointer.y) } : { dx: 0, dy: 0 };
  lastPointer = current;
  return {
    pointerSequence: ++pointerSequence,
    pointer: {
      x: current.x, y: current.y,
      pageX: round(e.pageX), pageY: round(e.pageY),
      screenX: round(e.screenX), screenY: round(e.screenY),
      button: e.button, buttons: e.buttons, pointerType: e.pointerType,
      movementX: round(e.movementX), movementY: round(e.movementY),
      dx: movement.dx, dy: movement.dy,
    },
  };
}
function actionFor(node, source) {
  const el = node instanceof Element ? node.closest(OPERATION_SELECTOR) : null;
  if (!el || el.matches(':disabled,[aria-disabled="true"]')) return null;
  const hint = textHint(el);
  const route = `${location.pathname}${location.hash}`.toLowerCase();
  let actionId;
  let category;
  if (/van-sku-row__item|sku-row|sku__/.test(hint)) { actionId = 'sku.select'; category = 'commerce'; }
  else if (/specification|add to cart|buy now|van-goods-action-button/.test(hint) && /items\/detail/.test(route)) { actionId = 'sku.panel_open'; category = 'commerce'; }
  else if (/star|shoucang|favorite|van-goods-action-icon/.test(hint) && /items\/detail/.test(route)) { actionId = 'favorite.add'; category = 'commerce'; }
  else if (/cart-o|cart-full|shopping cart/.test(hint)) { actionId = /add/.test(hint) ? 'cart.add' : 'cart.open'; category = 'commerce_navigation'; }
  else if (/stepper|van-stepper|plus|minus|quantity/.test(hint)) { actionId = 'cart.quantity_change'; category = 'commerce'; }
  else if (/checkbox|select all|selected|deselect/.test(hint)) { actionId = 'cart.selection_change'; category = 'commerce'; }
  else if (/clear|remove|delete|cart_delete|confirm delete/.test(hint)) { actionId = 'cart.remove'; category = 'commerce'; }
  else if (/checkout|pay|payment|complete/.test(hint)) { actionId = 'checkout.open'; category = 'commerce'; }
  else if (/van-card|item-title/.test(hint)) { actionId = 'product.open'; category = 'commerce_navigation'; }
  else if (/search|scan|barcode/.test(hint)) { actionId = source === 'keyboard-enter' || source === 'form-submit' ? 'search.submit' : 'search.open'; category = 'search'; }
  else if (/category|catalog|van-tab/.test(hint)) { actionId = 'category.open'; category = 'commerce_navigation'; }
  else if (/product/.test(hint)) { actionId = 'product.open'; category = 'commerce_navigation'; }
  else if (/van-image-preview|preview|gallery|swipe|image/.test(hint)) { actionId = 'image_preview.open'; category = 'media'; }
  return actionId ? { actionId, category, actionSource: source, ...target(el) } : null;
}

function send(kind, fields, layer = 'input') {
  ipcRenderer.send(CHANNEL, { layer, kind, clock: 'renderer', at: nowMs(), ...fields });
}
function mods(e) { return { alt: e.altKey, ctrl: e.ctrlKey, meta: e.metaKey, shift: e.shiftKey }; }
function emitAction(node, source) {
  const detail = actionFor(node, source);
  if (detail) send('invoked', { detail }, 'action');
}
let lastMoveAt = 0;
window.addEventListener('pointerdown', e => send('pointerdown', { ...pointerPayload(e), modifiers: mods(e), ...target(e.target) }), { capture: true, passive: true });
window.addEventListener('pointermove', e => { const t = nowMs(); if (t - lastMoveAt < MOVE_MIN_MS) return; lastMoveAt = t; send('pointermove', { ...pointerPayload(e), ...target(e.target) }); }, { capture: true, passive: true });
window.addEventListener('pointerup', e => send('pointerup', { ...pointerPayload(e), modifiers: mods(e), ...target(e.target) }), { capture: true, passive: true });
window.addEventListener('wheel', e => send('wheel', { wheelSequence: ++wheelSequence, wheel: { deltaY: round(e.deltaY), deltaX: round(e.deltaX), deltaZ: round(e.deltaZ), deltaMode: ['pixel','line','page'][e.deltaMode] || 'pixel' }, scroll: { left: round(window.scrollX), top: round(window.scrollY) }, modifiers: mods(e), ...target(e.target) }), { capture: true, passive: true });
window.addEventListener('scroll', e => send('scroll', { scrollSequence: ++scrollSequence, scroll: { left: round(window.scrollX), top: round(window.scrollY), targetLeft: round(e.target?.scrollLeft), targetTop: round(e.target?.scrollTop) }, ...target(e.target), windowBounds: windowBounds(), deviceScaleFactor: window.devicePixelRatio || 1 }), { capture: true, passive: true });
window.addEventListener('beforeinput', e => send('input', { inputSequence: ++inputSequence, text: { inputType: e.inputType || undefined, dataLength: (e.data || '').length, isComposing: !!e.isComposing }, value: elementValueSnapshot(e.target), ...target(e.target) }), { capture: true, passive: true });
window.addEventListener('focus', e => send('focus', { ...target(e.target) }), { capture: true, passive: true });
window.addEventListener('click', e => { send('click', { clickSequence: ++clickSequence, ...pointerPayload(e), modifiers: mods(e), ...target(e.target) }); emitAction(e.target, 'pointer-click'); }, { capture: true, passive: true });
window.addEventListener('submit', e => emitAction(e.target, 'form-submit'), { capture: true, passive: true });
window.addEventListener('keydown', e => { if (e.key === 'Enter') emitAction(e.target, 'keyboard-enter'); if (e.key === 'Escape' && /van-image-preview/.test(textHint(e.target))) send('invoked', { detail: { actionId: 'image_preview.close', category: 'media', actionSource: 'keyboard-escape', ...target(e.target) } }, 'action'); }, { capture: true, passive: true });
