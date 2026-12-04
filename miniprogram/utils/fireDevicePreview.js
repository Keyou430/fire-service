const SESSION_KEY = 'fireDevicePreviewSession';
let initialization = Promise.resolve();
let initializationError = null;
let generation = 0;

// Preview authorization cannot be restored by the business WeChat login.
function previewError(message, code = 'FIRE_PREVIEW_AUTH_REQUIRED') {
  const error = new Error(message); error.code = code; return error;
}
function isDevelop() {
  return typeof wx.getAccountInfoSync === 'function' && wx.getAccountInfoSync().miniProgram.envVersion === 'develop';
}
function validOrigin(origin) {
  if (typeof origin !== 'string') return false;
  const match = /^http:\/\/(\d{1,3})\.(\d{1,3})\.(\d{1,3})\.(\d{1,3}):(\d{1,5})$/.exec(origin);
  if (!match) return false;
  const octets = match.slice(1, 5).map(Number), port = Number(match[5]);
  return octets.every((value, index) => value <= 255 && String(value) === match[index + 1])
    && octets[0] !== 0 && octets[0] !== 127 && octets[0] < 224 && port > 0 && port <= 65535 && String(port) === match[5];
}
function validSession(session, origin, token) {
  return !!session && validOrigin(origin) && session.origin === origin && typeof session.accessToken === 'string'
    && !!session.accessToken.trim() && !/[\r\n]/.test(session.accessToken) && session.accessToken !== token
    && Number.isFinite(Date.parse(session.expiresAt)) && Date.parse(session.expiresAt) > Date.now() + 10000;
}
function initializeFireDevicePreview(options = {}) {
  if (!isDevelop()) return Promise.resolve();
  const rawOrigin = options.firePreviewOrigin, code = options.firePreviewCode;
  if (rawOrigin === undefined && code === undefined) return initialization;
  let origin = rawOrigin;
  if (typeof origin === 'string' && origin.length <= 128 && !validOrigin(origin)) {
    try { origin = decodeURIComponent(origin); } catch (_) { origin = ''; }
  }
  const current = ++generation;
  initializationError = null;
  // Keep a fulfilled barrier so onLoad can start the exchange without an unhandled rejection.
  initialization = (async () => {
    const token = wx.getStorageSync('token');
    const validParameters = validOrigin(origin) && typeof code === 'string' && /^[A-Za-z0-9_-]{24,128}$/.test(code);
    const cached = wx.getStorageSync(SESSION_KEY);
    // 新二维码必须重新换票；仅同一码重入才复用，避免服务重启后继续使用旧会话。
    if (validParameters && validSession(cached, origin, token) && cached.inviteCode === code) return;
    if (typeof wx.removeStorageSync === 'function') wx.removeStorageSync(SESSION_KEY);
    else wx.setStorageSync(SESSION_KEY, null);
    if (!validParameters) throw previewError('预览参数无效');
    const session = await new Promise((resolve, reject) => wx.request({
      url: origin + '/local-device/session', method: 'POST', timeout: 20000,
      header: { 'content-type': 'application/json' }, data: { code },
      success(res) {
        if (res.statusCode >= 200 && res.statusCode < 300 && res.data && Number(res.data.code) === 200) resolve(res.data.data);
        else reject(previewError('预览授权失败'));
      }, fail() { reject(previewError('预览授权网络请求失败', 'FIRE_NETWORK_ERROR')); }
    }));
    if (token !== wx.getStorageSync('token')) throw previewError('登录状态已变化');
    if (!validSession(session, origin, token)) throw previewError('预览授权无效');
    if (current !== generation) throw previewError('预览授权已被替换');
    wx.setStorageSync(SESSION_KEY, { origin: session.origin, accessToken: session.accessToken, expiresAt: session.expiresAt, inviteCode: code });
  })().catch(error => { if (current === generation) initializationError = error; });
  return initialization;
}
async function getFireDevicePreviewSession() {
  if (!isDevelop()) return null;
  await initialization;
  if (initializationError) throw initializationError;
  const session = wx.getStorageSync(SESSION_KEY);
  if (!session) return null;
  if (!validSession(session, session.origin, wx.getStorageSync('token'))) throw previewError('预览授权已失效');
  return session;
}
module.exports = { initializeFireDevicePreview, getFireDevicePreviewSession };
