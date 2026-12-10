<script setup lang="ts">
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { api } from '@/api/http'
import type { AgentItem, KnowledgeBase, WorkflowItem } from '@/api/types'
import {
  loadGatewayModels,
  modelOptionLabel,
  normalizeModelValue,
  type GatewayModelOption,
} from '@/utils/gatewayModels'
import Icon from '@/components/Icon.vue'
import ChatPanel from '@/components/ChatPanel.vue'
import KnowledgeBasePicker from '@/components/KnowledgeBasePicker.vue'

const route = useRoute()
const router = useRouter()
const agentId = route.params.id as string

const agent = ref<AgentItem | null>(null)
const loading = ref(true)
const saving = ref(false)
const publishing = ref(false)
const hydrating = ref(true)
const lastSaved = ref<Date | null>(null)
const kbs = ref<KnowledgeBase[]>([])
const workflows = ref<WorkflowItem[]>([])
const boundWorkflow = ref<WorkflowItem | null>(null)
const modelOptions = ref<GatewayModelOption[]>([])

const pickerOpen = ref(false)
const creating = ref(false)
const newWf = ref({ name: '', description: '' })

// —— 版本管理（对比与回滚）——
const versionsOpen = ref(false)
const versions = ref<any[]>([])
const versionsLoading = ref(false)
const compareA = ref<number | null>(null)
const compareB = ref<number | null>(null)
const snapshotA = ref<any>(null)
const snapshotB = ref<any>(null)
const comparing = ref(false)

async function openVersions() {
  versionsOpen.value = true
  versionsLoading.value = true
  snapshotA.value = snapshotB.value = null
  compareA.value = compareB.value = null
  try {
    versions.value = await api<any[]>(`/api/v1/agents/${agentId}/versions`)
    if (versions.value.length >= 2) {
      compareA.value = versions.value[1].version_no
      compareB.value = versions.value[0].version_no
    }
  } catch (e: any) {
    ElMessage.error(e.message || '加载版本失败')
  } finally {
    versionsLoading.value = false
  }
}

async function doCompare() {
  if (compareA.value == null || compareB.value == null) return
  comparing.value = true
  try {
    const [a, b] = await Promise.all([
      api<any>(`/api/v1/agents/${agentId}/versions/${compareA.value}`),
      api<any>(`/api/v1/agents/${agentId}/versions/${compareB.value}`),
    ])
    snapshotA.value = a
    snapshotB.value = b
  } catch (e: any) {
    ElMessage.error(e.message || '加载版本详情失败')
  } finally {
    comparing.value = false
  }
}

async function rollback(v: any) {
  try {
    await ElMessageBox.confirm(
      `回滚到 v${v.version_no} 后，当前生效配置将立即切换为该版本快照（可再次回滚恢复），确认？`,
      '版本回滚',
      { type: 'warning' },
    )
    await api(`/api/v1/agents/${agentId}/versions/${v.version_no}/rollback`, { method: 'POST' })
    ElMessage.success(`已回滚到 v${v.version_no}`)
    await openVersions()
    load()
  } catch (e: any) {
    if (e !== 'cancel') ElMessage.error(e.message || '回滚失败')
  }
}

// 创建工作流：空白 / AI 生成
const wfCreateTab = ref<'blank' | 'ai'>('blank')
const aiWfBrief = ref('')
const aiWfLoading = ref(false)
const aiWfStep = ref('')
const AI_WF_EXAMPLES = [
  {
    label: '制度审核',
    text: '先检索集团制度库，命中有效条款就让大模型审核报销是否超标并回复，没命中就严格拒答并记录知识缺口',
  },
  {
    label: '工艺故障诊断',
    text: '检索工艺知识库判断设备故障，命中就给出维修建议并标注来源，没命中就提示未找到',
  },
]

const form = reactive({
  system_prompt: '',
  model_id: 'auto_route',
  kb_ids: [] as string[],
  opening_statement: '',
})

const isChatflow = computed(() => !!agent.value?.bound_workflow_id)

const variables = computed(() => {
  const nodes = boundWorkflow.value?.dsl?.nodes || []
  const start = nodes.find((n: any) => n.type === 'start')
  return (start?.config?.inputs || []).map((i: any) => ({
    name: i.name,
    type: i.type || 'string',
    required: !!i.required,
  }))
})

const previewDsl = computed(() => (isChatflow.value ? boundWorkflow.value?.dsl || null : null))

// AI 草稿写入 DSL 的推荐问题，用于右侧预览调试区的快捷提问
const suggestions = computed<string[]>(() => {
  const s = (agent.value?.dsl as any)?.suggested_questions
  return Array.isArray(s) ? s.filter((x: any) => typeof x === 'string' && x.trim()) : []
})

let saveTimer: ReturnType<typeof setTimeout> | null = null

function fmtTime(d: Date | null) {
  if (!d) return ''
  return d.toLocaleTimeString('zh-CN', { hour12: false })
}

async function loadBoundWorkflow() {
  const id = agent.value?.bound_workflow_id
  if (!id) {
    boundWorkflow.value = null
    return
  }
  const local = workflows.value.find((w) => w.id === id)
  if (local) {
    boundWorkflow.value = local
    return
  }
  try {
    boundWorkflow.value = await api<WorkflowItem>(`/api/v1/workflows/${id}`)
  } catch {
    boundWorkflow.value = null
  }
}

onMounted(async () => {
  loadGatewayModels().then((payload) => (modelOptions.value = payload.models))
  try {
    const [a, k, w] = await Promise.all([
      api<AgentItem>(`/api/v1/agents/${agentId}`),
      api<KnowledgeBase[]>('/api/v1/kb/knowledge-bases'),
      api<WorkflowItem[]>('/api/v1/workflows?scope=importable'),
    ])
    agent.value = a
    kbs.value = k
    workflows.value = w
    form.system_prompt = a.system_prompt || ''
    form.model_id = normalizeModelValue(a.model_id)
    form.kb_ids = [...(a.kb_ids || [])]
    form.opening_statement = a.opening_statement || ''
    await loadBoundWorkflow()
  } catch (e: any) {
    ElMessage.error(e.message || '加载智能体失败')
    router.push('/studio/agents')
  } finally {
    loading.value = false
    setTimeout(() => (hydrating.value = false), 0)
  }
})

watch(
  form,
  () => {
    if (hydrating.value || !agent.value) return
    if (saveTimer) clearTimeout(saveTimer)
    saveTimer = setTimeout(() => save(), 800)
  },
  { deep: true },
)

async function save() {
  if (!agent.value) return
  saving.value = true
  try {
    agent.value = await api<AgentItem>(`/api/v1/agents/${agent.value.id}`, {
      method: 'PUT',
      body: JSON.stringify({
        system_prompt: form.system_prompt,
        model_id: form.model_id,
        kb_ids: form.kb_ids,
        opening_statement: form.opening_statement,
      }),
    })
    await loadBoundWorkflow()
    lastSaved.value = new Date()
  } catch (e: any) {
    ElMessage.error(e.message || '保存失败')
  } finally {
    saving.value = false
  }
}

async function publish() {
  if (!agent.value) return
  publishing.value = true
  try {
    await save()
    agent.value = await api<AgentItem>(`/api/v1/agents/${agent.value.id}/publish`, { method: 'POST' })
    ElMessage.success('已发布，可在员工端与内部市场使用')
  } catch (e: any) {
    ElMessage.error(e.message || '发布失败')
  } finally {
    publishing.value = false
  }
}

const kbPickerOpen = ref(false)
const selectedKbs = computed(() => kbs.value.filter((k) => form.kb_ids.includes(k.id)))

function removeKb(id: string) {
  form.kb_ids = form.kb_ids.filter((k) => k !== id)
}

function onKbCreated(kb: KnowledgeBase) {
  if (!kbs.value.some((k) => k.id === kb.id)) kbs.value = [kb, ...kbs.value]
}

async function attachWorkflow(wf: WorkflowItem) {
  if (!agent.value) return
  try {
    agent.value = await api<AgentItem>(`/api/v1/agents/${agent.value.id}`, {
      method: 'PUT',
      body: JSON.stringify({ bound_workflow_id: wf.id }),
    })
    await loadBoundWorkflow()
    pickerOpen.value = false
    ElMessage.success(`已挂载「${wf.name}」，切换为单 Agent（对话流模式）`)
  } catch (e: any) {
    ElMessage.error(e.message || '挂载失败')
  }
}

async function unbindWorkflow() {
  if (!agent.value) return
  try {
    await ElMessageBox.confirm('解绑后将回到自主规划模式，当前对话流配置会保留在工作流库中。', '解绑工作流', {
      confirmButtonText: '解绑',
      cancelButtonText: '取消',
    })
  } catch {
    return
  }
  try {
    agent.value = await api<AgentItem>(`/api/v1/agents/${agent.value.id}`, {
      method: 'PUT',
      body: JSON.stringify({ bound_workflow_id: '' }),
    })
    boundWorkflow.value = null
    ElMessage.success('已解绑，回到自主规划模式')
  } catch (e: any) {
    ElMessage.error(e.message || '解绑失败')
  }
}

async function createWorkflow() {
  if (!newWf.value.name.trim()) {
    ElMessage.warning('请输入工作流名称')
    return
  }
  creating.value = true
  try {
    const wf = await api<WorkflowItem>('/api/v1/workflows', {
      method: 'POST',
      body: JSON.stringify({
        name: newWf.value.name.trim(),
        description: newWf.value.description,
      }),
    })
    pickerOpen.value = false
    newWf.value = { name: '', description: '' }
    ElMessage.success('已创建工作流画布')
    router.push(`/studio/workflows/${wf.id}`)
  } catch (e: any) {
    ElMessage.error(e.message || '创建工作流失败')
  } finally {
    creating.value = false
  }
}

async function aiGenerateWorkflow() {
  if (aiWfBrief.value.trim().length < 2) {
    ElMessage.warning('请用一句话描述工作流逻辑')
    return
  }
  aiWfLoading.value = true
  const steps = ['正在拆解节点…', '正在校验连线…', '正在自动排版…']
  let idx = 0
  aiWfStep.value = steps[0]
  const timer = setInterval(() => {
    idx = (idx + 1) % steps.length
    aiWfStep.value = steps[idx]
  }, 1200)
  try {
    const res = await api<any>('/api/v1/workflows/ai-generate', {
      method: 'POST',
      body: JSON.stringify({
        name: newWf.value.name.trim() || undefined,
        requirement: aiWfBrief.value.trim(),
      }),
    })
    pickerOpen.value = false
    aiWfBrief.value = ''
    ElMessage.success('已生成工作流，进入画布')
    router.push(`/studio/workflows/${res.workflow_id}`)
  } catch (e: any) {
    ElMessage.error(e.message || 'AI 生成工作流失败')
  } finally {
    clearInterval(timer)
    aiWfLoading.value = false
    aiWfStep.value = ''
  }
}

async function setMode(mode: 'autonomous' | 'chatflow') {
  if (mode === 'chatflow') {
    if (!isChatflow.value) pickerOpen.value = true
    return
  }
  if (isChatflow.value) await unbindWorkflow()
}

function openCanvas() {
  if (agent.value?.bound_workflow_id) router.push(`/studio/workflows/${agent.value.bound_workflow_id}`)
}

function goBack() {
  router.push('/studio/agents')
}
</script>

<template>
  <div v-loading="loading" class="h-[calc(100vh-58px)] flex flex-col min-h-0 bg-surface-2">
    <!-- 顶部栏 -->
    <div class="h-[56px] flex-none bg-white border-b border-line px-4 flex items-center justify-between">
      <div class="flex items-center gap-2.5 min-w-0">
        <button class="btn btn-sm btn-ghost !px-2" @click="goBack"><Icon name="arrow" :size="15" /></button>
        <div
          class="w-8 h-8 rounded-lg flex items-center justify-center text-white flex-none"
          :class="isChatflow ? 'bg-gradient-to-br from-emerald-500 to-teal-500' : 'bg-gradient-to-br from-indigo-500 to-violet-500'"
        >
          <Icon :name="agent?.icon || (isChatflow ? 'flow' : 'bot')" :size="15" />
        </div>
        <div class="min-w-0">
          <div class="text-[13px] font-semibold text-ink truncate">{{ agent?.name || '智能体' }}</div>
          <div class="text-[10px] text-ink-3">
            {{ saving ? '保存中…' : lastSaved ? `自动保存于 ${fmtTime(lastSaved)}` : '修改后自动保存' }}
            · v{{ agent?.version }}
          </div>
        </div>
      </div>

      <div class="flex items-center gap-2">
        <div class="flex items-center gap-1 p-0.5 rounded-lg bg-surface-2">
          <button
            class="px-2.5 py-1 rounded-md text-[11.5px] font-medium transition"
            :class="!isChatflow ? 'bg-white text-primary shadow-sm' : 'text-ink-3'"
            @click="setMode('autonomous')"
          >
            自主规划模式
          </button>
          <button
            class="px-2.5 py-1 rounded-md text-[11.5px] font-medium transition"
            :class="isChatflow ? 'bg-white text-emerald-600 shadow-sm' : 'text-ink-3'"
            @click="setMode('chatflow')"
          >
            单 Agent（对话流模式）
          </button>
        </div>
        <span class="tag" :class="agent?.status === 'published' ? 'tag-ok' : 'tag-warn'">
          {{ agent?.status === 'published' ? '已发布' : '草稿' }}
        </span>
        <button class="btn btn-sm" :disabled="saving" @click="save()">
          <Icon name="save" :size="14" /> 保存
        </button>
        <button class="btn btn-sm" @click="openVersions">
          <Icon name="layers" :size="13" /> 版本
        </button>
        <button class="btn btn-sm btn-primary" :disabled="publishing" @click="publish">
          <Icon name="play" :size="13" /> 发布
        </button>
      </div>
    </div>

    <!-- 形态 A：自主规划（三栏） -->
    <div v-if="!isChatflow" class="flex-1 min-h-0 flex gap-3 p-3">
      <aside class="w-[300px] flex-none bg-white border border-line rounded-xl flex flex-col min-h-0">
        <div class="px-4 py-3 border-b border-line">
          <div class="text-[12.5px] font-semibold text-ink flex items-center gap-1.5">
            <Icon name="spark" :size="14" /> 人设与回复逻辑
          </div>
          <div class="text-[10.5px] text-ink-3 mt-0.5">定义角色边界、语气与拒答策略</div>
        </div>
        <div class="flex-1 min-h-0 p-3">
          <textarea
            v-model="form.system_prompt"
            class="w-full h-full resize-none rounded-lg border border-line p-3 text-[12px] leading-6 outline-none focus:border-indigo-300"
            placeholder="例如：你是设备维修专家，只依据工艺知识库作答；无命中时必须拒答并说明已登记知识缺口。"
          ></textarea>
        </div>
      </aside>

      <section class="flex-1 min-w-0 bg-white border border-line rounded-xl flex flex-col min-h-0">
        <div class="px-4 py-3 border-b border-line">
          <div class="text-[12.5px] font-semibold text-ink flex items-center gap-1.5">
            <Icon name="layers" :size="14" /> 编排配置
          </div>
          <div class="text-[10.5px] text-ink-3 mt-0.5">模型、工作流挂载、知识库与开场白</div>
        </div>
        <div class="flex-1 min-h-0 overflow-y-auto p-4 space-y-5">
          <div>
            <label class="field-label">模型选择</label>
            <select v-model="form.model_id" class="input">
              <option
                v-for="m in modelOptions"
                :key="m.value"
                :value="m.value"
                :disabled="!m.available"
              >
                {{ modelOptionLabel(m) }}
              </option>
            </select>
          </div>

          <div>
            <div class="flex items-center justify-between mb-2">
              <label class="field-label !mb-0">工作流 / 对话流</label>
              <button class="btn btn-sm btn-ghost" @click="pickerOpen = true"><Icon name="plus" :size="12" /> 工作流</button>
            </div>
            <div class="rounded-xl border border-dashed border-line bg-surface-2 p-3">
              <div class="text-[11.5px] text-ink-2">尚未挂载工作流</div>
              <div class="text-[10.5px] text-ink-3 mt-1 leading-5">
                挂载后自动切换为「单 Agent（对话流模式）」，按画布节点顺序确定性执行。
              </div>
              <button class="btn btn-sm mt-2.5" @click="pickerOpen = true"><Icon name="plus" :size="12" /> 添加工作流</button>
            </div>
          </div>

          <div>
            <div class="flex items-center justify-between mb-2">
              <label class="field-label !mb-0">知识库</label>
              <button class="btn btn-sm btn-ghost" @click="kbPickerOpen = true">
                <Icon name="plus" :size="12" /> 选择知识库
              </button>
            </div>
            <div class="rounded-lg border border-line p-2 min-h-[48px] flex flex-wrap gap-1.5">
              <span
                v-for="kb in selectedKbs"
                :key="kb.id"
                class="tag tag-info inline-flex items-center gap-1 max-w-full"
              >
                <span class="truncate">{{ kb.name }}</span>
                <span class="opacity-60 flex-none">{{ kb.classification }}</span>
                <button class="flex-none hover:text-danger" @click="removeKb(kb.id)">
                  <Icon name="close" :size="10" />
                </button>
              </span>
              <span v-if="!form.kb_ids.length" class="text-[11px] text-ink-3">
                未选择知识库，点击右上角「选择知识库」可从现有库选择或新建
              </span>
            </div>
          </div>

          <div>
            <label class="field-label">开场白</label>
            <textarea
              v-model="form.opening_statement"
              class="textarea"
              rows="3"
              placeholder="用户进入对话时展示的第一句话"
            ></textarea>
          </div>
        </div>
      </section>

      <aside class="w-[400px] flex-none bg-white border border-line rounded-xl flex flex-col min-h-0">
        <div class="px-4 py-3 border-b border-line flex items-center justify-between">
          <div class="text-[12.5px] font-semibold text-ink flex items-center gap-1.5">
            <Icon name="chat" :size="14" /> 预览与调试
          </div>
          <span class="text-[10px] text-ink-3">实时预览</span>
        </div>
        <div v-if="agent" class="flex-1 min-h-0">
          <ChatPanel
            :key="agent.id"
            :agent-id="agent.id"
            :agent-name="agent.name"
            :dsl="previewDsl"
            :suggestions="suggestions.length ? suggestions : undefined"
            :height="'100%'"
          />
        </div>
      </aside>
    </div>

    <!-- 形态 B：单 Agent（对话流模式，两栏） -->
    <div v-else class="flex-1 min-h-0 flex gap-3 p-3">
      <aside class="w-[380px] flex-none bg-white border border-line rounded-xl flex flex-col min-h-0">
        <div class="px-4 py-3 border-b border-line">
          <div class="text-[12.5px] font-semibold text-ink flex items-center gap-1.5">
            <Icon name="flow" :size="14" /> 已绑定对话流
          </div>
          <div class="text-[10.5px] text-ink-3 mt-0.5">点击卡片进入工作流画布编辑</div>
        </div>
        <div class="flex-1 min-h-0 overflow-y-auto p-3 space-y-4">
          <button
            class="w-full text-left rounded-xl border border-emerald-200 bg-gradient-to-br from-emerald-50 to-teal-50 p-3.5 hover:shadow-md transition"
            @click="openCanvas"
          >
            <div class="flex items-start justify-between gap-2">
              <div class="min-w-0">
                <div class="text-[13px] font-semibold text-ink truncate">{{ boundWorkflow?.name || '工作流' }}</div>
                <div class="text-[10.5px] text-ink-3 mt-1 leading-5 line-clamp-2">
                  {{ boundWorkflow?.description || '暂无描述' }}
                </div>
              </div>
              <span class="tag" :class="boundWorkflow?.status === 'published' ? 'tag-ok' : 'tag-warn'">
                {{ boundWorkflow?.status === 'published' ? '已发布' : '草稿' }}
              </span>
            </div>
            <div class="flex items-center gap-3 mt-3 text-[10px] text-ink-3">
              <span class="inline-flex items-center gap-1"><Icon name="layers" :size="11" /> {{ boundWorkflow?.node_count || 0 }} 节点</span>
              <span class="inline-flex items-center gap-1"><Icon name="branch" :size="11" /> {{ boundWorkflow?.edge_count || 0 }} 连线</span>
              <span class="ml-auto text-emerald-600 inline-flex items-center gap-1">
                编辑画布 <Icon name="arrow" :size="11" />
              </span>
            </div>
          </button>

          <div class="flex items-center gap-2">
            <button class="btn btn-sm flex-1" @click="pickerOpen = true"><Icon name="refresh" :size="12" /> 更换工作流</button>
            <button class="btn btn-sm flex-1" @click="unbindWorkflow"><Icon name="close" :size="12" /> 解绑</button>
          </div>

          <div>
            <div class="text-[11.5px] font-semibold text-ink mb-2 flex items-center gap-1.5">
              <Icon name="variable" :size="13" /> 变量列表
            </div>
            <div class="rounded-lg border border-line divide-y divide-line overflow-hidden">
              <div v-for="v in variables" :key="v.name" class="flex items-center gap-2 px-3 py-2 text-[11.5px]">
                <span class="mono text-ink">{{ v.name }}</span>
                <span class="tag tag-info">{{ v.type }}</span>
                <span v-if="v.required" class="tag tag-warn ml-auto">必填</span>
              </div>
              <div v-if="!variables.length" class="px-3 py-4 text-[11px] text-slate-400">该工作流开始节点未定义输入变量</div>
            </div>
          </div>

          <div>
            <label class="field-label">模型选择（节点未指定时生效）</label>
            <select v-model="form.model_id" class="input">
              <option
                v-for="m in modelOptions"
                :key="m.value"
                :value="m.value"
                :disabled="!m.available"
              >
                {{ modelOptionLabel(m) }}
              </option>
            </select>
          </div>

          <div>
            <div class="flex items-center justify-between mb-2">
              <label class="field-label !mb-0">知识库（节点未指定时生效）</label>
              <button class="btn btn-sm btn-ghost" @click="kbPickerOpen = true">
                <Icon name="plus" :size="12" /> 选择知识库
              </button>
            </div>
            <div class="rounded-lg border border-line p-2 min-h-[44px] flex flex-wrap gap-1.5">
              <span
                v-for="kb in selectedKbs"
                :key="kb.id"
                class="tag tag-info inline-flex items-center gap-1 max-w-full"
              >
                <span class="truncate">{{ kb.name }}</span>
                <span class="opacity-60 flex-none">{{ kb.classification }}</span>
                <button class="flex-none hover:text-danger" @click="removeKb(kb.id)">
                  <Icon name="close" :size="10" />
                </button>
              </span>
              <span v-if="!form.kb_ids.length" class="text-[11px] text-ink-3">
                未选择知识库；对话流内的知识检索节点若已单独挂载，以节点配置为准
              </span>
            </div>
          </div>

          <div>
            <label class="field-label">开场白</label>
            <textarea v-model="form.opening_statement" class="textarea" rows="3" placeholder="用户进入对话时展示的第一句话"></textarea>
          </div>
        </div>
      </aside>

      <aside class="flex-1 min-w-0 bg-white border border-line rounded-xl flex flex-col min-h-0">
        <div class="px-4 py-3 border-b border-line flex items-center justify-between">
          <div class="text-[12.5px] font-semibold text-ink flex items-center gap-1.5">
            <Icon name="chat" :size="14" /> 预览与调试
          </div>
          <span class="text-[10px] text-ink-3">对话流按画布顺序执行</span>
        </div>
        <div v-if="agent" class="flex-1 min-h-0">
          <ChatPanel
            :key="agent.id + '-flow'"
            :agent-id="agent.id"
            :agent-name="agent.name"
            :dsl="previewDsl"
            :height="'100%'"
          />
        </div>
      </aside>
    </div>

    <!-- 添加 / 创建工作流弹窗 -->
    <el-dialog v-model="pickerOpen" title="添加工作流" width="720px">
      <div class="grid grid-cols-[240px_1fr] gap-4 min-h-[320px]">
        <div class="border-r border-line pr-4">
          <div class="flex items-center gap-1 p-1 rounded-lg bg-surface-2 mb-3">
            <button class="flex-1 py-1.5 rounded-md text-[12px] font-medium transition" :class="wfCreateTab === 'blank' ? 'bg-white text-primary shadow-sm' : 'text-ink-3'" @click="wfCreateTab = 'blank'">空白创建</button>
            <button class="flex-1 py-1.5 rounded-md text-[12px] font-medium transition" :class="wfCreateTab === 'ai' ? 'bg-white text-primary shadow-sm' : 'text-ink-3'" @click="wfCreateTab = 'ai'">✨ AI 生成</button>
          </div>
          <template v-if="wfCreateTab === 'blank'">
            <div class="text-[10.5px] text-ink-3 leading-5 mb-3">新建空白画布（默认含开始 / 结束节点）</div>
            <div class="space-y-2">
              <input v-model="newWf.name" class="input" placeholder="工作流名称" />
              <textarea v-model="newWf.description" class="textarea" rows="3" placeholder="描述（可选）"></textarea>
              <button class="btn btn-primary w-full" :disabled="creating" @click="createWorkflow">
                <Icon name="plus" :size="13" /> {{ creating ? '创建中…' : '创建并进入画布' }}
              </button>
            </div>
          </template>
          <template v-else>
            <input v-model="newWf.name" class="input mb-2" placeholder="工作流名称（可选）" />
            <textarea v-model="aiWfBrief" class="textarea" rows="5" placeholder="描述流程逻辑，例如：先检索集团制度库，命中就让大模型审核并回复，没命中就拒答并记录知识缺口"></textarea>
            <div class="flex flex-wrap gap-1.5 mt-2">
              <button v-for="ex in AI_WF_EXAMPLES" :key="ex.label" class="text-[11px] px-2.5 py-1 rounded-full border border-line bg-white hover:border-indigo-300 hover:text-primary transition" @click="aiWfBrief = ex.text">{{ ex.label }}</button>
            </div>
            <button class="btn btn-primary w-full mt-3" :disabled="aiWfLoading" @click="aiGenerateWorkflow">
              {{ aiWfLoading ? (aiWfStep || 'AI 生成中…') : '✨ AI 生成工作流' }}
            </button>
          </template>
        </div>
        <div class="min-w-0">
          <div class="flex items-center justify-between mb-2">
            <div class="text-[12px] font-semibold text-ink">本部门 / 已发布工作流</div>
            <span class="text-[10px] text-ink-3">共 {{ workflows.length }} 个</span>
          </div>
          <div class="max-h-[340px] overflow-y-auto space-y-2 pr-1">
            <div
              v-for="wf in workflows"
              :key="wf.id"
              class="rounded-lg border border-line p-3 flex items-center gap-3 hover:border-indigo-300 transition"
            >
              <div class="w-8 h-8 rounded-lg bg-indigo-50 text-primary flex items-center justify-center flex-none">
                <Icon name="flow" :size="15" />
              </div>
              <div class="min-w-0 flex-1">
                <div class="text-[12.5px] font-medium text-ink truncate">{{ wf.name }}</div>
                <div class="text-[10px] text-ink-3 truncate">
                  {{ wf.node_count }} 节点 · {{ wf.status === 'published' ? '已发布' : '草稿' }} ·
                  {{ wf.description || '暂无描述' }}
                </div>
              </div>
              <button
                class="btn btn-sm btn-soft flex-none"
                :disabled="wf.id === agent?.bound_workflow_id"
                @click="attachWorkflow(wf)"
              >
                {{ wf.id === agent?.bound_workflow_id ? '已添加' : '添加' }}
              </button>
            </div>
            <div v-if="!workflows.length" class="empty">暂无可用工作流，可在左侧新建</div>
          </div>
        </div>
      </div>
    </el-dialog>

    <KnowledgeBasePicker
      v-model:visible="kbPickerOpen"
      v-model="form.kb_ids"
      :kbs="kbs"
      @created="onKbCreated"
    />

    <el-drawer v-model="versionsOpen" title="版本管理与回滚" size="640px">
      <div v-loading="versionsLoading" class="space-y-4">
        <div class="card !shadow-none">
          <div class="text-[12px] font-semibold text-ink mb-2.5">版本历史</div>
          <div
            v-for="v in versions"
            :key="v.id"
            class="flex items-center justify-between px-3 py-2.5 rounded-lg border border-line mb-1.5"
          >
            <div class="min-w-0">
              <div class="flex items-center gap-1.5">
                <span class="text-[12px] font-semibold text-ink mono">v{{ v.version_no }}</span>
                <span v-if="v.is_current" class="tag tag-ok">当前生效</span>
                <span v-if="v.has_custom_code" class="tag tag-warn">含自定义代码</span>
              </div>
              <div class="text-[10px] text-ink-3 mt-0.5">
                {{ v.mounted_kb_count }} 知识库 · {{ v.mounted_tool_count }} 工具 · 密级 {{ v.max_classification }}
                {{ v.created_at ? ' · ' + new Date(v.created_at).toLocaleString('zh-CN') : '' }}
              </div>
            </div>
            <button class="btn btn-sm" :disabled="v.is_current" @click="rollback(v)">
              {{ v.is_current ? '当前版本' : '回滚到此' }}
            </button>
          </div>
          <div v-if="!versions.length" class="empty !py-6">暂无版本记录</div>
        </div>

        <div class="card !shadow-none" v-if="versions.length >= 2">
          <div class="text-[12px] font-semibold text-ink mb-2.5">版本对比</div>
          <div class="flex items-center gap-2 mb-3">
            <select v-model.number="compareA" class="input !w-28">
              <option v-for="v in versions" :key="v.id" :value="v.version_no">v{{ v.version_no }}</option>
            </select>
            <span class="text-ink-3 text-[11px]">对比</span>
            <select v-model.number="compareB" class="input !w-28">
              <option v-for="v in versions" :key="v.id" :value="v.version_no">v{{ v.version_no }}</option>
            </select>
            <button class="btn btn-sm btn-primary" :disabled="comparing || compareA === compareB" @click="doCompare">
              {{ comparing ? '对比中…' : '对比' }}
            </button>
          </div>
          <div v-if="snapshotA && snapshotB" class="grid grid-cols-2 gap-3">
            <div>
              <div class="text-[11px] font-semibold text-ink-2 mb-1.5 mono">v{{ snapshotA.version_no }}</div>
              <pre class="text-[10px] mono bg-surface-2 rounded-lg p-2.5 max-h-[320px] overflow-auto whitespace-pre-wrap">{{ JSON.stringify(snapshotA.dsl, null, 1) }}</pre>
            </div>
            <div>
              <div class="text-[11px] font-semibold text-primary mb-1.5 mono">v{{ snapshotB.version_no }}</div>
              <pre class="text-[10px] mono bg-surface-2 rounded-lg p-2.5 max-h-[320px] overflow-auto whitespace-pre-wrap">{{ JSON.stringify(snapshotB.dsl, null, 1) }}</pre>
            </div>
          </div>
          <div v-else class="text-[11px] text-ink-3">选择两个版本点击「对比」查看 DSL 差异。</div>
        </div>
      </div>
    </el-drawer>
  </div>
</template>
