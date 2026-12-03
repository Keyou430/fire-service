// Bounded, allowlisted diagnostics. Never accept arbitrary objects or error messages.
const operations = new Set(['dailyNews', 'newsList', 'notices', 'articleLinks', 'newsDetail', 'floorMap']);
const events = new Set(['request.success', 'request.failed']);
const levels = { debug: 10, info: 20, warn: 30, error: 40 };
let threshold = levels.warn;
const records = [], repeated = new Map();

function setFireLogLevel(level) { threshold = levels[level] || levels.warn; }
function writeFireLog(level, event, details = {}) {
  if (!levels[level] || !events.has(event)) return;
  const entry = { timestamp: new Date().toISOString(), level, event,
    operation: operations.has(details.operation) ? details.operation : 'unknown' };
  if (Number.isInteger(details.status) && details.status >= 0 && details.status <= 599) entry.status = details.status;
  if (Number.isFinite(details.durationMs)) entry.durationMs = Math.max(0, Math.round(details.durationMs));
  if (/^[a-f0-9]{32}$/i.test(details.requestId || '')) entry.requestId = details.requestId;
  if (Number.isInteger(details.code) && details.code >= 0 && details.code <= 999) entry.code = details.code;
  else if (typeof details.code === 'string' && /^FIRE_(?:NOT_CONFIGURED|INVALID_CONFIG|INVALID_DATA|NETWORK_ERROR|PREVIEW_AUTH_REQUIRED)$/.test(details.code)) entry.code = details.code;
  if (level === 'warn' || level === 'error') {
    const key = [event, entry.operation, entry.status, entry.code].join(':');
    const previous = repeated.get(key), now = Date.now();
    if (previous && now - previous.time < 30000) { previous.entry.suppressed = (previous.entry.suppressed || 0) + 1; return; }
    repeated.delete(key); repeated.set(key, { time: now, entry });
    if (repeated.size > 100) repeated.delete(repeated.keys().next().value);
  }
  records.push(entry);
  if (records.length > 100) records.shift();
  if (levels[level] >= threshold && typeof console !== 'undefined') {
    const output = console[level];
    if (typeof output === 'function') { try { output.call(console, '[fire]', { ...entry }); } catch (_) { /* diagnostics never fail requests */ } }
  }
}
function getFireLogs() { return records.map(entry => ({ ...entry })); }
function clearFireLogs() { records.length = 0; repeated.clear(); }
module.exports = { writeFireLog, setFireLogLevel, getFireLogs, clearFireLogs };
