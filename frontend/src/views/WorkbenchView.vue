<template>
  <section class="page" :data-module="meta.key">
    <header class="page-head">
      <div>
        <h2>{{ meta.name }}</h2>
        <p class="page-desc">{{ meta.desc }}</p>
      </div>
      <div class="page-actions">
        <button class="btn primary" data-testid="open-create" type="button" @click="openCreate">
          登记{{ meta.entity }}
        </button>
        <button class="btn" data-testid="export" type="button" @click="exportRows">
          导出{{ meta.name }}清单
        </button>
      </div>
    </header>

    <div class="stat-row">
      <article v-for="item in stats" :key="item.label" class="stat-card">
        <span class="stat-label">{{ item.label }}</span>
        <strong class="stat-value">{{ item.value }}</strong>
      </article>
    </div>

    <p class="status-legend">
      <span v-for="item in statusSummary" :key="item.status" class="legend-item">
        {{ item.status }}：{{ item.count }}
      </span>
    </p>

    <form class="filter-bar" @submit.prevent="reload">
      <label v-for="field in filterFields" :key="field" class="filter-item">
        <span>{{ field }}</span>
        <input v-model="filters[field]" :data-testid="`filter-${field}`" :placeholder="`按${field}检索`" />
      </label>
      <button class="btn" data-testid="query" type="submit">查询</button>
      <button class="btn ghost" data-testid="reset" type="button" @click="resetFilters">重置条件</button>
    </form>

    <div class="table-scroll"><table class="data-table">
      <thead>
        <tr>
          <th v-for="column in meta.fields" :key="column">{{ column }}</th>
          <th>当前状态</th>
          <th>可执行动作</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="row in rows" :key="String(row.id)" :data-testid="`row-${row.id}`" :data-status="String(row.status)">
          <td v-for="column in meta.fields" :key="column">{{ row[column] ?? '—' }}</td>
          <td>{{ row.status }}</td>
          <td class="row-actions">
            <button
              v-for="action in meta.actions"
              :key="action"
              class="link"
              type="button"
              :data-testid="`action-${row.id}-${action}`"
              @click="runAction(action, row)"
            >
              {{ action }}
            </button>
            <template v-if="meta.key === 'risk_result'">
              <button class="link" type="button" :data-testid="`evidence-${row.id}`" @click="openEvidence(row)">
                命中裁定
              </button>
              <button class="link" type="button" :data-testid="`signature-${row.id}`" @click="openSignature(row)">
                签字记录
              </button>
            </template>
            <template v-else-if="meta.key === 'keyword'">
              <button class="link" type="button" :data-testid="`scope-${row.id}`" @click="openScope(row)">
                调整适用范围
              </button>
            </template>
          </td>
        </tr>
        <tr v-if="!rows.length">
          <td :colspan="meta.fields.length + 2" class="empty-state">
            暂无{{ meta.name }}数据，可先登记{{ meta.entity }}
          </td>
        </tr>
      </tbody>
    </table></div>

    <div v-if="showCreate" class="modal-backdrop" data-testid="create-modal">
      <form class="modal" @submit.prevent="submitCreate">
        <h3>登记{{ meta.entity }}</h3>
        <label v-for="field in meta.fields" :key="field" class="create-field">
          <span>{{ field }}</span>
          <input v-model="createValues[field]" :data-testid="`create-${field}`" :required="meta.fields.slice(0, 3).includes(field)" />
        </label>
        <div class="page-actions">
          <button class="btn" type="button" @click="showCreate = false">取消</button>
          <button class="btn primary" data-testid="submit-create" type="submit" :disabled="creating">
            {{ creating ? '提交中…' : '确认登记' }}
          </button>
        </div>
      </form>
    </div>

    <div v-if="evidenceModal" class="modal-backdrop" data-testid="evidence-modal" @click.self="closeEvidence">
      <div class="modal wide">
        <h3>{{ evidenceModal.title }}</h3>

        <div v-if="evidenceModal.loading" class="evidence-loading">正在核对命中裁定…</div>

        <template v-else-if="evidenceModal.kind === 'signature' && evidenceModal.receipt">
          <div class="evidence-meta">
            <span>签字回执：<strong>{{ evidenceModal.receipt.回执编号 }}</strong></span>
            <span>签字时间：{{ evidenceModal.receipt.签字时间 }}</span>
            <span>签字人：{{ evidenceModal.receipt.签字人 }}</span>
            <span>词库裁定：<strong>{{ evidenceModal.receipt.词库裁定版本 }}</strong></span>
            <span>当时等级：<strong :class="levelClass(evidenceModal.receipt.当时等级)">{{ evidenceModal.receipt.当时等级 }}</strong></span>
            <span>当时计分：{{ evidenceModal.receipt.当时总分 }}</span>
          </div>
          <p class="evidence-original">原文：{{ evidenceModal.receipt.原文 }}</p>
          <RulingTable :hits="evidenceModal.receipt.判据组" />
          <p class="basis-note">办结依据：{{ evidenceModal.receipt.办结依据?.依据组名称 }}；{{ evidenceModal.receipt.办结依据?.计分口径 }}</p>
        </template>

        <template v-else>
          <div v-if="evidenceModal.conflict" class="conflict-banner" data-testid="conflict-banner">
            <strong>签字与候选裁定冲突：</strong>{{ evidenceModal.conflict.message || conflictMessage(evidenceModal.conflict) }}
            <div class="conflict-versions">
              候选版本 {{ evidenceModal.conflict.候选词库版本 }} → 当前版本 {{ evidenceModal.conflict.当前词库版本 }}
            </div>
            <p class="score-discipline">一次签字只能采用同一词库裁定版本的计分，不能同时采用更新前后的计分。</p>
          </div>

          <div v-if="evidenceModal.analysis" class="evidence-summary">
            {{ evidenceModal.analysis.裁定摘要 }}
            <span>词库版本：{{ evidenceModal.analysis.词库裁定版本 }}</span>
            <span>等级：<strong :class="levelClass(evidenceModal.analysis.风险等级)">{{ evidenceModal.analysis.风险等级 }}</strong></span>
          </div>
          <RulingTable :hits="evidenceHits" />

          <div class="page-actions">
            <button class="btn" type="button" @click="closeEvidence">关闭</button>
            <button
              v-if="evidenceModal.riskId"
              class="btn primary"
              type="button"
              data-testid="recompute-from-evidence"
              :disabled="recomputing"
              @click="recomputeFromModal"
            >
              {{ recomputing ? '重算中…' : '按当前词库重算候选' }}
            </button>
          </div>
        </template>
      </div>
    </div>

    <div v-if="scopeModal" class="modal-backdrop" data-testid="scope-modal" @click.self="scopeModal = null">
      <form class="modal" @submit.prevent="submitScope">
        <h3>调整关键词适用范围 · {{ scopeModal.row['关键词'] }}</h3>
        <label class="create-field">
          <span>适用范围</span>
          <select v-model="scopeModal.scope" data-testid="scope-select">
            <option value="分句语境裁定">分句语境裁定（免责不跨分句，明确承担仍计分）</option>
            <option value="全条款子串命中">全条款子串命中（见到子串即计分）</option>
            <option value="仅明确承担">仅明确承担（无承担辖制的命中排除）</option>
          </select>
        </label>
        <label class="create-field">
          <span>风险权重（可选）</span>
          <input v-model="scopeModal.weight" data-testid="scope-weight" placeholder="保持原权重可留空" />
        </label>
        <label class="create-field">
          <span>调整说明</span>
          <input v-model="scopeModal.note" data-testid="scope-note" placeholder="例如：审核者调整赔偿词库适用范围" />
        </label>
        <p class="basis-note">保存后将发布新的词库裁定版本；仍待签字的评估会标记版本过期，需核对证据或重算，旧签字判据保持冻结。</p>
        <div class="page-actions">
          <button class="btn" type="button" @click="scopeModal = null">取消</button>
          <button class="btn primary" type="submit" data-testid="submit-scope" :disabled="scopeModal.saving">
            {{ scopeModal.saving ? '发布中…' : '发布新词库裁定' }}
          </button>
        </div>
      </form>
    </div>

    <footer class="page-foot">
      <span>共 {{ total }} 条{{ meta.name }}记录</span>
      <span v-if="noticeMessage" class="notice-text">{{ noticeMessage }}</span>
      <span v-if="errorMessage" class="error-text">{{ errorMessage }}</span>
    </footer>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'

import {
  changeKeywordScope,
  createEntry,
  downloadEntries,
  getRiskEvidence,
  getSignature,
  listEntries,
  moduleMeta,
  recomputeRisk,
  runAction as applyAction,
} from '@/api/backend-service'
import type { ActionResult, EntryRow } from '@/data/types'
import RulingTable from '@/components/RulingTable.vue'

const props = defineProps<{ moduleKey: string }>()
const meta = moduleMeta(props.moduleKey)
const rows = ref<EntryRow[]>([])
const total = ref(0)
const errorMessage = ref('')
const noticeMessage = ref('')
const filters = ref<Record<string, string>>({})
const filterFields = meta.fields.slice(0, 3)
const showCreate = ref(false)
const creating = ref(false)
const createValues = ref<Record<string, string>>({})
const recomputing = ref(false)

type EvidenceModalState = {
  title: string
  kind: 'evidence' | 'conflict' | 'signature'
  riskId?: number
  loading?: boolean
  analysis?: Record<string, any> | null
  receipt?: Record<string, any> | null
  conflict?: Record<string, any> | null
}
const evidenceModal = ref<EvidenceModalState | null>(null)
const scopeModal = ref<{
  row: EntryRow
  scope: string
  weight: string
  note: string
  saving: boolean
} | null>(null)

const evidenceHits = computed<Array<Record<string, any>>>(() => {
  const modal = evidenceModal.value
  if (!modal) return []
  if (modal.analysis?.命中裁定) return modal.analysis.命中裁定
  if (modal.conflict?.当前可核对证据?.命中裁定) {
    return modal.conflict.当前可核对证据.命中裁定
  }
  if (modal.conflict?.可核对命中裁定) return modal.conflict.可核对命中裁定
  const candidate = (modal as any).candidate
  return candidate?.命中裁定 ?? []
})

function levelClass(level: string): string {
  if (level === '高风险') return 'level-high'
  if (level === '中风险') return 'level-mid'
  if (level === '低风险') return 'level-low'
  return 'level-none'
}

function conflictMessage(conflict: Record<string, any>): string {
  return `候选按词库 ${conflict.候选词库版本} 计分，当前适用版本为 ${conflict.当前词库版本}。`
}

function closeEvidence() {
  evidenceModal.value = null
}

async function openEvidence(row: EntryRow) {
  errorMessage.value = ''
  evidenceModal.value = {
    title: `风险命中裁定 · ${String(row['评估编号'] ?? row.id)}`,
    kind: 'evidence',
    riskId: Number(row.id),
    loading: true,
    analysis: (row as any).candidate ?? null,
  }
  try {
    const evidence = await getRiskEvidence(Number(row.id))
    const analysis = evidence['当前可核对证据'] ?? evidence['候选裁定'] ?? null
    evidenceModal.value = {
      title: `风险命中裁定 · ${String(row['评估编号'] ?? row.id)}`,
      kind: 'evidence',
      riskId: Number(row.id),
      analysis,
      conflict: evidence['登记时冲突记录'] ?? null,
    }
  } catch {
    evidenceModal.value = {
      title: `风险命中裁定 · ${String(row['评估编号'] ?? row.id)}`,
      kind: 'evidence',
      riskId: Number(row.id),
      analysis: (row as any).candidate ?? null,
    }
  }
}

async function openSignature(row: EntryRow) {
  errorMessage.value = ''
  evidenceModal.value = {
    title: `签字记录 · ${String(row['评估编号'] ?? row.id)}`,
    kind: 'signature',
    riskId: Number(row.id),
    loading: true,
  }
  try {
    const result = await getSignature(Number(row.id))
    if (!result?.signature) {
      evidenceModal.value = null
      errorMessage.value = '该评估尚未签字，暂无签字记录'
      return
    }
    evidenceModal.value = {
      title: `签字回执 · ${result.signature.回执编号 ?? row.id}`,
      kind: 'signature',
      receipt: result.signature,
    }
  } catch {
    evidenceModal.value = null
    errorMessage.value = '签字记录读取失败'
  }
}

async function recomputeFromModal() {
  const modal = evidenceModal.value
  if (!modal?.riskId) return
  recomputing.value = true
  errorMessage.value = ''
  try {
    const result: ActionResult = await recomputeRisk(modal.riskId)
    if (!result.ok) {
      errorMessage.value = result.message
      return
    }
    noticeMessage.value = result.message
    await reload()
    await openEvidence((rows.value.find((r) => Number(r.id) === modal.riskId) ?? { id: modal.riskId }) as EntryRow)
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '重算失败'
  } finally {
    recomputing.value = false
  }
}

function openScope(row: EntryRow) {
  errorMessage.value = ''
  const currentScope = String((row as any)['适用范围'] ?? '分句语境裁定')
  scopeModal.value = {
    row,
    scope: ['分句语境裁定', '全条款子串命中', '仅明确承担'].includes(currentScope)
      ? currentScope
      : '分句语境裁定',
    weight: String(row['风险权重'] ?? ''),
    note: '',
    saving: false,
  }
}

async function submitScope() {
  const modal = scopeModal.value
  if (!modal) return
  modal.saving = true
  errorMessage.value = ''
  noticeMessage.value = ''
  try {
    const body: Record<string, unknown> = {
      适用范围: modal.scope,
      change_note: modal.note || `调整「${modal.row['关键词']}」适用范围为${modal.scope}`,
      publisher: '审核者',
    }
    if (modal.weight.trim()) {
      const weight = Number(modal.weight)
      if (Number.isFinite(weight)) body['风险权重'] = weight
    }
    const result = await changeKeywordScope(Number(modal.row.id), body)
    if (!result.ok) throw new Error(result.message)
    scopeModal.value = null
    noticeMessage.value = result.message
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '词库适用范围调整失败'
  } finally {
    if (scopeModal.value) scopeModal.value.saving = false
  }
}
const stats = computed(() => [
  { label: meta.metrics[0], value: total.value },
  { label: meta.metrics[1], value: rows.value.filter((row) => row.status === meta.statuses[1]).length },
  {
    label: meta.metrics[2],
    value: rows.value.filter((row) => row.status === (meta.statuses.includes('已确认') ? '已确认' : meta.statuses[meta.statuses.length - 1])).length,
  },
])
const statusSummary = computed(() =>
  meta.statuses.map((status) => ({
    status,
    count: rows.value.filter((row) => String(row.status) === status).length,
  })),
)

function resetFilters() {
  filters.value = {}
  void reload()
}

async function exportRows() {
  errorMessage.value = ''
  try {
    await downloadEntries(meta.key, filters.value)
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '导出失败'
  }
}

function openCreate() {
  createValues.value = Object.fromEntries(meta.fields.map((field) => [field, '']))
  errorMessage.value = ''
  showCreate.value = true
}

async function submitCreate() {
  creating.value = true
  errorMessage.value = ''
  try {
    const result = await createEntry(meta.key, createValues.value)
    if (!result.ok) throw new Error(result.message)
    showCreate.value = false
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '登记失败'
  } finally {
    creating.value = false
  }
}

async function runAction(action: string, row: EntryRow) {
  errorMessage.value = ''
  noticeMessage.value = ''
  try {
    const result = await applyAction(meta.key, Number(row.id), action)
    if (!result.ok) {
      const conflict = result.data
      if (conflict && conflict.code === 'RULING_VERSION_CHANGED') {
        evidenceModal.value = {
          title: `签字冲突 · ${String(row['评估编号'] ?? row.id)}`,
          kind: 'conflict',
          riskId: Number(row.id),
          conflict,
        }
        errorMessage.value = result.message
        await reload()
        return
      }
      throw new Error(result.message)
    }
    await reload()
    const receipt = result.data?.receipt
    if (action === '评估确认' && receipt) {
      evidenceModal.value = {
        title: `签字回执 · ${receipt.回执编号 ?? row.id}`,
        kind: 'signature',
        receipt,
      }
    }
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '操作失败'
  }
}

let requestNumber = 0
async function reload() {
  const current = ++requestNumber
  errorMessage.value = ''
  try {
    const payload = await listEntries(meta.key, filters.value)
    if (current !== requestNumber) return
    rows.value = payload.items
    total.value = payload.total
  } catch (error) {
    if (current === requestNumber) errorMessage.value = error instanceof Error ? error.message : '业务列表读取失败'
  }
}

onMounted(reload)
</script>

<style scoped>
.modal.wide {
  width: min(1120px, 100%);
}
.create-field select {
  width: 100%;
  border: 1px solid #9eafa4;
  border-radius: 6px;
  padding: 8px;
  font: inherit;
  background: #fff;
}
.evidence-loading {
  padding: 24px 0;
  color: var(--muted, #50665e);
  text-align: center;
}
.evidence-meta {
  display: flex;
  flex-wrap: wrap;
  gap: 8px 18px;
  background: #f2f6f3;
  border: 1px solid var(--border, #cfdbd5);
  border-radius: 8px;
  padding: 10px 12px;
  font-size: 13px;
}
.evidence-original {
  margin: 10px 0 4px;
  font-weight: 600;
  line-height: 1.6;
}
.evidence-summary {
  display: flex;
  flex-wrap: wrap;
  gap: 6px 16px;
  align-items: center;
  margin: 10px 0;
  font-size: 13px;
  line-height: 1.6;
}
.conflict-banner {
  margin: 10px 0;
  padding: 12px 14px;
  border: 1px solid #f0b8b0;
  background: #fdf3f2;
  color: #7a271a;
  border-radius: 8px;
  font-size: 13px;
  line-height: 1.6;
}
.conflict-versions {
  margin-top: 6px;
  font-weight: 700;
  font-family: 'IBM Plex Mono', monospace;
}
.score-discipline {
  margin: 6px 0 0;
  font-weight: 600;
}
.basis-note {
  color: var(--muted, #50665e);
  font-size: 12px;
  line-height: 1.6;
}
.notice-text {
  color: #15803d;
}
.level-high { color: #b42318; }
.level-mid { color: #b54708; }
.level-low { color: #175cd3; }
.level-none { color: #64748b; }
</style>
