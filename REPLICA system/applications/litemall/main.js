// Litemall telemetry entry point for the Electron main process.
const { app, BrowserWindow, ipcMain, shell } = require('electron');
const { createWriteStream, readFileSync, unlinkSync, writeFileSync } = require('node:fs');
const { performance } = require('node:perf_hooks');
const path = require('node:path');

const APP_NAME = 'litemall';
const FRAMEWORK = 'Electron';
const PROFILE = 'litemall-electron-v1';
const CLOCK = 'electron-main';
const SRC_MAIN = 'main-pre-dispatch';
const PIPE_ENV = 'AGENT_TELEMETRY_PIPE';
const IPC_CHANNEL = 'agent-telemetry:input';
const VUE_DIST = process.env.LITEMALL_VUE_DIST || '/tmp/litemall-src/litemall-vue/dist';
const BACKEND_PORT = process.env.LITEMALL_BACKEND_PORT || '8081';
const AUTH_TOKEN_FILE = process.env.LITEMALL_AUTH_TOKEN_FILE || '';
let bootstrapToken = AUTH_TOKEN_FILE ? readFileSync(AUTH_TOKEN_FILE, 'utf8').trim() : '';
if (AUTH_TOKEN_FILE) unlinkSync(AUTH_TOKEN_FILE);
console.error(`[telemetry] auth bootstrap file=${Boolean(AUTH_TOKEN_FILE)} token=${Boolean(bootstrapToken)}`);

if (process.env.AGENT_TELEMETRY_PROFILE_DIR) {
  app.setPath('userData', process.env.AGENT_TELEMETRY_PROFILE_DIR);
}
if (process.env.AGENT_TELEMETRY_WINDOW_TITLE) {
  app.setName(process.env.AGENT_TELEMETRY_WINDOW_TITLE);
}

let stream = null;
const t0 = performance.now();
const nowMs = () => Math.round((performance.now() - t0) * 1000) / 1000;

function getStream() {
  if (stream) return stream;
  const pipeArg = process.argv.find((arg) => arg.startsWith('--agent-telemetry-pipe='));
  const p = process.env[PIPE_ENV] ||
    process.env.AGENT_TELEMETRY_PIPE_PATH ||
    (pipeArg ? pipeArg.slice('--agent-telemetry-pipe='.length) : '') ||
    path.join(app.getPath('temp'), 'agent_telemetry_litemall.pipe');
  stream = createWriteStream(p, { flags: 'a' });
  return stream;
}

function writeLine(obj) {
  getStream().write(JSON.stringify(obj) + '\n');
}

function emitMetadata(name, detail = {}) {
  writeLine({ layer: 'metadata', name, clock: CLOCK, at: nowMs(), detail });
}
function emitAction(actionId, category, actionSource, detail = {}) {
  writeLine({ layer: 'action', name: 'invoked', clock: CLOCK, at: nowMs(), detail: { actionId, category, actionSource, ...detail } });
}
function onRendererIPC() {
  ipcMain.on(IPC_CHANNEL, (_e, payload) => {
    const layer = payload.layer || 'input';
    if (layer === 'input') {
      writeLine({ ...payload, layer: 'input', inputSource: 'renderer-dom', clock: CLOCK, at: nowMs() });
    } else if (layer === 'action') {
      writeLine({ layer: 'action', name: payload.kind || 'invoked', clock: CLOCK, at: nowMs(), detail: payload.detail || {} });
    } else if (layer === 'metadata') {
      writeLine({ ...payload, clock: CLOCK, at: nowMs() });
    }
  });
}

let inited = false;

function createWindow() {
  const win = new BrowserWindow({
    title: process.env.AGENT_TELEMETRY_WINDOW_TITLE || 'litemall Telemetry',
    width: 1280,
    height: 900,
    webPreferences: {
      preload: path.join(__dirname, 'preload.js'),
      contextIsolation: true,
      nodeIntegration: false,
      webSecurity: false,
      allowRunningInsecureContent: true,
    },
  });

  if (!inited) {
    onRendererIPC();
    emitMetadata('session_start', {
      application: APP_NAME,
      framework: FRAMEWORK,
      profile: PROFILE,
    });
    inited = true;
  }

  // Main-process keyboard observation before renderer dispatch.
  win.webContents.on('before-input-event', (_event, input) => {
    const kind = input.type === 'keyUp' ? 'keyup' : 'keydown';
    writeLine({
      layer: 'input', kind, inputSource: SRC_MAIN, clock: CLOCK, at: nowMs(),
      key: { keyClass: input.key.length === 1 ? 'character' : input.key.toLowerCase(), repeat: !!input.isAutoRepeat },
      modifiers: { alt: !!input.alt, ctrl: !!input.control, meta: !!input.meta, shift: !!input.shift },
    });
  });

  // Renderer lifecycle metadata is not an Action boundary.
  win.webContents.on('did-start-loading', () => {
    emitMetadata('renderer_load_started', { surface: 'litemall-webapp' });
  });
  win.webContents.on('did-fail-load', (_e, code, desc) => {
    console.error('[telemetry] did-fail-load:', code, desc);
  });
  win.webContents.on('console-message', (_e, level, message) => {
    if (level >= 2) console.error('[renderer]', message);
  });

  // Preserve the upstream external-link behavior.
  win.webContents.setWindowOpenHandler(({ url }) => {
    if (url.startsWith('http')) {
      shell.openExternal(url);
      return { action: 'deny' };
    }
    return { action: 'allow' };
  });

  // Proxy configuration belongs to the launcher, not feature collection.
  const { session } = require('electron');
  const proxyUrl = process.env.HTTPS_PROXY || '';
  const proxyConfig = proxyUrl
    ? { proxyRules: proxyUrl, proxyBypassRules: 'localhost,127.0.0.1' }
    : { proxyRules: 'direct://' };
  session.defaultSession.webRequest.onBeforeRequest(
    { urls: ['http://localhost:8080/wx/*'] },
    (details, callback) => callback({
      redirectURL: details.url.replace('http://localhost:8080', `http://localhost:${BACKEND_PORT}`),
    }),
  );
  session.defaultSession.setProxy(proxyConfig).then(() => {
    win.loadFile(path.join(VUE_DIST, 'index.html'));
  });
  win.webContents.on('did-finish-load', () => {
    if (bootstrapToken) {
      const token = bootstrapToken;
      bootstrapToken = '';
      win.webContents.executeJavaScript(
        `localStorage.setItem('Authorization', ${JSON.stringify(token)})`,
      ).then(() => {
        const runDir = process.env.AGENT_TELEMETRY_LOG_DIR;
        if (runDir) {
          writeFileSync(path.join(runDir, 'gui-auth-bootstrap.json'), JSON.stringify({
            verifiedAt: new Date().toISOString(),
            check: 'renderer_local_storage_auth_lease',
            status: 'passed',
            sensitiveValuesStored: false,
          }, null, 2) + '\n');
        }
        return win.webContents.reload();
      }).catch((error) => {
        console.error('[telemetry] auth bootstrap failed:', error.message);
      });
      return;
    }
    if (process.env.AGENT_TELEMETRY_WINDOW_TITLE) {
      win.setTitle(process.env.AGENT_TELEMETRY_WINDOW_TITLE);
    }
    emitMetadata('renderer_ready', { surface: 'litemall-webapp' });
  });
}

app.whenReady().then(() => {
  createWindow();
  app.on('activate', () => {
    if (BrowserWindow.getAllWindows().length === 0) createWindow();
  });
});

app.on('window-all-closed', () => {
  if (process.platform !== 'darwin') app.quit();
});
