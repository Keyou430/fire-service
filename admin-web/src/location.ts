export interface LocatedPosition {
  latitude: number
  longitude: number
  accuracy: number
  locatedAt: string
}

export function locateBuilding(): Promise<LocatedPosition> {
  return new Promise((resolve, reject) => {
    if (!window.isSecureContext) return reject(new Error('浏览器定位需要HTTPS，请改用手动WGS84坐标'))
    if (!navigator.geolocation) return reject(new Error('当前浏览器不支持定位，请手动设置监测地点'))
    navigator.geolocation.getCurrentPosition(position => {
      resolve({ latitude: Number(position.coords.latitude.toFixed(6)), longitude: Number(position.coords.longitude.toFixed(6)),
        accuracy: position.coords.accuracy, locatedAt: new Date(position.timestamp).toISOString() })
    }, error => {
      const messages: Record<number, string> = { 1: '定位授权已拒绝，可手动设置；已保存的监测地点不受影响',
        2: '暂时无法取得定位，可重试或手动设置；已保存地点保留', 3: '定位超时，可重试或手动设置；已保存地点保留' }
      reject(new Error(messages[error.code] || '定位失败，已保存地点保留'))
    }, { enableHighAccuracy: true, timeout: 10000, maximumAge: 0 })
  })
}
