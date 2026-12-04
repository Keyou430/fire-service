const { Config } = require('../../../config.js');
const { getDailyFireNews, getFireNotices, initializeFireDevicePreview } = require('../../../utils/fireApi.js');
const { FIRE_FLOORS, buildFirePath, buildFireLoginPath } = require('../../../utils/fireNavigation.js');
const { getFireBusinessDate, decorateFireCaseHtml, getFireErrorState, buildDailyFireCard, buildFireStateCard, splitFireArticle } = require('../../../utils/fireDisplay.js');

Page({
  data: {
    floors: FIRE_FLOORS,
    contentTitle: '', contentLookupMessage: '',
    notices: [], noticesStatus: 'pending', noticesMessage: '日常消防注意事项准备中',
    status: 'loading',
    message: '',
    news: buildFireStateCard({ code: 'FIRE_NOT_CONFIGURED' })
  },
  onLoad(options = {}) {
    if ((options.firePreviewOrigin !== undefined || options.firePreviewCode !== undefined)
        && typeof initializeFireDevicePreview === 'function') initializeFireDevicePreview(options);
  },
  onShow() { this.loadDailyNews(); this.loadNotices(); },
  onHide() { if (this._noticesTimer) clearTimeout(this._noticesTimer); this._requestVersion = (this._requestVersion || 0) + 1; this._noticesVersion = (this._noticesVersion || 0) + 1; },
  onUnload() { if (this._noticesTimer) clearTimeout(this._noticesTimer); this._requestVersion = (this._requestVersion || 0) + 1; this._noticesVersion = (this._noticesVersion || 0) + 1; },
  async loadDailyNews() {
    const version = (this._requestVersion || 0) + 1;
    this._requestVersion = version;
    const token = wx.getStorageSync('token');
    this.setData({ status: 'loading', message: '', news: buildFireStateCard({ code: 'FIRE_NOT_CONFIGURED' }) });
    try {
      const data = await getDailyFireNews(getFireBusinessDate());
      if (version !== this._requestVersion || token !== wx.getStorageSync('token')) return;
      this.setData({ status: 'ready', news: buildDailyFireCard(data) });
    } catch (error) {
      if (version !== this._requestVersion || token !== wx.getStorageSync('token')) return;
      this.setData({ ...getFireErrorState(error), news: buildFireStateCard(error) });
    }
  },
  async loadNotices() {
    if (this._noticesTimer) clearTimeout(this._noticesTimer);
    const version = (this._noticesVersion || 0) + 1;
    this._noticesVersion = version;
    const token = wx.getStorageSync('token');
    this.setData({ notices: [], noticesStatus: 'loading', noticesMessage: '正在加载日常消防注意事项' });
    try {
      const items = await getFireNotices();
      if (version !== this._noticesVersion || token !== wx.getStorageSync('token')) return;
      this.setData({ notices: items.map(item => ({ ...item, hasVideo: /<video\b/i.test(item.content), content: decorateFireCaseHtml(splitFireArticle(item.content).filter(block => block.type === 'html').map(block => block.html).join(''), !!(Config.fire && Config.fire.baseURL)) })), noticesStatus: items.length ? 'ready' : 'empty', noticesMessage: '暂无已发布日常宣导' });
      const times = items.map(item => Date.parse(item.mediaExpiresAt)).filter(Number.isFinite);
      const delay = Math.min(...times) - Date.now() - 10000;
      if (Number.isFinite(delay) && delay > 0) this._noticesTimer = setTimeout(() => this.loadNotices(), Math.min(delay, 2147483647));
    } catch (error) {
      if (version !== this._noticesVersion || token !== wx.getStorageSync('token')) return;
      const state = getFireErrorState(error);
      this.setData({ notices: [], noticesStatus: state.status, noticesMessage: state.message });
    }
  },
  openNews() {
    const id = this.data.news.articleId;
    wx.navigateTo({ url: id ? buildFirePath('fireNewsDetail', id) : '/packageFire/pages/newsList/newsList' });
  },
  updateContentTitle(event) { this.setData({ contentTitle: event.detail.value, contentLookupMessage: '' }); },
  queryContent() {
    const title = this.data.contentTitle.trim();
    if (!title || title.length > 80) {
      this.setData({ contentLookupMessage: '请输入资讯标题或标题关键词（最多80字）' });
      return;
    }
    this.setData({ contentLookupMessage: '' });
    wx.navigateTo({ url: buildFirePath('fireNewsList', title) });
  },
  openNotice(event) { wx.navigateTo({ url: buildFirePath('fireNewsDetail', event.currentTarget.dataset.id) }); },
  openNewsList() { wx.navigateTo({ url: '/packageFire/pages/newsList/newsList' }); },
  openFloor(event) { wx.navigateTo({ url: buildFirePath('fireFloorMap', event.currentTarget.dataset.id) }); },
  login() { wx.navigateTo({ url: buildFireLoginPath('fireHome') }); }
});
