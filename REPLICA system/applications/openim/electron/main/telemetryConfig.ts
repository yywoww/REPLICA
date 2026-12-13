import { app } from "electron";

const telemetryArguments: Record<string, string> = {
  "agent-telemetry-profile-dir": "AGENT_TELEMETRY_PROFILE_DIR",
  "agent-telemetry-window-title": "AGENT_TELEMETRY_WINDOW_TITLE",
  "agent-telemetry-pipe": "AGENT_TELEMETRY_PIPE",
  "agent-telemetry-run-id": "AGENT_TELEMETRY_RUN_ID",
  "agent-telemetry-renderer-url": "AGENT_TELEMETRY_RENDERER_URL",
  "agent-telemetry-imsdk-assets": "AGENT_TELEMETRY_IMSDK_ASSETS",
};

for (const [switchName, environmentKey] of Object.entries(telemetryArguments)) {
  const value = app.commandLine.getSwitchValue(switchName);
  if (!process.env[environmentKey] && value) process.env[environmentKey] = value;
}
if (app.commandLine.hasSwitch("agent-telemetry-packaged")) process.env.AGENT_TELEMETRY_PACKAGED = "1";
if (process.env.AGENT_TELEMETRY_PROFILE_DIR) app.setPath("userData", process.env.AGENT_TELEMETRY_PROFILE_DIR);
if (process.env.AGENT_TELEMETRY_WINDOW_TITLE) app.setName(process.env.AGENT_TELEMETRY_WINDOW_TITLE);
