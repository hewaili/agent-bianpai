<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { api } from '@/api/http'
import type { DeTaskItem, DigitalEmployeeItem } from '@/api/types'
import Icon from '@/components/Icon.vue'

const des = ref<DigitalEmployeeItem[]>([])
const tasks = ref<DeTaskItem[]>([])
const loading = ref(false)
const checkpointer = ref('')
const dispatchOpen = ref(false)
const busy = ref(false)
const form = ref({
  de_id: '',
  contract_no: 'HT-2026-014',
  contract_text: '本合同含高额违约金与预付条款，属于高风险合同，需法务确认。',
})
const lastResult = ref<any>(null)

const statusMeta: Record<string, { label: string; cls: string }> = {
  pending: { label: '待执行', cls: 'tag-info' },
  running: { label: '执行中', cls: 'tag-primary' },
  waiting_human: { label: '待人工接管', cls: 'tag-warn' },
  completed: { label: '已完成', cls: 'tag-ok' },
  rejected: { label: '已退回', cls: 'tag-danger' },
  failed: { label: '失败', cls: 'tag-danger' },
}

const waitingCount = computed(() => tasks.value.filter((t) => t.status === 'waiting_human').length)

async function load() {
  loading.value = true
  try {
    const [d, t, health] = await Promise.all([
      api<DigitalEmployeeItem[]>('/api/v1/de'),
      api<DeTaskItem[]>('/api/v1/de/tasks'),
      api<any>('/health'),
    ])
    des.value = d
    tasks.value = t
    checkpointer.value = health.checkpointer
    if (!form.value.de_id && d.length) form.value.de_id = d[0].id
  } catch (e: any) {
    ElMessage.error(e.message || '加载失败')
  } finally {
    loading.value = false
  }
}

onMounted(load)

function fillHighRisk() {
  form.value.contract_no = 'HT-2026-014'
  form.value.contract_text = '本合同含高额违约金与预付条款，属于高风险合同，需法务确认。'
}

function fillLowRisk() {
  form.value.contract_no = 'HT-2026-041'
  form.value.contract_text = '本合同条款结构完整，付款节点与验收一致，未发现重大风险点。'
}

async function dispatch() {
  if (!form.value.de_id) {
    ElMessage.warning('请选择数字员工岗位')
    return
  }
  busy.value = true
  try {
    const res = await api<any>('/api/v1/de/tasks', {
      method: 'POST',
      body: JSON.stringify({ de_id: form.value.de_id, input_payload: { contract_no: form.value.contract_no, contract_text: form.value.contract_text } }),
    })
    lastResult.value = res
    if (res.status === 'waiting_human') {
      ElMessage.warning('命中高风险规则，已挂起并写入站内待办，等待人工接管')
    } else {
      ElMessage.success('任务已完成（低风险自动放行）')
    }
    dispatchOpen.value = false
    load()
  } catch (e: any) {
    ElMessage.error(e.message || '派发失败')
  } finally {
    busy.value = false
  }
}

async function resume(task: DeTaskItem, decision: 'approved' | 'rejected') {
  busy.value = true
  try {
    const res = await api<any>(`/api/v1/de/tasks/${task.id}/resume`, {
      method: 'POST',
      body: JSON.stringify({ decision, comment: decision === 'approved' ? '同意放行' : '退回修改' }),
    })
    ElMessage.success(`已从断点唤醒，任务状态：${res.status}`)
    load()
  } catch (e: any) {
    ElMessage.error(e.message || '续跑失败')
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <div class="page">
    <div class="page-head">
      <div>
        <div class="page-title">数字员工</div>
        <div class="page-sub">LangGraph PostgresSaver 断点持久化 · interrupt 挂起 · Command(resume) 唤醒续跑</div>
      </div>
      <div class="flex items-center gap-2">
        <span class="tag" :class="checkpointer === 'postgres' ? 'tag-ok' : 'tag-warn'">
          Checkpointer：{{ checkpointer === 'postgres' ? 'PostgresSaver' : 'InMemory（降级）' }}
        </span>
        <span v-if="waitingCount" class="tag tag-danger">{{ waitingCount }} 个待接管</span>
        <button class="btn btn-primary" @click="dispatchOpen = true"><Icon name="play" :size="14" /> 派发任务</button>
      </div>
    </div>

    <div class="grid grid-cols-1 xl:grid-cols-[360px_1fr] gap-4">
      <div class="card">
        <div class="px-4 py-3 border-b border-line text-[12.5px] font-semibold text-ink">岗位列表</div>
        <div v-loading="loading" class="p-3 space-y-2">
          <div v-for="d in des" :key="d.id" class="rounded-xl border border-line p-3">
            <div class="flex items-center gap-2">
              <span class="w-8 h-8 rounded-lg bg-amber-50 text-amber-600 flex items-center justify-center"><Icon name="bot" :size="16" /></span>
              <div class="min-w-0">
                <div class="text-[12.5px] font-semibold text-ink truncate">{{ d.role_name }}</div>
                <div class="text-[10px] text-ink-3 truncate">绑定智能体：{{ d.agent_name }}</div>
              </div>
            </div>
            <div class="mt-2 flex items-center gap-2 text-[10px]">
              <span class="tag tag-info">trigger: {{ d.trigger_config?.type || 'manual' }}</span>
              <span class="tag tag-warn">高风险：{{ d.escalation_rules?.high_risk || 'human_approval' }}</span>
            </div>
          </div>
          <div v-if="!des.length && !loading" class="empty">暂无岗位</div>
        </div>
      </div>

      <div class="card">
        <div class="px-4 py-3 border-b border-line flex items-center justify-between">
          <span class="text-[12.5px] font-semibold text-ink">任务流水（最近 100 条）</span>
          <button class="btn btn-sm" @click="load"><Icon name="refresh" :size="13" /> 刷新</button>
        </div>
        <div v-loading="loading" class="divide-y divide-line">
          <div v-for="t in tasks" :key="t.id" class="px-4 py-3">
            <div class="flex items-center gap-2 flex-wrap">
              <span class="tag" :class="statusMeta[t.status]?.cls || 'tag-info'">{{ statusMeta[t.status]?.label || t.status }}</span>
              <span class="text-[12px] font-medium text-ink mono">{{ t.input_payload?.contract_no || t.id.slice(0, 8) }}</span>
              <span class="text-[10px] text-ink-3 mono">thread: {{ t.langgraph_thread_id.slice(0, 18) }}…</span>
              <span class="text-[10px] text-ink-3 ml-auto">{{ new Date(t.created_at).toLocaleString('zh-CN') }}</span>
            </div>

            <div v-if="t.status === 'waiting_human'" class="mt-2 rounded-lg bg-amber-50 border border-amber-200 p-2.5">
              <div class="text-[11px] font-medium text-amber-800">挂起在 human_gate 节点，已写入站内待办</div>
              <ul v-if="t.interrupt_payload?.risk_points?.length" class="mt-1 text-[10.5px] text-amber-700 space-y-0.5">
                <li v-for="(r, i) in t.interrupt_payload.risk_points" :key="i">· {{ r }}</li>
              </ul>
              <div class="mt-2 flex items-center gap-2">
                <button class="btn btn-sm btn-primary" :disabled="busy" @click="resume(t, 'approved')"><Icon name="check" :size="12" /> 批准并续跑</button>
                <button class="btn btn-sm btn-danger" :disabled="busy" @click="resume(t, 'rejected')"><Icon name="close" :size="12" /> 退回</button>
              </div>
            </div>

            <div v-else-if="t.output_result" class="mt-2 rounded-lg bg-surface-2 border border-line p-2.5">
              <div class="text-[11px] text-ink-2">
                风险等级：<span class="tag tag-warn">{{ t.output_result.risk_level }}</span>
                <span class="ml-2">{{ t.output_result.conclusion }}</span>
              </div>
              <div v-if="t.human_decision" class="text-[10.5px] text-ink-3 mt-1">
                人工意见：{{ t.human_decision.comment || t.human_decision.decision }}
              </div>
            </div>
          </div>
          <div v-if="!tasks.length && !loading" class="empty">暂无任务，点击右上角派发</div>
        </div>
      </div>
    </div>

    <el-dialog v-model="dispatchOpen" title="派发数字员工任务" width="600px">
      <div class="space-y-3">
        <div>
          <label class="field-label">岗位</label>
          <select v-model="form.de_id" class="input">
            <option v-for="d in des" :key="d.id" :value="d.id">{{ d.role_name }}</option>
          </select>
        </div>
        <div class="grid grid-cols-2 gap-3">
          <div>
            <label class="field-label">合同编号</label>
            <input v-model="form.contract_no" class="input" />
          </div>
          <div class="flex items-end gap-2">
            <button class="btn btn-sm" @click="fillHighRisk">填入高风险样例</button>
            <button class="btn btn-sm" @click="fillLowRisk">填入低风险样例</button>
          </div>
        </div>
        <div>
          <label class="field-label">合同条款正文</label>
          <textarea v-model="form.contract_text" class="textarea" rows="6"></textarea>
        </div>
        <div class="rounded-lg bg-amber-50 border border-amber-200 p-2.5 text-[11px] text-amber-800 leading-5">
          命中违约金 / 预付 / 无限责任等高风险关键词时，LangGraph 节点调用 interrupt() 挂起，
          任务状态变为 waiting_human 并写入站内待办；批准后通过 Command(resume) 从断点续跑。
        </div>
      </div>
      <template #footer>
        <button class="btn" @click="dispatchOpen = false">取消</button>
        <button class="btn btn-primary" :disabled="busy" @click="dispatch">{{ busy ? '执行中…' : '派发并执行' }}</button>
      </template>
    </el-dialog>
  </div>
</template>
