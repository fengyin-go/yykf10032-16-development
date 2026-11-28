import { request } from './client'
import { moduleMeta } from '@/data/modules'
import type {
  ActionResult,
  EntryRow,
  ExternalRepairDetail,
  OverviewResult,
  PageResult,
  SubcontractList,
  SubcontractReport,
  SubcontractReportDetail,
} from '@/data/types'

export { moduleMeta }

export async function listEntries(
  key: string,
  filters: Record<string, string> = {},
): Promise<PageResult> {
  const query = new URLSearchParams(filters).toString()
  const response = await request(`/api/${key}?${query}`)
  if (!response.ok) throw new Error('业务数据读取失败')
  return await response.json()
}

export async function createEntry(
  key: string,
  values: Record<string, string>,
): Promise<ActionResult> {
  const response = await request(`/api/${key}`, {
    method: 'POST',
    body: JSON.stringify({ values }),
  })
  return await response.json()
}

export async function runAction(
  key: string,
  id: number,
  action: string,
): Promise<ActionResult> {
  const response = await request(`/api/${key}/${id}/actions`, {
    method: 'POST',
    body: JSON.stringify({ action }),
  })
  return await response.json()
}

export async function downloadEntries(
  key: string,
  filters: Record<string, string> = {},
): Promise<void> {
  const query = new URLSearchParams(filters).toString()
  const response = await request(`/api/${key}/export?${query}`)
  if (!response.ok) throw new Error('业务数据导出失败')
  const url = URL.createObjectURL(await response.blob())
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = `${key}.csv`
  document.body.appendChild(anchor)
  anchor.click()
  document.body.removeChild(anchor)
  URL.revokeObjectURL(url)
}

export async function loadOverview(): Promise<OverviewResult> {
  const response = await request('/api/overview')
  if (!response.ok) throw new Error('运营概览读取失败')
  return await response.json()
}

/* ================= 委外清单 / 交回报告 ================= */

async function postJson<T>(path: string, body: Record<string, unknown>): Promise<T> {
  const response = await request(path, { method: 'POST', body: JSON.stringify(body) })
  return (await response.json()) as T
}

export async function authorizeSubcontract(
  vendor: string,
  faultIds: number[],
  repairItems?: Record<number, string[]>,
  externalRepairId?: number,
): Promise<ActionResult & { entry?: SubcontractList | null }> {
  return postJson('/api/subcontract/authorize', {
    vendor,
    fault_ids: faultIds,
    repair_items: repairItems,
    external_repair_id: externalRepairId,
  })
}

export async function listSubcontracts(params: Record<string, string> = {}): Promise<SubcontractList[]> {
  const query = new URLSearchParams(params).toString()
  const response = await request(`/api/subcontract/lists?${query}`)
  if (!response.ok) throw new Error('委外清单读取失败')
  return await response.json()
}

export async function getSubcontractList(listNo: string): Promise<SubcontractList> {
  const response = await request(`/api/subcontract/lists/${encodeURIComponent(listNo)}`)
  if (!response.ok) throw new Error('委外清单读取失败')
  return await response.json()
}

export async function downloadSubcontractList(listNo: string, vendor: string): Promise<void> {
  const query = new URLSearchParams({ vendor }).toString()
  const response = await request(`/api/subcontract/lists/${encodeURIComponent(listNo)}/export?${query}`)
  if (!response.ok) {
    const payload = await response.json().catch(() => null)
    throw new Error(payload?.detail ?? '委外清单下载失败')
  }
  const url = URL.createObjectURL(await response.blob())
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = `委外清单-${listNo}.csv`
  document.body.appendChild(anchor)
  anchor.click()
  document.body.removeChild(anchor)
  URL.revokeObjectURL(url)
}

export async function reassignSubcontractList(listNo: string, vendor: string): Promise<ActionResult> {
  return postJson(`/api/subcontract/lists/${encodeURIComponent(listNo)}/reassign`, { vendor })
}

export async function submitSubcontractReport(payload: {
  list_no: string
  vendor: string
  fault_ids: number[]
  items?: Record<number, string[]>
  conclusion?: string
  cost?: number | string
}): Promise<ActionResult & { entry?: SubcontractReport | null }> {
  return postJson('/api/subcontract/reports', payload as unknown as Record<string, unknown>)
}

export async function listSubcontractReports(params: Record<string, string> = {}): Promise<SubcontractReport[]> {
  const query = new URLSearchParams(params).toString()
  const response = await request(`/api/subcontract/reports?${query}`)
  if (!response.ok) throw new Error('交回报告读取失败')
  return await response.json()
}

export async function getSubcontractReport(reportNo: string): Promise<SubcontractReportDetail> {
  const response = await request(`/api/subcontract/reports/${encodeURIComponent(reportNo)}`)
  if (!response.ok) throw new Error('交回报告读取失败')
  return await response.json()
}

export async function acceptSubcontractReport(reportNo: string, items?: Record<number, string[]>): Promise<ActionResult> {
  return postJson(`/api/subcontract/reports/${encodeURIComponent(reportNo)}/accept`, { items })
}

export async function rejectSubcontractReport(reportNo: string, reason: string): Promise<ActionResult> {
  return postJson(`/api/subcontract/reports/${encodeURIComponent(reportNo)}/reject`, { reason })
}

export async function settleSubcontractReport(reportNo: string): Promise<ActionResult> {
  return postJson(`/api/subcontract/reports/${encodeURIComponent(reportNo)}/settle`, {})
}

export async function getExternalRepairDetail(entryId: number): Promise<ExternalRepairDetail> {
  const response = await request(`/api/subcontract/external-repairs/${entryId}`)
  if (!response.ok) throw new Error('外委修理详情读取失败')
  return await response.json()
}
