export const deliveryLabels: Record<string, string> = {
  pending: '待通知管理员', sending: '通知处理中',
  accepted: '渠道已接受（实际送达待核实）', blocked: '已阻断', unknown: '结果未知', failed: '明确失败',
  cancelled: '已取消',
}
const reasons: Record<string, string> = {
  shuguan_notifications_not_connected: '数管管理员通知接口待接入，未发送',
  notification_identity_unavailable: '管理员身份权限暂不可核验，未发送',
  notification_recipients_invalid: '管理员接收范围或权限无效，请核查数管配置',
  notification_rejected: '通知渠道明确拒绝，请联系维护人员核查',
  notification_result_unknown: '渠道结果未知，核查前请勿重复发送',
  interrupted_send: '发送过程中断，实际结果待核查，请勿重复发送',
  alert_changed: '预警已更新或失效，旧版本任务已停止',
  weather_data_not_fresh: '天气数据陈旧或采集未成功，等待核查',
  weather_configuration_changed: '天气配置已变更，需重新采集核验',
  location_changed: '监测地点已变更，旧预警任务已停止',
  restored_requires_review: '隔离恢复演练已阻断任务，须人工复核',
}
export function deliveryReason(key: string): string { return key ? reasons[key] || '条件待核查：' + key : '—' }
