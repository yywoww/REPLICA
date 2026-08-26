import { app } from "electron";
import { join } from "node:path";
import "./telemetryConfig";
import { createMainWindow } from "./windowManage";
import { createTray } from "./trayManage";
import { setIpcMainListener } from "./ipcHandlerManage";
import { setAppGlobalData, setAppListener, setSingleInstance } from "./appManage";
import createAppMenu from "./menuManage";
import { isLinux } from "../utils";
import { getLogger } from "../utils/log";
import { initI18n } from "../i18n";
import { installTelemetry, telemetry } from './telemetry';

export const logger = getLogger(join(app.getPath("userData"), `/OpenIMData/logs`));

const init = () => {
  initI18n();
  createMainWindow();
  createAppMenu();
  createTray();
};

setAppGlobalData();
installTelemetry();
setIpcMainListener();
setSingleInstance();
setAppListener(init);

app.whenReady().then(() => {
  telemetry('metadata', 'run_started', { appId: 'im-openim', architecture: 'electron' });
  isLinux ? setTimeout(init, 300) : init();
});
