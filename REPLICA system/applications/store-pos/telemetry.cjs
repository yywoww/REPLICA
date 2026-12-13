const bridgePath = process.env.AGENT_TELEMETRY_SDK_BRIDGE;
if (!bridgePath) {
  throw new Error('AGENT_TELEMETRY_SDK_BRIDGE must be set by the Store-POS launcher.');
}
const { convertAndWrite } = require(bridgePath);

function createTelemetry() {
  const write = (layer, type, data = {}) => convertAndWrite(layer, type, data);
  const receive = (_event, record) => {
    const layer = record.layer || 'input';
    const type = record.type || 'unknown';
    const data = record.data || {};
    write(layer, type, data);
  };
  return { write, receive };
}

module.exports = { createTelemetry };
