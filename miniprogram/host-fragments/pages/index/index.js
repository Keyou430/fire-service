// 宿主首页消防逻辑片段，不是可独立发布的完整首页。合并时保留宿主已有方法。
const { getDailyFireNews } = require('../../utils/fireApi.js');
const { FIRE_HOME_PATH } = require('../../utils/fireNavigation.js');
const { getFireBusinessDate, buildDailyFireCard, buildFireStateCard } = require('../../utils/fireDisplay.js');

Page({
  data: { fireCard: buildFireStateCard({ code: 'FIRE_NOT_CONFIGURED' }) },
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
