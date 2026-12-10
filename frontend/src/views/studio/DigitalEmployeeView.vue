<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { api } from '@/api/http'
import type { DeTaskItem, DeWebhookInfo, DigitalEmployeeItem } from '@/api/types'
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

// —— 新建岗位（三种触发方式）——
const createOpen = ref(false)
const creating = ref(false)
const agents = ref<{ id: string; name: string }[]>([])
const createForm = ref({
  role_name: '',
  agent_id: '',
  trigger_type: 'manual' as 'manual' | 'cron' | 'webhook',
  cron: '0 8 * * *',
  input_payload: '{"contract_no": "DAILY-001", "contract_text": "例行数据巡检：昨日合同台账无高风险条款。"}',
})

// —— Webhook 信息展示 ——
const webhookOpen = ref(false)
const webhookInfo = ref<DeWebhookInfo | null>(null)

const cronPresets = [
  { label: '每天 8:00', value: '0 8 * * *' },
  { label: '工作日 9:00', value: '0 9 * * 1-5' },
  { label: '每小时', value: '0 * * * *' },
]

const triggerMeta: Record<string, { label: string; cls: string }> = {
  manual: { label: '手动派单', cls: 'tag-info' },
  cron: { label: '定时触发', cls: 'tag-ok' },
  webhook: { label: 'Webhook 事件', cls: 'tag-warn' },
}

const statusMeta: Record<string, { label: string; cls: string }> = {
  pending: { label: '待执行', cls: 'tag-info' },
  running: { label: '执行中', cls: 'tag-primary' },
  waiting_human: { label: '待人工接管', cls: 'tag-warn' },
  completed: { label: '已完成', cls: 'tag-ok' },
  rejected: { label: '已退回', cls: 'tag-danger' },
  failed: { label: '失败', cls: 'tag-danger' },
}

const sourceMeta: Record<string, string> = {
  manual: '手动',
  schedule: '定时',
  webhook: 'Webhook',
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

async function loadAgents() {
  try {
    const rows = await api<any[]>('/api/v1/agents')
    agents.value = rows.map((a) => ({ id: a.id, name: a.name }))
    if (!createForm.value.agent_id && agents.value.length) createForm.value.agent_id = agents.value[0].id
  } catch {
    agents.value = []
  }
}

function openCreate() {
  createOpen.value = true
  if (!agents.value.length) loadAgents()
}

async function createDe() {
  if (!createForm.value.role_name.trim() || !createForm.value.agent_id) {
    ElMessage.warning('请填写岗位名称并选择绑定智能体')
    return
  }
  if (createForm.value.trigger_type === 'cron' && !createForm.value.cron.trim()) {
    ElMessage.warning('请填写 Cron 表达式')
    return
  }
  let inputPayload: Record<string, any> = {}
  if (createForm.value.trigger_type === 'cron' && createForm.value.input_payload.trim()) {
    try {
      inputPayload = JSON.parse(createForm.value.input_payload)
    } catch {
      ElMessage.error('预设输入 Payload 必须是合法 JSON')
      return
    }
  }
  creating.value = true
  try {
    const trigger_config: Record<string, any> = { type: createForm.value.trigger_type }
    if (createForm.value.trigger_type === 'cron') {
      trigger_config.cron = createForm.value.cron.trim()
      trigger_config.input_payload = inputPayload
    }
    const res = await api<any>('/api/v1/de', {
      method: 'POST',
      body: JSON.stringify({
        role_name: createForm.value.role_name.trim(),
        agent_id: createForm.value.agent_id,
        trigger_config,
      }),
    })
    ElMessage.success(`岗位「${res.role_name}」已创建`)
    createOpen.value = false
    createForm.value.role_name = ''
    await load()
    if (createForm.value.trigger_type === 'webhook') await showWebhook(res.id)
  } catch (e: any) {
    ElMessage.error(e.message || '创建失败')
  } finally {
    creating.value = false
  }
}

async function showWebhook(deId: string) {
  try {
    webhookInfo.value = await api<DeWebhookInfo>(`/api/v1/de/${deId}/webhook-info`)
    webhookOpen.value = true
  } catch (e: any) {
    ElMessage.error(e.message || '获取 Webhook 配置失败')
  }
}

async function copyText(text: string) {
  try {
    await navigator.clipboard.writeText(text)
    ElMessage.success('已复制')
  } catch {
    ElMessage.warning('复制失败，请手动选择复制')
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
        <div class="page-sub">关键节点人工确认 · 站内待办续跑</div>
      </div>
      <div class="flex items-center gap-2">
        <span class="tag" :class="checkpointer === 'postgres' ? 'tag-ok' : 'tag-warn'">
          状态持久化：{{ checkpointer === 'postgres' ? '数据库' : '内存（降级）' }}
        </span>
        <span v-if="waitingCount" class="tag tag-danger">{{ waitingCount }} 个待接管</span>
        <button class="btn btn-sm" @click="openCreate"><Icon name="plus" :size="13" /> 新建岗位</button>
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
            <div class="mt-2 flex items-center gap-2 text-[10px] flex-wrap">
              <span class="tag" :class="triggerMeta[d.trigger_config?.type]?.cls || 'tag-info'">
                {{ triggerMeta[d.trigger_config?.type]?.label || '手动派单' }}
              </span>
              <span v-if="d.trigger_config?.type === 'cron'" class="text-ink-3 mono">{{ d.trigger_config.cron }}</span>
              <button
                v-if="d.trigger_config?.type === 'webhook'"
                class="btn btn-sm !py-0.5 !px-1.5"
                @click="showWebhook(d.id)"
              >查看 Webhook</button>
              <span class="tag tag-warn">高风险：{{ d.escalation_rules?.high_risk === 'human_approval' ? '人工确认' : d.escalation_rules?.high_risk || '人工确认' }}</span>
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
              <span class="tag tag-primary !bg-opacity-10">{{ sourceMeta[t.trigger_source] || t.trigger_source }}触发</span>
              <span class="text-[12px] font-medium text-ink mono">{{ t.input_payload?.contract_no || t.id.slice(0, 8) }}</span>
              <span class="text-[10px] text-ink-3 mono">任务号 {{ t.langgraph_thread_id.slice(0, 18) }}…</span>
              <span class="text-[10px] text-ink-3 ml-auto">{{ new Date(t.created_at).toLocaleString('zh-CN') }}</span>
            </div>

            <div v-if="t.status === 'waiting_human'" class="mt-2 rounded-lg bg-amber-50 border border-amber-200 p-2.5">
              <div class="text-[11px] font-medium text-amber-800">等待人工确认，已写入站内待办</div>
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
          命中高风险条款时，任务会自动暂停并进入站内待办，确认后继续执行。
        </div>
      </div>
      <template #footer>
        <button class="btn" @click="dispatchOpen = false">取消</button>
        <button class="btn btn-primary" :disabled="busy" @click="dispatch">{{ busy ? '执行中…' : '派发并执行' }}</button>
      </template>
    </el-dialog>

    <el-dialog v-model="createOpen" title="新建数字员工岗位" width="620px">
      <div class="space-y-3">
        <div class="grid grid-cols-2 gap-3">
          <div>
            <label class="field-label">岗位名称</label>
            <input v-model="createForm.role_name" class="input" placeholder="如：合同巡检专员" />
          </div>
          <div>
            <label class="field-label">绑定智能体</label>
            <select v-model="createForm.agent_id" class="input">
              <option v-for="a in agents" :key="a.id" :value="a.id">{{ a.name }}</option>
            </select>
          </div>
        </div>
        <div>
          <label class="field-label">触发方式</label>
          <div class="grid grid-cols-3 gap-2">
            <button
              v-for="opt in [
                { value: 'manual', label: '手动派单', desc: '页面表单触发' },
                { value: 'cron', label: '定时触发', desc: 'Cron 周期自动跑' },
                { value: 'webhook', label: 'Webhook 事件', desc: '外部系统调用' },
              ]"
              :key="opt.value"
              class="rounded-xl border p-2.5 text-left transition"
              :class="createForm.trigger_type === opt.value ? 'border-primary bg-primary-soft' : 'border-line hover:border-primary'"
              @click="createForm.trigger_type = opt.value as any"
            >
              <div class="text-[12px] font-semibold text-ink">{{ opt.label }}</div>
              <div class="text-[10px] text-ink-3">{{ opt.desc }}</div>
            </button>
          </div>
        </div>
        <template v-if="createForm.trigger_type === 'cron'">
          <div>
            <label class="field-label">Cron 表达式（分 时 日 月 周）</label>
            <div class="flex items-center gap-2">
              <input v-model="createForm.cron" class="input mono" placeholder="0 8 * * *" />
              <button v-for="p in cronPresets" :key="p.value" class="btn btn-sm whitespace-nowrap" @click="createForm.cron = p.value">{{ p.label }}</button>
            </div>
          </div>
          <div>
            <label class="field-label">预设输入 Payload（JSON，定时巡检时的任务入参）</label>
            <textarea v-model="createForm.input_payload" class="textarea mono" rows="4"></textarea>
          </div>
          <div class="rounded-lg bg-emerald-50 border border-emerald-200 p-2.5 text-[11px] text-emerald-800 leading-5">
            到点后系统将按 Cron 周期自动派发任务；命中高风险条款同样会挂起并写入站内待办。
          </div>
        </template>
        <div v-else-if="createForm.trigger_type === 'webhook'" class="rounded-lg bg-amber-50 border border-amber-200 p-2.5 text-[11px] text-amber-800 leading-5">
          创建后自动生成专属调用地址与 HMAC-SHA256 密钥，外部系统（如合同管理系统上传新合同）携带签名调用即可拉起任务。
        </div>
      </div>
      <template #footer>
        <button class="btn" @click="createOpen = false">取消</button>
        <button class="btn btn-primary" :disabled="creating" @click="createDe">{{ creating ? '创建中…' : '创建岗位' }}</button>
      </template>
    </el-dialog>

    <el-dialog v-model="webhookOpen" title="Webhook 调用配置" width="620px">
      <div v-if="webhookInfo" class="space-y-3">
        <div>
          <label class="field-label">调用地址（POST）</label>
          <div class="flex items-center gap-2">
            <input :value="webhookInfo.url" readonly class="input mono" />
            <button class="btn btn-sm" @click="copyText(webhookInfo.url)">复制</button>
          </div>
        </div>
        <div>
          <label class="field-label">签名密钥（仅 owner 与管理员可见）</label>
          <div class="flex items-center gap-2">
            <input :value="webhookInfo.secret" readonly class="input mono" />
            <button class="btn btn-sm" @click="copyText(webhookInfo.secret)">复制</button>
          </div>
        </div>
        <div class="rounded-lg bg-surface-2 border border-line p-2.5 text-[11px] text-ink-2 leading-5">
          <div class="font-semibold text-ink mb-1">调用示例（Python）</div>
          <pre class="mono text-[10.5px] whitespace-pre-wrap">import hmac, hashlib, json, urllib.request
body = json.dumps({"contract_no": "HT-NEW-001", "contract_text": "新上传的合同内容…"}).encode()
sig = "sha256=" + hmac.new(b"{{ webhookInfo.secret }}", body, hashlib.sha256).hexdigest()
req = urllib.request.Request("{{ webhookInfo.url }}", data=body, headers={"Content-Type": "application/json", "X-Signature": sig})
print(urllib.request.urlopen(req).read().decode())</pre>
        </div>
      </div>
      <template #footer>
        <button class="btn btn-primary" @click="webhookOpen = false">知道了</button>
      </template>
    </el-dialog>
  </div>
</template>
