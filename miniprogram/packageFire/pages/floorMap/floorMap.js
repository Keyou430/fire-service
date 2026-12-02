const { getFireFloorMap } = require('../../../utils/fireApi.js');
const { goFireHome, FIRE_FLOORS, buildFireLoginPath } = require('../../../utils/fireNavigation.js');
const { getFireErrorState, formatFireDate } = require('../../../utils/fireDisplay.js');

Page({
  data: { floors: FIRE_FLOORS, floorId: '', floorName: '', map: null, verifiedDate: '', status: 'loading', message: '', imageFailed: false },
  onLoad(options = {}) {
    const floor = options.floorId ? FIRE_FLOORS.find(item => item.id === options.floorId) : FIRE_FLOORS[0];
    this.setData({ floorId: floor ? floor.id : '', floorName: floor ? floor.name : '' });
  },
  onShow() { this.loadMap(); },
  onHide() { if (this._mediaTimer) clearTimeout(this._mediaTimer); this._requestVersion = (this._requestVersion || 0) + 1; },
  onUnload() { if (this._mediaTimer) clearTimeout(this._mediaTimer); this._requestVersion = (this._requestVersion || 0) + 1; },
  selectFloor(event) {
    const floor = FIRE_FLOORS.find(item => item.id === event.currentTarget.dataset.id);
    if (!floor || floor.id === this.data.floorId) return;
    this._requestVersion = (this._requestVersion || 0) + 1;
    this.setData({ floorId: floor.id, floorName: floor.name, map: null, status: 'loading' }, () => this.loadMap());
  },
  async loadMap() {
    if (this._mediaTimer) clearTimeout(this._mediaTimer);
    const version = (this._requestVersion || 0) + 1;
    this._requestVersion = version;
    if (!this.data.floorId) {
      this.setData({ status: 'missing', message: '场所参数无效，请重新选择场所', map: null });
      return;
    }
    const token = wx.getStorageSync('token');
    this.setData({ status: 'loading', message: '', map: null, verifiedDate: '', imageFailed: false });
    try {
      const map = await getFireFloorMap(this.data.floorId);
      if (version !== this._requestVersion || token !== wx.getStorageSync('token')) return;
      this.setData({ status: map ? 'ready' : 'empty', map,
        verifiedDate: map ? formatFireDate(map.verifiedAt) : '',
        message: map ? '' : '该场所暂无已核对并发布的图纸' });
      const delay = map ? Date.parse(map.expiresAt) - Date.now() - 10000 : NaN;
      if (Number.isFinite(delay) && delay > 0) this._mediaTimer = setTimeout(() => this.loadMap(), Math.min(delay, 2147483647));
    } catch (error) {
      if (version !== this._requestVersion || token !== wx.getStorageSync('token')) return;
      this.setData(getFireErrorState(error));
    }
  },
  handleImageError(event) {
    if (!this.data.map || event.currentTarget.dataset.url !== this.data.map.imageUrl) return;
    if (Date.parse(this.data.map.expiresAt) <= Date.now() && this._lastExpiredUrl !== this.data.map.imageUrl) {
      this._lastExpiredUrl = this.data.map.imageUrl; this.loadMap(); return;
    }
    this.setData({ imageFailed: true });
  },
  async previewMap() {
    if (this.data.map && Date.parse(this.data.map.expiresAt) <= Date.now()) await this.loadMap();
    if (!this.data.map || this.data.imageFailed || this.data.status !== 'ready') return;
    wx.previewImage({
      current: this.data.map.imageUrl,
      urls: [this.data.map.imageUrl],
      fail() { wx.showToast({ title: '图纸暂时无法预览，请刷新后重试', icon: 'none' }); }
    });
  },
  login() { wx.navigateTo({ url: buildFireLoginPath('fireFloorMap', this.data.floorId) }); },
  goHome() { goFireHome(); }
});
