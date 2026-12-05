// 宿主首页消防逻辑片段，不是可独立发布的完整首页。合并时保留宿主已有方法。
const { getDailyFireNews } = require('../../utils/fireApi.js');
const { FIRE_HOME_PATH } = require('../../utils/fireNavigation.js');
const { getFireBusinessDate, buildDailyFireCard, buildFireStateCard } = require('../../utils/fireDisplay.js');

Page({
  data: { fireCard: { label: '每日消防资讯', title: '正在加载消防资讯', summary: '', date: '', articleId: '' } },
  // 宿主已有 onShow 时，将这一行并入原方法，保留其他业务的刷新逻辑。
  onShow() { return this.loadFireCard(); },
  async loadFireCard() {
    const version = (this._fireRequestVersion || 0) + 1;
    this._fireRequestVersion = version;
    const token = wx.getStorageSync('token');
    this.setData({ fireCard: { label: '每日消防资讯', title: '正在加载消防资讯',
      summary: '点击进入消防专区', date: '', articleId: '' } });
    try {
      const data = await getDailyFireNews(getFireBusinessDate());
      if (version !== this._fireRequestVersion || token !== wx.getStorageSync('token')) return;
      this.setData({ fireCard: buildDailyFireCard(data) });
    } catch (error) {
      if (version !== this._fireRequestVersion || token !== wx.getStorageSync('token')) return;
      this.setData({ fireCard: buildFireStateCard(error) });
    }
  },
  onHide() {
    this._fireRequestVersion = (this._fireRequestVersion || 0) + 1;
  },
  onUnload() {
    this._fireRequestVersion = (this._fireRequestVersion || 0) + 1;
  },
  openFireHome() {
    wx.navigateTo({ url: FIRE_HOME_PATH });
  }
});
