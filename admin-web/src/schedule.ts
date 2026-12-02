export function minuteInShanghai(value: string): string {
  if (!/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$/.test(value)) throw new Error('请选择完整的北京时间，精确到分钟')
  const instant = new Date(value + ':00+08:00')
  if (!Number.isFinite(instant.getTime()) || instant.getTime() <= Date.now()) throw new Error('预约时间必须晚于当前时间')
  // Round-trip catches impossible dates that Date normalizes silently.
  const normalized = new Date(instant.getTime() + 8 * 3600_000).toISOString().slice(0, 16)
  if (normalized !== value) throw new Error('预约日期无效')
  return value + ':00+08:00'
}

export function localMinute(value: string): string {
  return new Date(new Date(value).getTime() + 8 * 3600_000).toISOString().slice(0, 16)
}

const dateFormatter = new Intl.DateTimeFormat('zh-CN', { timeZone: 'Asia/Shanghai', dateStyle: 'medium', timeStyle: 'short' })
export function dateText(value: string | null | undefined): string {
  return value ? dateFormatter.format(new Date(value)) : '—'
}

export function editorImages(html: string): string {
  return html.replace(/src="\/api\/fire\/media\/([a-f0-9]{32})"/g, 'src="/api/fire/admin/v1/article-media/$1"')
}
