import { app, BrowserWindow, ipcMain, screen } from 'electron';
import path from 'path';
import { fileURLToPath } from 'url';
import fs from 'fs';
import os from 'os';
import telemetryModule from './telemetry.cjs';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);

if (process.env.AGENT_TELEMETRY_PROFILE_DIR) {
  app.setPath('userData', process.env.AGENT_TELEMETRY_PROFILE_DIR);
}
if (process.env.AGENT_TELEMETRY_WINDOW_TITLE) {
  app.setName(process.env.AGENT_TELEMETRY_WINDOW_TITLE);
}

const isDev = !app.isPackaged;
const PORT = 8001;
const jwtSecret = process.env.STORE_POS_JWT_SECRET;
if (!jwtSecret) throw new Error('STORE_POS_JWT_SECRET must be configured locally.');

let mainWindow = null;
let stopServer = null;
let bootstrapSession = null;
const telemetry = telemetryModule.createTelemetry(app, 'trade-store-pos');

function getUserDataPaths() {
  const root = path.join(app.getPath('userData'), 'POS');
  return {
    root,
    dbDir: path.join(root, 'server', 'databases'),
    dbFile: path.join(root, 'server', 'databases', 'pos.sqlite'),
    uploads: path.join(root, 'uploads'),
    localConfig: path.join(root, 'local-config.json'),
  };
}

function ensureDirs(paths) {
  fs.mkdirSync(paths.dbDir, { recursive: true });
  fs.mkdirSync(paths.uploads, { recursive: true });
}

function readLocalConfig(paths) {
  const defaults = {
    mode: 'Standalone Point of Sale',
    serverIp: '',
    till: 1,
    apiPort: PORT,
  };
  try {
    if (fs.existsSync(paths.localConfig)) {
      return { ...defaults, ...JSON.parse(fs.readFileSync(paths.localConfig, 'utf8')) };
    }
  } catch {
    /* ignore */
  }
  return defaults;
}

function writeLocalConfig(paths, config) {
  ensureDirs(paths);
  fs.writeFileSync(paths.localConfig, JSON.stringify(config, null, 2));
}

function getLanIp() {
  const nets = os.networkInterfaces();
  for (const name of Object.keys(nets)) {
    for (const net of nets[name] || []) {
      if (net.family === 'IPv4' && !net.internal) {
        return net.address;
      }
    }
  }
  return '127.0.0.1';
}

function shouldStartServer(mode) {
  return (
    mode === 'Standalone Point of Sale' ||
    mode === 'Network Point of Sale Server'
  );
}

async function startApiServer(paths, mode) {
  if (!shouldStartServer(mode)) {
    return null;
  }

  const { createServer } = await import('../server/index.js');
  const host = mode === 'Network Point of Sale Server' ? '0.0.0.0' : '127.0.0.1';
  const expressApp = await createServer({
    dbPath: paths.dbFile,
    uploadsPath: paths.uploads,
    jwtSecret,
  });

  const httpServer = await new Promise((resolve, reject) => {
    const server = expressApp.listen(PORT, host, () => {
      console.log(`POS API listening on ${host}:${PORT}`);
      resolve(server);
    });
    server.on('error', reject);
  });

  return () =>
    new Promise((resolve) => {
      httpServer.close(() => resolve());
    });
}

async function renewBaselineSession() {
  if (process.env.STORE_POS_BASELINE_RENEWAL !== '1') return null;
  const username = process.env.STORE_POS_BASELINE_USERNAME || 'admin';
  const password = process.env.STORE_POS_BASELINE_PASSWORD;
  if (!password) throw new Error('Baseline session renewal credentials are unavailable.');
  const response = await fetch(`http://127.0.0.1:${PORT}/api/users/login`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ username, password }),
  });
  if (!response.ok) throw new Error(`Baseline session renewal failed with HTTP ${response.status}.`);
  return response.json();
}

function createWindow() {
  const { width, height } = screen.getPrimaryDisplay().workAreaSize;
  const iconPath = fs.existsSync(path.join(__dirname, '..', 'build', 'icon.ico'))
    ? path.join(__dirname, '..', 'build', 'icon.ico')
    : path.join(__dirname, '..', 'public', 'favicon.ico');
  mainWindow = new BrowserWindow({
    title: process.env.AGENT_TELEMETRY_WINDOW_TITLE || 'Store-POS Telemetry',
    width,
    height,
    minWidth: 1100,
    minHeight: 700,
    show: false,
    icon: iconPath,
    webPreferences: {
      preload: path.join(__dirname, 'preload.cjs'),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: false,
    },
  });

  mainWindow.maximize();
  mainWindow.webContents.on('before-input-event', (_event, input) => telemetry.write('input', 'main_before_input', { type: input.type, keyClass: input.key.length === 1 ? 'character' : input.key.toLowerCase(), isAutoRepeat: input.isAutoRepeat }));
  mainWindow.show();

  const requestFilter = { urls: [`http://127.0.0.1:${PORT}/api/*`] };
  mainWindow.webContents.session.webRequest.onBeforeRequest(requestFilter, (details, callback) => {
    telemetry.write('metadata', 'api_request_started', { method: details.method });
    callback({});
  });
  mainWindow.webContents.session.webRequest.onCompleted(requestFilter, (details) => {
    telemetry.write('metadata', 'api_request_completed', { method: details.method, statusCode: details.statusCode });
  });
  mainWindow.webContents.session.webRequest.onErrorOccurred(requestFilter, (details) => {
    telemetry.write('metadata', 'api_request_failed', { method: details.method });
  });

  // Distinguish navigation beginning from the renderer's own ready signal.
  telemetry.write('metadata', 'renderer_load_started', { renderer: isDev ? 'vite' : 'file' });
  if (isDev) {
    mainWindow.loadURL(process.env.STORE_POS_RENDERER_URL || 'http://127.0.0.1:5173');
  } else {
    mainWindow.loadFile(path.join(__dirname, '..', 'dist', 'index.html'));
  }
  mainWindow.webContents.on('did-finish-load', () => {
    if (process.env.AGENT_TELEMETRY_WINDOW_TITLE) {
      mainWindow.setTitle(process.env.AGENT_TELEMETRY_WINDOW_TITLE);
    }
    if (bootstrapSession) {
      const session = bootstrapSession;
      bootstrapSession = null;
      mainWindow.webContents.executeJavaScript(`
        localStorage.setItem('pos_token', ${JSON.stringify(session.token)});
        localStorage.setItem('pos_user', ${JSON.stringify(JSON.stringify(session.user))});
        sessionStorage.setItem('store_pos_baseline_renewal_reloaded', '1');
      `).then(() => {
        telemetry.write('metadata', 'auth_bootstrap_injected', { status: 'complete' });
        mainWindow.reload();
      }).catch((err) => {
        telemetry.write('metadata', 'auth_bootstrap_failed', { status: 'failed' });
      });
    }
  });

  mainWindow.on('closed', () => {
    mainWindow = null;
  });
}

ipcMain.on('agent-telemetry', (event, record) => telemetry.receive(event, record));

ipcMain.handle('get-paths', () => {
  const paths = getUserDataPaths();
  return {
    uploads: paths.uploads,
    userData: paths.root,
  };
});

ipcMain.handle('get-local-config', () => {
  const paths = getUserDataPaths();
  return readLocalConfig(paths);
});

ipcMain.handle('set-local-config', (_event, config) => {
  const paths = getUserDataPaths();
  const current = readLocalConfig(paths);
  const next = { ...current, ...config };
  writeLocalConfig(paths, next);
  return next;
});

ipcMain.handle('get-lan-ip', () => getLanIp());

ipcMain.handle('get-api-info', () => {
  const paths = getUserDataPaths();
  const config = readLocalConfig(paths);
  const isTerminal = config.mode === 'Network Point of Sale Terminal';
  const host = isTerminal ? config.serverIp || '127.0.0.1' : '127.0.0.1';
  return {
    baseUrl: `http://${host}:${config.apiPort || PORT}/api`,
    healthUrl: `http://${host}:${config.apiPort || PORT}/`,
    mode: config.mode,
    serverIp: config.serverIp,
    till: config.till,
    lanIp: getLanIp(),
    localServerRunning: shouldStartServer(config.mode),
  };
});

// The experiment restores an immutable Electron profile for every run. Its
// short-lived JWT may expire between runs, so the local test admin can obtain
// a fresh session before the audited agent boundary. This IPC is unavailable
// in normal launches and never exposes the password to the renderer.
ipcMain.handle('renew-baseline-session', async () => {
  const session = await renewBaselineSession();
  if (!session) throw new Error('Baseline session renewal is disabled.');
  return session;
});

ipcMain.on('app-quit', () => {
  app.quit();
});

ipcMain.on('app-reload', () => {
  if (mainWindow) mainWindow.reload();
});

app.whenReady().then(async () => {
  telemetry.write('metadata', 'session_start', { appId: 'trade-store-pos', architecture: 'electron' });
  const paths = getUserDataPaths();
  ensureDirs(paths);
  const config = readLocalConfig(paths);
  writeLocalConfig(paths, config);

  try {
    stopServer = await startApiServer(paths, config.mode);
    bootstrapSession = await renewBaselineSession();
    if (bootstrapSession) telemetry.write('metadata', 'auth_bootstrap_prepared', { status: 'prepared' });
  } catch (err) {
    console.error('Failed to start API server or baseline auth bootstrap', err);
  }

  createWindow();

  app.on('activate', () => {
    if (BrowserWindow.getAllWindows().length === 0) {
      createWindow();
    }
  });
});

app.on('window-all-closed', async () => {
  if (stopServer) {
    await stopServer();
    stopServer = null;
  }
  if (process.platform !== 'darwin') {
    app.quit();
  }
});

app.on('before-quit', async () => {
  if (stopServer) {
    await stopServer();
    stopServer = null;
  }
});
