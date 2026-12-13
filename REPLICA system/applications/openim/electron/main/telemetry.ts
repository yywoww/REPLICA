import { ipcMain } from 'electron';

const bridgePath = process.env.AGENT_TELEMETRY_SDK_BRIDGE;
if (!bridgePath) {
  throw new Error('AGENT_TELEMETRY_SDK_BRIDGE must be set by the OpenIM launcher.');
}
const { convertAndWrite } = require(bridgePath);

export function telemetry(layer: string, type: string, data: object = {}) {
  convertAndWrite(layer, type, data);
}

export function installTelemetry() {
  ipcMain.on('agent-telemetry', (_event, record) => {
    const layer = record?.layer || 'input';
    const type = record?.type || 'unknown';
    const data = record?.data || {};
    telemetry(layer, type, data);
  });
}
