// 宿主登录页消防回跳片段；应放入原登录成功流程，绝不替换原登录实现。
const { buildFirePath, isFireTarget, decodeFireParam } = require('../../utils/fireNavigation.js');

Page({
  data: { redirect: '', fireArticleId: '', fireKeyword: '', fireFloorId: '' },
  onLoad(options) {
    if (options.redirect) {
      this.setData({ redirect: options.redirect, fireArticleId: decodeFireParam(options.articleId),
        fireKeyword: decodeFireParam(options.keyword), fireFloorId: options.floorId || '' });
    }
  },
  finishLogin() {
    if (isFireTarget(this.data.redirect)) {
      const value = this.data.redirect === 'fireNewsList' ? this.data.fireKeyword : this.data.redirect === 'fireNewsDetail' ? this.data.fireArticleId : this.data.fireFloorId;
      const url = buildFirePath(this.data.redirect, value);
      const pages = getCurrentPages();
      const previous = pages.length > 1 ? pages[pages.length - 2] : null;
      const options = previous && previous.options || {};
      const previousValue = this.data.redirect === 'fireNewsList' ? options.keyword : this.data.redirect === 'fireNewsDetail' ? options.id : options.floorId;
      if (previous && '/' + previous.route === url.split('?')[0]
          && buildFirePath(this.data.redirect, previousValue) === url) {
        wx.navigateBack({ delta: 1, fail: () => wx.redirectTo({ url }) });
      } else {
        wx.redirectTo({ url });
      }
      return;
    }
    // 非消防目标继续执行宿主已有登录后导航。
  }
});
