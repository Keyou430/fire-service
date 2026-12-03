const { getFireNewsList, initializeFireDevicePreview } = require('../../../utils/fireApi.js');
const { goFireHome, buildFirePath, buildFireLoginPath, decodeFireParam } = require('../../../utils/fireNavigation.js');
const { getFireErrorState, formatFireDate } = require('../../../utils/fireDisplay.js');

Page({
  data: { keyword: '', queryKeyword: '', items: [], status: 'loading', message: '', loading: false, hasMore: false, nextPage: 1, nextCursor: null, loadMoreError: '' },
  onLoad(options = {}) {
    if ((options.firePreviewOrigin !== undefined || options.firePreviewCode !== undefined)
        && typeof initializeFireDevicePreview === 'function') initializeFireDevicePreview(options);
    const keyword = decodeFireParam(options.keyword).slice(0, 80);
    this.setData({ keyword, queryKeyword: keyword });
  },
  onShow() { this.reloadNews(); },
  updateKeyword(event) { this.setData({ keyword: event.detail.value }); },
  searchNews() { this.setData({ queryKeyword: this.data.keyword.trim() }); return this.reloadNews(); },
  showAllNews() { this.setData({ keyword: '', queryKeyword: '' }); return this.reloadNews(); },
  onHide() { this._requestVersion = (this._requestVersion || 0) + 1; },
  onUnload() { this._requestVersion = (this._requestVersion || 0) + 1; },
  onReachBottom() { this.loadMore(); },
  reloadNews() { return this.loadNews(true); },
  loadMore() {
    if (this.data.hasMore && !this.data.loading) return this.loadNews(false);
  },
  async loadNews(reset) {
    if (this.data.loading && !reset) return;
    const version = reset ? (this._requestVersion || 0) + 1 : this._requestVersion;
    this._requestVersion = version;
    const token = wx.getStorageSync('token');
    const page = reset ? 1 : this.data.nextCursor || this.data.nextPage;
    this.setData(reset
      ? { items: [], status: 'loading', message: '', loading: true, hasMore: false, nextPage: 1, nextCursor: null, loadMoreError: '' }
      : { loading: true, loadMoreError: '' });
    try {
      const data = await getFireNewsList(page, 10, this.data.queryKeyword);
      if (version !== this._requestVersion || token !== wx.getStorageSync('token')) return;
      const items = reset ? [] : this.data.items.slice();
      const ids = new Set(items.map(item => item.id));
      data.items.forEach(item => {
        if (!ids.has(item.id)) {
          items.push({ ...item, date: formatFireDate(item.publishedAt) });
          ids.add(item.id);
        }
      });
      this.setData({ items, status: items.length ? 'ready' : 'empty', loading: false,
        hasMore: data.hasMore && data.items.length > 0, nextCursor: data.nextCursor || null, nextPage: reset ? 2 : this.data.nextPage + 1 });
    } catch (error) {
      if (version !== this._requestVersion || token !== wx.getStorageSync('token')) return;
      if (!reset && error.errorKey === 'cursor_expired') return this.loadNews(true);
      const state = getFireErrorState(error);
      if (!reset && state.status === 'error') {
        this.setData({ loading: false, loadMoreError: state.message });
        return;
      }
      this.setData({ ...state, items: [], loading: false, hasMore: false });
    }
  },
  openArticle(event) { wx.navigateTo({ url: buildFirePath('fireNewsDetail', event.currentTarget.dataset.id) }); },
  login() { wx.navigateTo({ url: buildFireLoginPath('fireNewsList', this.data.queryKeyword) }); },
  goHome() { goFireHome(); }
});
