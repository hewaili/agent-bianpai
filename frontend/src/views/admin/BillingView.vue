<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { api, getToken } from '@/api/http'
import { useAuthStore } from '@/stores/auth'
import Icon from '@/components/Icon.vue'

const auth = useAuthStore()
const isAdmin = computed(() => auth.user?.role === 'platform_admin')

const month = ref(new Date().toISOString().slice(0, 7))
const subsidiaryId = ref('')
const summary = ref<any>(null)
const pricing = ref<any[]>([])
const budgets = ref<any[]>([])
const loading = ref(false)
const tab = ref<'dept' | 'pricing'>('dept')

const budgetEditor = ref<null | {
  dept_id: string
  dept_name: string
  month: string
  budget_limit_cny: number
  alert_threshold_pct: number
  is_hard_block: boolean
}>(null)
const savingBudget = ref(false)
const pricingDraft = ref<Record<string, { input: string; output: string }>>({})

const subsidiaries = computed(() => {
  const seen = new Map<string, string>()
  for (const d of summary.value?.departments || []) {
    if (d.subsidiary_id) seen.set(d.subsidiary_id, d.subsidiary_name)
  }
  return [...seen.entries()].map(([id, name]) => ({ id, name }))
})

const providerLabel: Record<string, string> = {
  ollama: '本地 Ollama',
  vllm: '本地 vLLM',
  deepseek: 'DeepSeek',
  qwen: '阿里百炼',
  openai: 'OpenAI',
}

async function load() {
  loading.value = true
  try {
    const params = new URLSearchParams({ month: month.value })
    if (subsidiaryId.value) params.set('subsidiary_id', subsidiaryId.value)
    const [s, p, b] = await Promise.all([
      api<any>(`/api/v1/admin/billing/summary?${params}`),
      api<any[]>('/api/v1/admin/billing/pricing'),
      api<any[]>(`/api/v1/admin/billing/budgets?month=${month.value}`),
    ])
    summary.value = s
    pricing.value = p
    budgets.value = b
  } catch (e: any) {
    ElMessage.error(e.message || '加载成本数据失败')
  } finally {
    loading.value = false
  }
}

onMounted(load)

async function exportCsv() {
  const params = new URLSearchParams({ month: month.value })
  if (subsidiaryId.value) params.set('subsidiary_id', subsidiaryId.value)
  try {
    const res = await fetch(`/api/v1/admin/billing/export.csv?${params}`, {
      headers: { Authorization: `Bearer ${getToken()}` },
    })
    if (!res.ok) throw new Error(`导出失败（${res.status}）`)
    const blob = await res.blob()
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = `月度账单_${month.value}.csv`
    a.click()
    URL.revokeObjectURL(url)
  } catch (e: any) {
    ElMessage.error(e.message || '导出失败')
  }
}

function statusMeta(status: string) {
  const map: Record<string, { label: string; cls: string }> = {
    normal: { label: '正常', cls: 'tag-ok' },
    alert: { label: '预警', cls: 'tag-warn' },
    exceeded: { label: '已超额', cls: 'tag-danger' },
    no_budget: { label: '未设预算', cls: 'tag-info' },
  }
  return map[status] || { label: status, cls: 'tag-info' }
}

function barCls(row: any) {
  const pct = row.usage_pct ?? 0
  if (pct >= 100) return 'bg-red-500'
  if (pct >= row.alert_threshold_pct) return 'bg-amber-500'
  return 'bg-emerald-500'
}

function openBudget(row: any) {
  const existing = budgets.value.find((b) => b.dept_id === row.dept_id)
  budgetEditor.value = {
    dept_id: row.dept_id,
    dept_name: row.dept_name,
    month: month.value,
    budget_limit_cny: existing?.budget_limit_cny ?? row.budget_limit_cny ?? 0,
    alert_threshold_pct: existing?.alert_threshold_pct ?? 80,
    is_hard_block: existing?.is_hard_block ?? true,
  }
}

async function saveBudget() {
  const ed = budgetEditor.value
  if (!ed) return
  if (ed.budget_limit_cny < 0) {
    ElMessage.warning('预算不能为负数')
    return
  }
  savingBudget.value = true
  try {
    await api('/api/v1/admin/billing/budgets', {
      method: 'PUT',
      body: JSON.stringify({
        dept_id: ed.dept_id,
        month: ed.month,
        budget_limit_cny: Number(ed.budget_limit_cny),
        alert_threshold_pct: Number(ed.alert_threshold_pct),
        is_hard_block: ed.is_hard_block,
      }),
    })
    ElMessage.success(`已更新「${ed.dept_name}」${ed.month} 预算`)
    budgetEditor.value = null
    await load()
  } catch (e: any) {
    ElMessage.error(e.message || '保存预算失败')
  } finally {
    savingBudget.value = false
  }
}

function editPricing(p: any) {
  pricingDraft.value[p.model_name] = {
    input: String(p.input_price_per_1k),
    output: String(p.output_price_per_1k),
  }
}

async function savePricing(p: any) {
  const draft = pricingDraft.value[p.model_name]
  if (!draft) return
  const input = Number(draft.input)
  const output = Number(draft.output)
  if (Number.isNaN(input) || Number.isNaN(output) || input < 0 || output < 0) {
    ElMessage.warning('单价必须是非负数字')
    return
  }
  try {
    await api(`/api/v1/admin/billing/pricing/${encodeURIComponent(p.model_name)}`, {
      method: 'PUT',
      body: JSON.stringify({
        input_price_per_1k: input,
        output_price_per_1k: output,
        provider: p.provider,
        is_active: p.is_active,
      }),
    })
    delete pricingDraft.value[p.model_name]
    ElMessage.success(`已更新「${p.model_name}」单价`)
    await load()
  } catch (e: any) {
    ElMessage.error(e.message || '保存单价失败')
  }
}

function fmtCny(v: number) {
  if (!v) return '0.00'
  if (v < 0.01) return v.toFixed(6)
  return v.toFixed(2)
}
</script>

<template>
  <div class="page">
    <div class="page-head">
      <div>
        <div class="page-title">成本与预算</div>
        <div class="page-sub">模型调用费用、部门月度预算与超额管控</div>
      </div>
      <div class="flex items-center gap-2">
        <span v-if="!isAdmin" class="tag tag-warn"><Icon name="shield" :size="12" /> 只读视角</span>
        <button class="btn" @click="load"><Icon name="refresh" :size="15" /> 刷新</button>
        <button class="btn btn-primary" @click="exportCsv"><Icon name="download" :size="15" /> 导出月度账单 (CSV)</button>
      </div>
    </div>

    <div class="card card-pad !p-3 mb-4 flex items-center gap-3 flex-wrap">
      <label class="text-[12px] text-ink-2">月份</label>
      <input v-model="month" type="month" class="input !w-[150px] !h-8" @change="load" />
      <label class="text-[12px] text-ink-2">子公司</label>
      <select v-model="subsidiaryId" class="input !w-[180px] !h-8" @change="load">
        <option value="">全部子公司</option>
        <option v-for="s in subsidiaries" :key="s.id" :value="s.id">{{ s.name }}</option>
      </select>
      <div class="ml-auto flex items-center gap-1 p-0.5 rounded-lg bg-surface-2">
        <button
          class="px-3 py-1 rounded-md text-[11.5px] font-medium transition"
          :class="tab === 'dept' ? 'bg-white text-primary shadow-sm' : 'text-ink-3'"
          @click="tab = 'dept'"
        >部门预算与分摊</button>
        <button
          class="px-3 py-1 rounded-md text-[11.5px] font-medium transition"
          :class="tab === 'pricing' ? 'bg-white text-primary shadow-sm' : 'text-ink-3'"
          @click="tab = 'pricing'"
        >模型单价配置</button>
      </div>
    </div>

    <div class="grid grid-cols-2 md:grid-cols-4 gap-3 mb-4">
      <div class="card card-pad !p-4">
        <div class="stat-value !text-[20px]">¥{{ fmtCny(summary?.estimated_cost_cny ?? 0) }}</div>
        <div class="stat-label">本月估算总费用</div>
      </div>
      <div class="card card-pad !p-4">
        <div class="stat-value !text-[20px]">{{ ((summary?.total_tokens ?? 0) as number).toLocaleString() }}</div>
        <div class="stat-label">本月总消耗 Token</div>
      </div>
      <div class="card card-pad !p-4">
        <div class="stat-value !text-[20px]">{{ ((summary?.local_free_ratio ?? 0) * 100).toFixed(1) }}%</div>
        <div class="stat-label">本地推理占比（免费）</div>
      </div>
      <div class="card card-pad !p-4">
        <div class="stat-value !text-[20px]">
          {{ summary?.alert_dept_count ?? 0 }}
          <span v-if="summary?.exceeded_dept_count" class="text-[12px] text-red-500">（超额 {{ summary.exceeded_dept_count }}）</span>
        </div>
        <div class="stat-label">预警 / 超额部门数</div>
      </div>
    </div>

    <!-- 部门预算与分摊 -->
    <div v-if="tab === 'dept'" v-loading="loading" class="card">
      <div class="grid grid-cols-[1.1fr_1.1fr_0.6fr_1.1fr_1.6fr_0.7fr] gap-3 px-5 py-2.5 bg-surface-2 text-[11px] font-medium text-ink-3 border-b border-line">
        <span>子公司 / 部门</span><span>调用次数</span><span>Token</span><span>估算费用</span><span>预算使用率</span><span class="text-right">状态</span>
      </div>
      <div v-for="row in summary?.departments || []" :key="row.dept_id || row.dept_name" class="grid grid-cols-[1.1fr_1.1fr_0.6fr_1.1fr_1.6fr_0.7fr] gap-3 px-5 py-3 items-center border-b border-line/70 hover:bg-surface-2/60">
        <div class="min-w-0">
          <div class="text-[11.5px] text-ink truncate">{{ row.dept_name }}</div>
          <div class="text-[10px] text-ink-3 truncate">{{ row.subsidiary_name }}</div>
        </div>
        <span class="text-[11.5px] mono">{{ row.calls }}</span>
        <span class="text-[10.5px] mono text-ink-2">{{ row.total_tokens.toLocaleString() }}</span>
        <div>
          <div class="text-[11.5px] mono">¥{{ fmtCny(row.estimated_cost_cny) }}</div>
          <div class="text-[10px] text-ink-3">预算 ¥{{ row.budget_limit_cny.toFixed(2) }}</div>
        </div>
        <div class="flex items-center gap-2">
          <div class="flex-1 h-1.5 rounded bg-surface-2 overflow-hidden">
            <div class="h-full rounded transition-all" :class="barCls(row)" :style="{ width: Math.min(row.usage_pct ?? 0, 100) + '%' }" />
          </div>
          <span class="text-[10.5px] mono w-[44px] text-right" :class="(row.usage_pct ?? 0) >= 100 ? 'text-red-500' : 'text-ink-2'">
            {{ row.usage_pct === null || row.usage_pct === undefined ? '—' : row.usage_pct.toFixed(1) + '%' }}
          </span>
        </div>
        <div class="flex items-center justify-end gap-1.5">
          <span class="tag" :class="statusMeta(row.status).cls">{{ statusMeta(row.status).label }}</span>
          <button v-if="isAdmin && row.dept_id" class="btn btn-sm" @click="openBudget(row)">调整预算</button>
        </div>
      </div>
      <div v-if="!(summary?.departments || []).length && !loading" class="empty">本月暂无模型调用记录</div>
    </div>

    <!-- 模型单价配置 -->
    <div v-if="tab === 'pricing'" v-loading="loading" class="card">
      <div class="grid grid-cols-[1.4fr_1fr_1fr_1fr_0.8fr] gap-3 px-5 py-2.5 bg-surface-2 text-[11px] font-medium text-ink-3 border-b border-line">
        <span>模型</span><span>提供方</span><span>输入单价（元/千Token）</span><span>输出单价（元/千Token）</span><span class="text-right">操作</span>
      </div>
      <div v-for="p in pricing" :key="p.model_name" class="grid grid-cols-[1.4fr_1fr_1fr_1fr_0.8fr] gap-3 px-5 py-3 items-center border-b border-line/70 hover:bg-surface-2/60">
        <div class="min-w-0">
          <div class="text-[11.5px] text-ink mono truncate">{{ p.model_name }}</div>
          <span v-if="!p.is_active" class="tag tag-danger mt-0.5">已停用</span>
        </div>
        <span class="text-[11px] text-ink-2">{{ providerLabel[p.provider] || p.provider }}</span>
        <template v-if="isAdmin">
          <input v-if="pricingDraft[p.model_name]" v-model="pricingDraft[p.model_name].input" class="input !h-7 !text-[11px]" />
          <span v-else class="text-[11px] mono">{{ p.input_price_per_1k }}</span>
        </template>
        <span v-else class="text-[11px] mono">{{ p.input_price_per_1k }}</span>
        <template v-if="isAdmin">
          <input v-if="pricingDraft[p.model_name]" v-model="pricingDraft[p.model_name].output" class="input !h-7 !text-[11px]" />
          <span v-else class="text-[11px] mono">{{ p.output_price_per_1k }}</span>
        </template>
        <span v-else class="text-[11px] mono">{{ p.output_price_per_1k }}</span>
        <div class="flex items-center justify-end gap-1.5">
          <template v-if="isAdmin">
            <button v-if="!pricingDraft[p.model_name]" class="btn btn-sm" @click="editPricing(p)">编辑</button>
            <template v-else>
              <button class="btn btn-sm btn-primary" @click="savePricing(p)">保存</button>
              <button class="btn btn-sm" @click="delete pricingDraft[p.model_name]">取消</button>
            </template>
          </template>
          <span v-else class="text-[10.5px] text-ink-3">只读</span>
        </div>
      </div>
    </div>

    <!-- 调整预算弹窗 -->
    <div v-if="budgetEditor" class="fixed inset-0 z-50 bg-black/30 flex items-center justify-center" @click.self="budgetEditor = null">
      <div class="card w-[420px] p-5">
        <div class="text-[14px] font-semibold text-ink mb-1">调整部门月度预算</div>
        <div class="text-[11px] text-ink-3 mb-4">{{ budgetEditor.dept_name }} · {{ budgetEditor.month }}</div>
        <div class="space-y-3">
          <div>
            <label class="text-[11.5px] text-ink-2">月度预算上限（元）</label>
            <input v-model.number="budgetEditor.budget_limit_cny" type="number" min="0" step="0.01" class="input mt-1" />
          </div>
          <div>
            <label class="text-[11.5px] text-ink-2">预警阈值（{{ budgetEditor.alert_threshold_pct }}%）</label>
            <input v-model.number="budgetEditor.alert_threshold_pct" type="range" min="1" max="100" class="w-full mt-2" />
          </div>
          <label class="flex items-center gap-2 text-[11.5px] text-ink-2 cursor-pointer">
            <input v-model="budgetEditor.is_hard_block" type="checkbox" />
            超额后硬拦截（关闭则仅预警不拦截）
          </label>
        </div>
        <div class="flex justify-end gap-2 mt-5">
          <button class="btn" @click="budgetEditor = null">取消</button>
          <button class="btn btn-primary" :disabled="savingBudget" @click="saveBudget">
            {{ savingBudget ? '保存中…' : '保存' }}
          </button>
        </div>
      </div>
    </div>
  </div>
</template>
