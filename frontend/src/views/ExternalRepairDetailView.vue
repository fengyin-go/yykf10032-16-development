<template>
  <section class="page" :data-module="meta.key">
    <header class="page-head">
      <div>
        <h2>{{ meta.name }} · 外委清单与验收</h2>
        <p class="page-desc">{{ meta.desc }}</p>
      </div>
      <div class="page-actions">
        <button class="btn" type="button" @click="goList">返回{{ meta.name }}列表</button>
      </div>
    </header>

    <p v-if="errorMessage" class="error-text" data-testid="error-message">{{ errorMessage }}</p>
    <p v-if="infoMessage" class="info-text" data-testid="info-message">{{ infoMessage }}</p>

    <!-- 外委单基本信息 -->
    <article class="detail-card" data-testid="repair-summary">
      <h3>委外单 #{{ entryId }} · {{ meta.entity }}</h3>
      <dl class="detail-grid">
        <dt>委外设备</dt><dd>{{ repair?.['委外设备'] ?? '—' }}</dd>
        <dt>故障描述</dt><dd>{{ repair?.['故障描述'] ?? '—' }}</dd>
        <dt>委外厂商</dt><dd>{{ repair?.['委外厂商'] ?? '—' }}</dd>
        <dt>当前状态</dt><dd data-testid="repair-status">{{ repair?.status ?? '—' }}</dd>
        <dt>修理报价</dt><dd>{{ repair?.['修理报价'] ?? '—' }}</dd>
        <dt>验收结论</dt><dd>{{ repair?.['验收结论'] || '—' }}</dd>
        <dt>支付状态</dt><dd>{{ repair?.['支付状态'] ?? '未结算' }}</dd>
        <dt>关联故障</dt><dd>{{ linkedFaultCount ? linkedFaultCount + ' 条' : '—' }}</dd>
      </dl>
    </article>

    <!-- 授权厂商生成委外清单 -->
    <article class="detail-card" data-testid="authorize-panel">
      <h3>按已确认故障授权厂商</h3>
      <p class="hint">只导出当前批准给该厂商的故障与维修内容；待确认设备不会进入厂商下载文件。</p>
      <div class="form-row">
        <label class="form-item">
          <span>授权厂商</span>
          <input v-model="authorizeForm.vendor" data-testid="authorize-vendor" placeholder="例如 甲厂" />
        </label>
        <label class="form-item">
          <span>可选已确认故障</span>
          <select v-model="authorizeForm.faultId" data-testid="authorize-fault">
            <option value="">选择故障</option>
            <option v-for="fault in confirmedFaults" :key="fault.id" :value="String(fault.id)">
              #{{ fault.id }} {{ fault['故障设备'] }} · {{ fault['故障现象'] }}
            </option>
          </select>
        </label>
        <button class="btn primary" data-testid="authorize-submit" type="button" @click="authorize">
          授权并生成委外清单
        </button>
      </div>
    </article>

    <!-- 委外清单 -->
    <article class="detail-card" data-testid="list-panel">
      <h3>委外清单</h3>
      <table class="data-table">
        <thead>
          <tr>
            <th>清单号</th><th>厂商</th><th>状态</th><th>授权故障</th><th>授权时间</th><th>操作</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="item in lists" :key="item.清单号" :data-testid="`list-${item.清单号}`">
            <td>{{ item.清单号 }}</td>
            <td>{{ item.厂商 }}</td>
            <td>{{ item.状态 }}</td>
            <td>{{ item.关联故障ids.map((id) => `#${id}`).join('、') }}</td>
            <td>{{ item.授权时间 }}</td>
            <td class="row-actions">
              <button
                class="link"
                type="button"
                :data-testid="`download-${item.清单号}`"
                :disabled="!isDownloadable(item)"
                @click="download(item)"
              >
                下载清单
              </button>
              <button
                class="link"
                type="button"
                :data-testid="`reassign-${item.清单号}`"
                :disabled="!isDownloadable(item)"
                @click="openReassign(item)"
              >
                改派厂商
              </button>
            </td>
          </tr>
          <tr v-if="!lists.length">
            <td colspan="6" class="empty-state">暂无委外清单，请先按已确认故障授权厂商</td>
          </tr>
        </tbody>
      </table>
    </article>

    <!-- 交回报告 -->
    <article class="detail-card" data-testid="report-panel">
      <h3>交回报告（甲乙两厂交接时分别核对）</h3>
      <table class="data-table">
        <thead>
          <tr>
            <th>报告号</th><th>厂商</th><th>清单号</th><th>实际故障</th><th>状态</th><th>验收资格</th><th>操作</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="item in reportDetails" :key="item.报告.报告号" :data-testid="`report-${item.报告.报告号}`">
            <td>{{ item.报告.报告号 }}</td>
            <td>{{ item.报告.厂商 }}</td>
            <td>{{ item.报告.清单号 }}</td>
            <td>{{ item.报告.关联故障ids.map((id) => `#${id}`).join('、') }}</td>
            <td>{{ item.报告.状态 }}</td>
            <td>
              <span :class="item.可办理验收 ? 'tag-ok' : 'tag-block'">
                {{ item.可办理验收 ? '可办理验收' : '不可验收' }}
              </span>
              <ul v-if="!item.可办理验收" class="reason-list">
                <li v-for="reason in item.不可验收原因" :key="reason">{{ reason }}</li>
              </ul>
              <p v-if="item.已验收件.length" class="accepted-note">
                已验收：{{ item.已验收件.map((accepted) => `#${accepted.故障id} ${accepted.名称}`).join('、') }}
              </p>
            </td>
            <td class="row-actions">
              <button
                class="link"
                type="button"
                :data-testid="`accept-${item.报告.报告号}`"
                :disabled="!item.可办理验收"
                @click="openAccept(item)"
              >
                办理验收
              </button>
              <button
                class="link"
                type="button"
                :data-testid="`settle-${item.报告.报告号}`"
                :disabled="item.报告.状态 !== '验收通过'"
                @click="settle(item.报告.报告号)"
              >
                结算付费
              </button>
            </td>
          </tr>
          <tr v-if="!reportDetails.length">
            <td colspan="7" class="empty-state">暂无交回报告</td>
          </tr>
        </tbody>
      </table>
    </article>

    <!-- 厂商交回报告登记 -->
    <article class="detail-card" data-testid="submit-panel">
      <h3>厂商标记交回报告</h3>
      <div class="form-row">
        <label class="form-item">
          <span>清单号</span>
          <input v-model="reportForm.listNo" data-testid="report-list-no" placeholder="厂商持有的清单号" />
        </label>
        <label class="form-item">
          <span>厂商身份</span>
          <input v-model="reportForm.vendor" data-testid="report-vendor" placeholder="必须与清单授权厂商一致" />
        </label>
        <label class="form-item">
          <span>实际故障单号</span>
          <input v-model="reportForm.faultIds" data-testid="report-faults" placeholder="多个用逗号分隔" />
        </label>
        <label class="form-item">
          <span>验收结论</span>
          <input v-model="reportForm.conclusion" data-testid="report-conclusion" placeholder="例如 测试正常" />
        </label>
        <button class="btn" data-testid="report-submit" type="button" @click="submitReport">
          提交交回报告
        </button>
      </div>
    </article>

    <div v-if="acceptDialog" class="modal-backdrop" data-testid="accept-modal">
      <div class="modal">
        <h3>办理验收 · 报告 {{ acceptDialog.报告.报告号 }}</h3>
        <p class="hint">按委外清单核对实际故障、厂商和可验收件；同一项修理不能通过两份报告重复验收。</p>
        <label v-for="item in acceptDialog.报告.可验收件" :key="`${item.故障id}-${item.编号}`" class="create-field">
          <span>
            <input
              v-model="acceptSelection[keyOf(item)]"
              type="checkbox"
              :data-testid="`accept-item-${item.故障id}-${item.编号}`"
            />
            故障 #{{ item.故障id }} · {{ item.名称 }}
          </span>
        </label>
        <div class="page-actions">
          <button class="btn" type="button" @click="acceptDialog = null">取消</button>
          <button class="btn primary" data-testid="accept-confirm" type="button" @click="confirmAccept">
            确认验收
          </button>
        </div>
      </div>
    </div>

    <div v-if="reassignDialog" class="modal-backdrop" data-testid="reassign-modal">
      <div class="modal">
        <h3>改派厂商 · 清单 {{ reassignDialog.清单号 }}</h3>
        <p class="hint">
          改派后原清单标记「已改派」，原交回报告仍可查询，但不能再办理验收。
        </p>
        <label class="create-field">
          <span>改派给</span>
          <input v-model="reassignVendor" data-testid="reassign-vendor" placeholder="例如 乙厂" />
        </label>
        <div class="page-actions">
          <button class="btn" type="button" @click="reassignDialog = null">取消</button>
          <button class="btn primary" data-testid="reassign-confirm" type="button" @click="confirmReassign">
            确认改派
          </button>
        </div>
      </div>
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'

import {
  acceptSubcontractReport,
  authorizeSubcontract,
  downloadSubcontractList,
  getExternalRepairDetail,
  getSubcontractReport,
  listEntries,
  moduleMeta,
  reassignSubcontractList,
  settleSubcontractReport,
  submitSubcontractReport,
} from '@/api/backend-service'
import type {
  AcceptableItem,
  EntryRow,
  ExternalRepairDetail,
  SubcontractList,
  SubcontractReportDetail,
} from '@/data/types'

const props = defineProps<{ moduleKey: string; entryId: number }>()
const meta = moduleMeta('external_repair')
const router = useRouter()

const repair = ref<EntryRow | null>(null)
const linkedFaultCount = ref(0)
const lists = ref<SubcontractList[]>([])
const reportDetails = ref<SubcontractReportDetail[]>([])
const confirmedFaults = ref<EntryRow[]>([])
const errorMessage = ref('')
const infoMessage = ref('')

const authorizeForm = ref({ vendor: '', faultId: '' })
const reportForm = ref({ listNo: '', vendor: '', faultIds: '', conclusion: '' })
const acceptDialog = ref<SubcontractReportDetail | null>(null)
const acceptSelection = ref<Record<string, boolean>>({})
const reassignDialog = ref<SubcontractList | null>(null)
const reassignVendor = ref('')

const DOWNLOADABLE = ['已授权', '已导出']
const isDownloadable = (item: SubcontractList) => DOWNLOADABLE.includes(item.状态)

function keyOf(item: AcceptableItem & { 故障id: number }) {
  return `${item.故障id}::${item.编号}`
}

function goList() {
  void router.push(`/${meta.key}`)
}

function fillInfo(message: string) {
  errorMessage.value = ''
  infoMessage.value = message
}

function fillError(error: unknown, fallback: string) {
  infoMessage.value = ''
  errorMessage.value = error instanceof Error ? error.message : fallback
}

async function loadDetail() {
  try {
    const detail: ExternalRepairDetail = await getExternalRepairDetail(props.entryId)
    repair.value = detail.委外单
    linkedFaultCount.value = detail.关联故障ids.length
    lists.value = detail.委外清单
    reportDetails.value = detail.交回报告
  } catch (error) {
    fillError(error, '外委修理详情读取失败')
  }
}

async function loadConfirmedFaults() {
  try {
    const payload = await listEntries('fault_report', {})
    confirmedFaults.value = payload.items.filter((row) => row.status === '已确认')
  } catch {
    confirmedFaults.value = []
  }
}

async function authorize() {
  const faultId = Number(authorizeForm.value.faultId)
  if (!authorizeForm.value.vendor.trim() || !faultId) {
    fillError('请填写授权厂商并选择一条已确认故障', '授权失败')
    return
  }
  try {
    const result = await authorizeSubcontract(
      authorizeForm.value.vendor.trim(), [faultId], undefined, props.entryId,
    )
    if (!result.ok) throw new Error(result.message)
    fillInfo(result.message)
    authorizeForm.value = { vendor: authorizeForm.value.vendor, faultId: '' }
    await Promise.all([loadDetail(), loadConfirmedFaults()])
  } catch (error) {
    fillError(error, '授权失败')
  }
}

async function download(item: SubcontractList) {
  try {
    await downloadSubcontractList(item.清单号, item.厂商)
    fillInfo(`清单 ${item.清单号} 已下载（仅含当前批准给「${item.厂商}」的故障）`)
    await loadDetail()
  } catch (error) {
    fillError(error, '下载失败')
  }
}

function openReassign(item: SubcontractList) {
  reassignDialog.value = item
  reassignVendor.value = ''
}

async function confirmReassign() {
  if (!reassignDialog.value || !reassignVendor.value.trim()) return
  try {
    const result = await reassignSubcontractList(reassignDialog.value.清单号, reassignVendor.value.trim())
    if (!result.ok) throw new Error(result.message)
    reassignDialog.value = null
    fillInfo(result.message)
    await loadDetail()
  } catch (error) {
    fillError(error, '改派失败')
  }
}

async function submitReport() {
  const ids = reportForm.value.faultIds
    .split(/[,，\s]+/)
    .map((part) => Number(part))
    .filter((value) => Number.isFinite(value) && value > 0)
  if (!reportForm.value.listNo.trim() || !reportForm.value.vendor.trim() || !ids.length) {
    fillError('请填写清单号、厂商身份和实际故障单号', '提交失败')
    return
  }
  try {
    const result = await submitSubcontractReport({
      list_no: reportForm.value.listNo.trim(),
      vendor: reportForm.value.vendor.trim(),
      fault_ids: ids,
      conclusion: reportForm.value.conclusion,
    })
    if (!result.ok) throw new Error(result.message)
    fillInfo(result.message)
    reportForm.value = { listNo: '', vendor: '', faultIds: '', conclusion: '' }
    await loadDetail()
  } catch (error) {
    fillError(error, '提交失败')
  }
}

async function openAccept(item: SubcontractReportDetail) {
  try {
    acceptDialog.value = await getSubcontractReport(item.报告.报告号)
    acceptSelection.value = Object.fromEntries(
      acceptDialog.value.报告.可验收件.map((entry) => [keyOf(entry), true]),
    )
  } catch (error) {
    fillError(error, '读取交回报告失败')
  }
}

async function confirmAccept() {
  if (!acceptDialog.value) return
  const reportNo = acceptDialog.value.报告.报告号
  const items: Record<number, string[]> = {}
  for (const entry of acceptDialog.value.报告.可验收件) {
    if (!acceptSelection.value[keyOf(entry)]) continue
    items[entry.故障id] = [...(items[entry.故障id] ?? []), entry.编号]
  }  if (!Object.keys(items).length) {
    fillError('至少勾选一项可验收件', '验收失败')
    return
  }
  try {
    const result = await acceptSubcontractReport(reportNo, items)
    if (!result.ok) throw new Error(result.message)
    acceptDialog.value = null
    fillInfo(result.message)
    await loadDetail()
  } catch (error) {
    fillError(error, '验收失败')
  }
}

async function settle(reportNo: string) {
  try {
    const result = await settleSubcontractReport(reportNo)
    if (!result.ok) throw new Error(result.message)
    fillInfo(result.message)
    await loadDetail()
  } catch (error) {
    fillError(error, '结算失败')
  }
}

onMounted(async () => {  await Promise.all([loadDetail(), loadConfirmedFaults()])
})
</script>
