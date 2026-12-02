const { Config } = require('../../../config.js');
const { getFireNewsDetail, getFireArticleLinks, resolveFireVideoSource } = require('../../../utils/fireApi.js');
const { goFireHome, buildFirePath, buildFireLoginPath, decodeFireParam } = require('../../../utils/fireNavigation.js');
const { decorateFireCaseHtml, getFireErrorState, formatFireDate, splitFireArticle } = require('../../../utils/fireDisplay.js');

Page({
  data: { id: '', article: null, blocks: [], date: '', status: 'loading', message: '', links: null, linksError: '', linksLoading: false },
  onLoad(options = {}) { this.setData({ id: decodeFireParam(options.id) }); },
  onShow() { this._pageVisible = true; this.loadArticle(); },
  onHide() {
    this._pageVisible = false;
    if (this._mediaTimer) clearTimeout(this._mediaTimer);
    this._requestVersion = (this._requestVersion || 0) + 1;
    this._playingVideos?.clear();
    if (typeof wx.createVideoContext === 'function') this.data.blocks.forEach((block, index) => { if (block.type === 'video') wx.createVideoContext('fire-video-' + index, this).pause(); });
  },
  onUnload() { this.onHide(); },
  async loadArticle() {
    this._playingVideos = new Set();
    if (this._mediaTimer) clearTimeout(this._mediaTimer);
    const version = (this._requestVersion || 0) + 1;
    this._requestVersion = version;
    if (!this.data.id) {
      this.setData({ status: 'missing', message: '未找到该篇资讯，请返回专区选择内容', article: null });
      return;
    }
    const token = wx.getStorageSync('token');
    this.setData({ status: 'loading', message: '', article: null, blocks: [], date: '', links: null, linksError: '', linksLoading: true });
    try {
      const article = await getFireNewsDetail(this.data.id);
      if (version !== this._requestVersion || token !== wx.getStorageSync('token')) return;
      const controlled = !!(Config.fire && Config.fire.baseURL);
      const blocks = splitFireArticle(article.content).map(block => block.type === 'html'
        ? { ...block, html: decorateFireCaseHtml(block.html, controlled) }
        : { ...block, src: typeof resolveFireVideoSource === 'function' ? resolveFireVideoSource(block.src) : block.src });
      this.setData({ status: 'ready', article: { ...article, content: decorateFireCaseHtml(article.content, controlled) }, blocks, date: formatFireDate(article.publishedAt) });
      if (typeof getFireArticleLinks === 'function') this.loadLinks(version, token);
      else this.setData({ linksLoading: false });
      const delay = Date.parse(article.mediaExpiresAt) - Date.now() - 10000;
      if (Number.isFinite(delay) && delay > 0) this._mediaTimer = setTimeout(() => { if (!this._playingVideos?.size) this.loadArticle(); }, Math.min(delay, 2147483647));
    } catch (error) {
      if (version !== this._requestVersion || token !== wx.getStorageSync('token')) return;
      this.setData(getFireErrorState(error));
    }
  },
  async loadLinks(version, token) {
    try {
      const links = await getFireArticleLinks(this.data.id);
      if (version !== this._requestVersion || token !== wx.getStorageSync('token')) return;
      this.setData({ links: { ...links, weather: links.weather ? { ...links.weather,
        validFromText: formatFireDate(links.weather.validFrom), expiresAtText: formatFireDate(links.weather.expiresAt),
        capturedAtText: formatFireDate(links.weather.capturedAt) } : null }, linksLoading: false });
    } catch (error) {
      if (version !== this._requestVersion || token !== wx.getStorageSync('token')) return;
      this.setData({ links: null, linksLoading: false, linksError: '来源与关联信息暂不可核验，不代表当前无预警；请稍后刷新。' });
    }
  },
  openNotice(event) {
    const id = event.currentTarget.dataset.id;
    if (this.data.links?.notices.some(item => item.available && item.id === id)) wx.navigateTo({ url: buildFirePath('fireNewsDetail', id) });
  },
  videoPlay(event) { this._playingVideos ??= new Set(); this._playingVideos.add(event.currentTarget.dataset.key); },
  videoPause(event) {
    this._playingVideos?.delete(event.currentTarget.dataset.key);
    if (this._pageVisible !== false && !this._playingVideos?.size && Date.parse(this.data.article?.mediaExpiresAt) <= Date.now() + 10000) this.loadArticle();
  },
  videoError(event) {
    const key = event.currentTarget.dataset.key;
    this._playingVideos?.delete(key);
    this.setData({ blocks: this.data.blocks.map(block => block.key === key ? { ...block, failed: true } : block) });
  },
  copyOriginalLink() {
    const link = this.data.status === 'ready' && this.data.article && this.data.article.linkUrl;
    if (typeof link === 'string' && /^https?:\/\/[^\s]+$/i.test(link)) wx.setClipboardData({ data: link });
  },
  login() { wx.navigateTo({ url: buildFireLoginPath('fireNewsDetail', this.data.id) }); },
  goHome() { goFireHome(); }
});
