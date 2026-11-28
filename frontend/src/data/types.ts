/** 纯前端数据层的公共类型：与全栈版后端返回的结构保持一致，换回后端时页面不用改。 */

export type EntryRow = {
  id: number
  status: string
  pending: boolean
  abnormal: boolean
  [field: string]: string | number | boolean
}

export type ModuleMeta = {
  key: string
  name: string
  entity: string
  desc: string
  fields: string[]
  statuses: string[]
  actions: string[]
  actionTargets: Record<string, string>
  metrics: string[]
}

export type PageResult = {
  items: EntryRow[]
  total: number
  page: number
  size: number
}

export type ActionResult = {
  ok: boolean
  message: string
}

export type OverviewResult = {
  cards: { label: string; value: number }[]
  modules: { name: string; created: number; pending: number; abnormal: number }[]
}

export type AcceptableItem = { 编号: string; 名称: string }

export type FaultLine = {
  故障id: number
  故障设备: string
  故障现象: string
  故障等级?: string
  影响范围?: string
  紧急程度?: string
  维修内容?: string
  可验收件?: AcceptableItem[]
}

export type SubcontractList = {
  id: number
  清单号: string
  厂商: string
  授权人: string
  授权时间: string
  状态: string
  关联故障ids: number[]
  故障明细: FaultLine[]
  关联委外单ids: number[]
  备注说明?: string
}

export type SubcontractAuthorization = {
  故障id: number
  故障设备: string
  清单号: string
  厂商: string
  授权人: string
  授权时间: string
  状态: string
  可验收件: AcceptableItem[]
}

export type SubcontractReport = {
  id: number
  报告号: string
  清单号: string
  厂商: string
  关联故障ids: number[]
  实际故障: { 故障id: number; 故障设备: string; 故障现象: string }[]
  可验收件: (AcceptableItem & { 故障id: number })[]
  验收结论?: string
  修理费用?: number | string
  提交时间: string
  状态: string
  备注说明?: string
}

export type SubcontractReportDetail = {
  报告: SubcontractReport
  清单: SubcontractList | null
  授权情况: SubcontractAuthorization[]
  已验收件: (AcceptableItem & { 故障id: number })[]
  可办理验收: boolean
  不可验收原因: string[]
}

export type ExternalRepairDetail = {
  委外单: EntryRow
  关联故障ids: number[]
  委外清单: SubcontractList[]
  交回报告: SubcontractReportDetail[]
  可验收报告: string[]
}
