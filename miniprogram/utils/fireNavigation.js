const FIRE_HOME_PATH = '/packageFire/pages/home/home';
const FIRE_FLOORS = [
  { id: '28F', name: '28楼', description: '消防设施与逃生路线' },
  { id: '7F', name: '7楼', description: '消防设施与逃生路线' },
  { id: '6F_STORAGE', name: '6楼杂物室', description: '消防设施与逃生路线' }
];

function decodeFireParam(value) {
  if (typeof value !== 'string') return '';
  try { return decodeURIComponent(value).trim(); } catch (error) { return value.trim(); }
}

function buildFirePath(target, value) {
  if (target === 'fireNewsList') {
    const keyword = typeof value === 'string' ? value.trim() : '';
    return '/packageFire/pages/newsList/newsList' + (keyword ? '?keyword=' + encodeURIComponent(keyword) : '');
  }
  if (target === 'fireNewsDetail' && typeof value === 'string' && value.trim()) {
    return '/packageFire/pages/newsDetail/newsDetail?id=' + encodeURIComponent(value.trim());
  }
  if (target === 'fireFloorMap' && FIRE_FLOORS.some(floor => floor.id === value)) {
    return '/packageFire/pages/floorMap/floorMap?floorId=' + encodeURIComponent(value);
  }
  return FIRE_HOME_PATH;
}

function buildFireLoginPath(target = 'fireHome', value = '') {
  const path = buildFirePath(target, value);
  if (path === FIRE_HOME_PATH) return '/pages/login/login?redirect=fireHome';
  if (target === 'fireNewsList') {
    const keyword = typeof value === 'string' ? value.trim() : '';
    return '/pages/login/login?redirect=fireNewsList' + (keyword ? '&keyword=' + encodeURIComponent(keyword) : '');
  }
  const key = target === 'fireNewsDetail' ? 'articleId' : 'floorId';
  return '/pages/login/login?redirect=' + target + '&' + key + '=' + encodeURIComponent(value.trim());
}

function isFireTarget(target) {
  return ['fireHome', 'fireNewsList', 'fireNewsDetail', 'fireFloorMap'].includes(target);
}

function goFireHome() {
  const pages = getCurrentPages();
  for (let index = pages.length - 2; index >= 0; index -= 1) {
    if ('/' + pages[index].route === FIRE_HOME_PATH) {
      wx.navigateBack({ delta: pages.length - 1 - index, fail: () => wx.redirectTo({ url: FIRE_HOME_PATH }) });
      return;
    }
  }
  wx.redirectTo({ url: FIRE_HOME_PATH });
}

module.exports = { FIRE_HOME_PATH, FIRE_FLOORS, buildFirePath, buildFireLoginPath, isFireTarget, goFireHome, decodeFireParam };
