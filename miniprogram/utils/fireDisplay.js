function getFireBusinessDate(now = Date.now()) {
  return new Date(now + 8 * 60 * 60 * 1000).toISOString().slice(0, 10);
}

function formatFireDate(value) {
  if (!value) return '';
  const timestamp = Date.parse(value);
  return Number.isNaN(timestamp) ? '' : getFireBusinessDate(timestamp);
}

function getFireErrorState(error) {
  const code = error && error.code;
  if (error && error.errorKey === 'employee_reader_unconfigured') {
    return { status: 'error', message: '消防员工授权服务尚未配置，请联系维护人员完成配置。' };
  }
  if (error && error.errorKey === 'employee_unmapped') {
    return { status: 'forbidden', message: '当前员工尚未关联消防账号和单位，请联系管理人员。' };
  }
  if (code === 'FIRE_NOT_CONFIGURED') {
    const messages = {
      fire_origin_missing: '小程序尚未配置消防服务地址，请联系维护人员。',
      fire_provider_missing: '小程序尚未接入消防员工授权，请联系维护人员。'
    };
    return { status: 'pending', message: messages[error.errorKey] || '小程序的消防服务尚未接入，请联系维护人员。' };
  }
  if (code === 'FIRE_PREVIEW_AUTH_REQUIRED') {
    return { status: 'preview', message: '本次预览授权无效、已使用或已到期。请让开发人员重新生成二维码，再用当前微信账号扫码；微信登录不能恢复预览授权。' };
  }
  if (Number(code) === 401) {
    return { status: 'login', message: '请使用本单位内部账号登录后查看' };
  }
  if (Number(code) === 403) {
    return { status: 'forbidden', message: '当前账号暂无查看权限，请联系管理人员' };
  }
  if (Number(code) === 404) {
    return { status: 'missing', message: '内容不存在或已撤回，请返回专区查看其他内容' };
  }
  return { status: 'error', message: '暂时无法加载内容，请稍后重试' };
}

function buildDailyFireCard(data) {
  const article = data && data.article;
  if (!article) {
    return { label: '每日消防资讯', title: '暂无已发布资讯', summary: '进入专区查看消防资讯与楼层图纸入口', date: '', articleId: '' };
  }
  const date = formatFireDate(article.publishedAt);
  const displayDate = article.displayDate || date;
  return {
    label: displayDate === data.businessDate ? '今日消防资讯' : '最新消防资讯',
    title: article.title,
    summary: article.summary || '',
    date,
    articleId: article.id
  };
}

function buildFireStateCard(error) {
  const state = getFireErrorState(error);
  if (error && ['employee_reader_unconfigured', 'employee_unmapped'].includes(error.errorKey)) {
    return { label: '每日消防资讯', title: error.errorKey === 'employee_reader_unconfigured' ? '消防员工授权尚未配置' : '员工尚未关联消防账号',
      summary: state.message, date: '', articleId: '' };
  }
  const titles = {
    pending: '消防服务尚未接入',
    login: '登录后查看消防资讯',
    preview: '需要重新扫码预览',
    forbidden: '暂无资讯查看权限',
    missing: '资讯暂不可用',
    error: '资讯暂时无法加载'
  };
  return { label: '每日消防资讯', title: titles[state.status], summary: state.status === 'pending' ? state.message : '点击进入消防专区', date: '', articleId: '' };
}

// Display-only enhancement for this service's canonical HTML, never a sanitizer.
// External and unsupported input stays unchanged; this does not repair arbitrary HTML.
const fireCaseStyles = {
  h2: 'display:block;margin:28px 0 12px;padding-left:10px;border-left:3px solid #A63D2F;font-size:17px;line-height:1.5;font-weight:600;color:#273448;',
  h3: 'display:block;margin:20px 0 8px;font-size:15px;line-height:1.6;font-weight:600;color:#273448;',
  blockquote: 'display:block;margin:12px 0;padding:10px 14px;background:#FBF1E4;border-left:3px solid #9A5714;',
  ol: 'margin:8px 0 8px 22px;padding:0;', ul: 'margin:8px 0 8px 22px;padding:0;', li: 'margin:6px 0;line-height:1.9;',
};
function decorateFireCaseHtml(html, controlled = false) {
  if (!controlled || typeof html !== 'string' || !html) return html;
  const allowed = new Set(['p', 'br', 'h2', 'h3', 'strong', 'b', 'em', 'i', 'ul', 'ol', 'li', 'blockquote', 'a', 'img']);
  const balance = { h2: 0, h3: 0, blockquote: 0, ol: 0, ul: 0, li: 0 };
  let unsupported = false;
  const tagPattern = /<(?:[^<>"']|"[^"]*"|'[^']*')*>/g;
  if (/[<>]/.test(html.replace(tagPattern, ''))) return html;
  const result = html.replace(tagPattern, tag => {
    const name = /^<\/?([a-z][a-z0-9]*)\b/i.exec(tag);
    if (!name || !allowed.has(name[1].toLowerCase())) { unsupported = true; return tag; }
    const lower = name[1].toLowerCase();
    if (!fireCaseStyles[lower]) return tag;
    const closing = tag.startsWith('</');
    balance[lower] += closing ? -1 : 1;
    if (balance[lower] < 0) unsupported = true;
    if (closing) return tag;
    if (tag.toLowerCase() !== '<' + lower + '>') { unsupported = true; return tag; }
    return '<' + name[1] + ' style="' + fireCaseStyles[lower] + '">';
  });
  return unsupported || Object.values(balance).some(value => value !== 0) ? html : result;
}

function splitFireArticle(html) {
  if (typeof html !== 'string' || !html) return [];
  const result = [], pattern = /<video\b([^>]*)>[\s\S]*?<\/video\s*>/gi;
  let offset = 0, match;
  function addHtml(value) { if (value.trim()) result.push({ type: 'html', html: value, key: 'block-' + result.length }); }
  while ((match = pattern.exec(html))) {
    addHtml(html.slice(offset, match.index));
    const source = /\bsrc\s*=\s*"([^"]+)"/i.exec(match[1]);
    const trustedVideo = source && (/^https:\/\/[a-zA-Z0-9.-]+(?::[0-9]+)?\/api\/fire\/files\/[A-Za-z0-9_-]+$/.test(source[1])
      || (/^http:\/\//.test(source[1]) && require('./fireApi.js').resolveFireVideoSource(source[1]) !== source[1]));
    if (trustedVideo) result.push({ type: 'video', src: source[1], key: 'block-' + result.length, failed: false });
    else addHtml('<p>视频暂不可用，请刷新正文后重试。</p>');
    offset = pattern.lastIndex;
  }
  addHtml(html.slice(offset));
  return result;
}

module.exports = { decorateFireCaseHtml, getFireBusinessDate, formatFireDate, getFireErrorState, buildDailyFireCard, buildFireStateCard, splitFireArticle };
