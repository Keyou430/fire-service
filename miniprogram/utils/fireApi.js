const NOT_CONFIGURED = 'FIRE_NOT_CONFIGURED';
let sessionProvider = null;
const localFloorImages = new WeakSet();
const localVideoSources = new Map();
const routes = {
  dailyNews: '/api/fire/v1/daily-news', newsList: '/api/fire/v1/news', notices: '/api/fire/v1/notices',
  articleLinks: id => '/api/fire/v1/news/' + encodeURIComponent(id) + '/links',
  newsDetail: id => '/api/fire/v1/news/' + encodeURIComponent(id),
  floorMap: id => '/api/fire/v1/floors/' + encodeURIComponent(id) + '/map'
};

// 接口接入代码注册服务端验证后的消防会话提供者；此处不实现或猜测换票协议。
function setFireSessionProvider(provider) { sessionProvider = typeof provider === 'function' ? provider : null; }
function createError(message, code, key) {
  const error = new Error(message); error.code = code; error.errorKey = key || ''; return error;
}

// 本机自签名证书的图片先交给微信原生图片API读取；正式环境不进入此分支。
async function localMedia(data, origin) {
  if (!data) return data;
  const image = /(<img\b[^>]*\bsrc=")(https:\/\/127\.0\.0\.1:8766\/api\/fire\/files\/[A-Za-z0-9_-]+)(")/g;
  function nativeImage(src, label) {
    if (typeof src !== 'string' || !/^https:\/\/127\.0\.0\.1:8766\/api\/fire\/files\/[A-Za-z0-9_-]+$/.test(src)
        || !src.startsWith(origin + '/api/fire/files/')) throw createError('本机图片来源无效', 'FIRE_INVALID_DATA');
    if (typeof wx.getImageInfo !== 'function') return Promise.resolve(src);
    return new Promise((resolve, reject) => {
      wx.getImageInfo({ src, success: result => typeof result.path === 'string' && result.path
        ? resolve(result.path) : reject(createError(label + '加载失败，请重试', 'FIRE_NETWORK_ERROR')),
        fail: () => reject(createError(label + '加载失败，请重试', 'FIRE_NETWORK_ERROR')) });
    });
  }

  function nativeVideo(src) {
    if (typeof wx.downloadFile !== 'function') return Promise.reject(createError('本机视频下载能力不可用', 'FIRE_NETWORK_ERROR'));
    return new Promise((resolve, reject) => wx.downloadFile({ url: src,
      success: result => {
        if (result.statusCode !== 200 || typeof result.tempFilePath !== 'string' || !result.tempFilePath) { reject(createError('本机视频加载失败，请重试', 'FIRE_NETWORK_ERROR')); return; }
        localVideoSources.set(src, result.tempFilePath); resolve();
      }, fail: () => reject(createError('本机视频加载失败，请重试', 'FIRE_NETWORK_ERROR')) }));
  }
  async function article(value) {
    if (!value || typeof value.content !== 'string') return value;
    const videos = [...new Set([...value.content.matchAll(/<video\b[^>]*\bsrc="(https:\/\/127\.0\.0\.1:8766\/api\/fire\/files\/[A-Za-z0-9_-]+)"/g)].map(match => match[1]))];
    await Promise.all(videos.map(src => nativeVideo(src)));
    const sources = [...new Set([...value.content.matchAll(image)].map(match => match[2]))];
    const paths = await Promise.all(sources.map(src => nativeImage(src, '本机正文图片')));
    return { ...value, content: value.content.replace(image, (match, before, src, after) => before.replace(/<img\b/, '<img style="max-width:100%;height:auto;display:block"') + paths[sources.indexOf(src)] + after) };
  }
  if (typeof data.imageUrl === 'string') {
    const value = { ...data, imageUrl: await nativeImage(data.imageUrl, '本机楼层图纸') };
    localFloorImages.add(value);
    return value;
  }
  if (Array.isArray(data.items)) return { ...data, items: await Promise.all(data.items.map(article)) };
  if (data.article) return { ...data, article: await article(data.article) };
  return article(data);
}

async function requestFire(key, data, resourceId) {
  const { Config } = require('../config.js');
  // 显式启用的本机测试会话仅对开发者工具开发版生效，真机和正式版仍走可信授权。
  const localSession = typeof wx.getAccountInfoSync === 'function' && typeof wx.getDeviceInfo === 'function'
    && wx.getAccountInfoSync().miniProgram.envVersion === 'develop' && wx.getDeviceInfo().platform === 'devtools'
    ? wx.getStorageSync('fireLocalTestSession') : null;
  const localTest = localSession && localSession.origin === 'https://127.0.0.1:8766';
  const fire = localTest ? { baseURL: localSession.origin } : Config.fire;
  if (!fire || !fire.baseURL) throw createError('独立消防服务尚未配置', NOT_CONFIGURED);
  if (typeof fire.baseURL !== 'string') throw createError('消防接口配置无效', 'FIRE_INVALID_CONFIG');
  const base = fire.baseURL.replace(/\/$/, '');
  if (!/^https:\/\/[a-zA-Z0-9.-]+(?::[0-9]+)?$/.test(base)) throw createError('消防接口配置无效', 'FIRE_INVALID_CONFIG');
  if (!sessionProvider && !localTest) throw createError('独立消防授权尚未接入', NOT_CONFIGURED);
  const endpoint = typeof routes[key] === 'function' ? routes[key](resourceId) : routes[key];
  if (!endpoint) throw createError('消防内容准备中', NOT_CONFIGURED);
  const token = wx.getStorageSync('token');
  if (!token && !localTest) throw createError('请登录后查看', 401);
  const session = localTest ? localSession : await sessionProvider({ origin: base });
  if (token !== wx.getStorageSync('token')) throw createError('登录状态已变化', 401);
  if (!session || session.origin !== base || typeof session.accessToken !== 'string'
      || !session.accessToken || session.accessToken === token || /[\r\n]/.test(session.accessToken)
      || !Number.isFinite(Date.parse(session.expiresAt)) || Date.parse(session.expiresAt) <= Date.now() + 10000) {
    throw createError('消防授权已失效，请重新登录', 401);
  }
  const header = { 'content-type': 'application/json', Authorization: 'Bearer ' + session.accessToken };
  return new Promise((resolve, reject) => {
    wx.request({ url: base + endpoint, method: 'GET', timeout: 20000, header, data,
      success(res) {
        if (token !== wx.getStorageSync('token')) { reject(createError('登录状态已变化', 401)); return; }
        const body = res.data || {};
        const code = body.code === 'ERR_LOGIN' ? 401 : Number(body.code || res.statusCode);
        if (res.statusCode >= 200 && res.statusCode < 300 && code === 200 && body.data !== undefined) {
          if (!localTest) { resolve(body.data); return; }
          localMedia(body.data, base).then(value => {
            if (token !== wx.getStorageSync('token')) { reject(createError('登录状态已变化', 401)); return; }
            resolve(value);
          }, reject);
          return;
        }
        reject(createError(body.msg || '消防内容暂时无法加载', res.statusCode === 401 || res.statusCode === 403 ? res.statusCode : code, body.errorKey));
      },
      fail() { reject(createError('网络连接失败，请稍后重试', 'FIRE_NETWORK_ERROR')); }
    });
  });
}
function invalidData() { return createError('消防内容格式暂不支持', 'FIRE_INVALID_DATA'); }
function isArticle(article) { return article && typeof article.id === 'string' && article.id.length > 0 && typeof article.title === 'string' && article.title.length > 0; }
function getDailyFireNews(date) {
  return requestFire('dailyNews', { date }).then(data => {
    if (!data || typeof data.businessDate !== 'string' || (data.article !== null && !isArticle(data.article))) throw invalidData();
    return data;
  });
}
function getFireNewsList(cursor, pageSize = 10, keyword = '') {
  if (typeof keyword !== 'string' || keyword.trim().length > 80 || !Number.isSafeInteger(pageSize) || pageSize < 1 || pageSize > 50
      || (cursor != null && cursor !== 1 && (typeof cursor !== 'string' || !cursor || cursor.length > 64))) return Promise.reject(invalidData());
  keyword = keyword.trim();
  return requestFire('newsList', { pageSize, ...(typeof cursor === 'string' ? { cursor } : {}), ...(keyword ? { keyword } : {}) }).then(data => {
    if (!data || !Array.isArray(data.items) || !data.items.every(isArticle) || typeof data.hasMore !== 'boolean'
        || (data.hasMore && (typeof data.nextCursor !== 'string' || !data.nextCursor || data.nextCursor === cursor))) throw invalidData();
    return data;
  });
}
function getFireNewsDetail(id) {
  if (typeof id !== 'string' || !id || id.length > 128) return Promise.reject(invalidData());
  return requestFire('newsDetail', {}, id).then(data => {
    if (!isArticle(data) || data.id !== id || typeof data.content !== 'string') throw invalidData();
    return data;
  });
}
function getFireArticleLinks(id) {
  if (typeof id !== 'string' || !id || id.length > 128) return Promise.reject(invalidData());
  return requestFire('articleLinks', {}, id).then(data => {
    if (!data || !Array.isArray(data.notices) || !data.notices.every(item => item && typeof item.title === 'string'
        && typeof item.available === 'boolean' && (!item.available || typeof item.id === 'string' && /^[a-f0-9]{32}$/.test(item.id)))
        || (data.weather !== null && (!data.weather || typeof data.weather.source !== 'string' || typeof data.weather.reason !== 'string'
          || !Number.isFinite(Date.parse(data.weather.validFrom)) || !Number.isFinite(Date.parse(data.weather.expiresAt))))) throw invalidData();
    return data;
  });
}
function getFireFloorMap(floorId) {
  return requestFire('floorMap', { floorId }, floorId).then(data => {
    if (data === null) return null;
    if (!data || data.floorId !== floorId || typeof data.imageUrl !== 'string' || (!/^https:\/\//.test(data.imageUrl) && !localFloorImages.has(data)) || typeof data.version !== 'string') throw invalidData();
    return data;
  });
}
function getFireNotices() {
  return requestFire('notices', {}).then(data => {
    if (!data || !Array.isArray(data.items) || !data.items.every(item => isArticle(item) && typeof item.content === 'string')) throw invalidData();
    return data.items;
  });
}
function resolveFireVideoSource(src) { return localVideoSources.get(src) || src; }
module.exports = { getFireArticleLinks, getDailyFireNews, getFireNewsList, getFireNewsDetail, getFireFloorMap, getFireNotices, setFireSessionProvider, resolveFireVideoSource };
