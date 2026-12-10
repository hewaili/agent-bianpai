<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { VueFlow, Handle, Position, MarkerType, useVueFlow } from '@vue-flow/core'
import { Background } from '@vue-flow/background'
import { Controls } from '@vue-flow/controls'
import { MiniMap } from '@vue-flow/minimap'
import { api, streamWorkflow, type SseEvent } from '@/api/http'
import type { KnowledgeBase, WorkflowItem, WorkflowTestSet } from '@/api/types'
import { FLOW_NODE_TYPES, defaultConfig, nodeMeta } from '@/constants/nodes'
import { migrateNodeConfig, typeLabel } from '@/utils/workflowVars'
import Icon from '@/components/Icon.vue'
import NodeInspector from '@/views/studio/NodeInspector.vue'

const route = useRoute()
const router = useRouter()
const workflowId = route.params.id as string

const { zoomIn, zoomOut, fitView, getViewport, screenToFlowCoordinate } = useVueFlow()

const wf = ref<WorkflowItem | null>(null)
const kbs = ref<KnowledgeBase[]>([])
const loading = ref(true)
const hydrating = ref(true)
const saving = ref(false)
const publishing = ref(false)
const lastSaved = ref<Date | null>(null)
const wfName = ref('')
const zoomPct = ref(100)

const flowNodes = ref<any[]>([])
const flowEdges = ref<any[]>([])
const selectedId = ref<string | null>(null)
const counter = ref(1)
const nodeMenuOpen = ref(false)

interface RunState {
  status: 'running' | 'success' | 'failed'
  duration_ms?: number
  inputs?: any
  outputs?: any
  error?: string
  expanded: boolean
}
const runStates = ref<Record<string, RunState>>({})
const runOpen = ref(false)
const runForm = ref<Record<string, any>>({})
const runReply = ref('')
const running = ref(false)
let controller: AbortController | null = null

const testSets = ref<WorkflowTestSet[]>([])
const selectedTestSetId = ref('')
const setMenuOpen = ref(false)
const setEditorOpen = ref(false)
const savingSet = ref(false)
const setEditor = ref({ id: '', name: '', description: '', expected: '' })
const uploadingVar = ref('')
const expectedResult = ref<{
  keywords: string[]
  matched: string[]
  hit: boolean
} | null>(null)

const EDGE_OPTIONS = {
  type: 'smoothstep',
  animated: true,
  style: { stroke: '#94a3b8' },
  markerEnd: MarkerType.ArrowClosed,
}

const prefixMap: Record<string, string> = {
  start: 'start',
  kb_retrieve: 'kb',
  tool_call: 'tool',
  code_python: 'code',
  llm: 'llm',
  condition: 'cond',
  assign: 'assign',
  input: 'input',
  output: 'output',
  reply: 'reply',
  end: 'end',
}

const selectedNode = computed(() => flowNodes.value.find((n) => n.id === selectedId.value) || null)

const selectedTestSet = computed(
  () => testSets.value.find((t) => t.id === selectedTestSetId.value) || null,
)

/** 开始节点声明的输入变量，决定试运行表单字段 */
const startVars = computed(() => {
  const start = flowNodes.value.find((n) => n.data?.nodeType === 'start')
  return (start?.data?.config?.inputs || [])
    .filter((i: any) => i?.name)
    .map((i: any) => ({ name: i.name as string, type: (i.type || 'string') as string, required: !!i.required }))
})

const testSetKey = computed(() => `lingshu_wf_test_set_${workflowId}`)

function ensureRunForm() {
  const next: Record<string, any> = { ...runForm.value }
  for (const v of startVars.value) {
    if (!(v.name in next)) next[v.name] = ''
  }
  if (!startVars.value.length && !('query' in next)) next.query = ''
  runForm.value = next
}

function applyTestSet(id: string) {
  selectedTestSetId.value = id
  if (id) localStorage.setItem(testSetKey.value, id)
  else localStorage.removeItem(testSetKey.value)
  const ts = testSets.value.find((t) => t.id === id)
  if (!ts) return
  const next: Record<string, any> = {}
  for (const v of startVars.value) next[v.name] = ts.inputs_json?.[v.name] ?? ''
  for (const [k, val] of Object.entries(ts.inputs_json || {})) {
    if (!(k in next)) next[k] = val
  }
  runForm.value = next
}

// —— L-06 评测报告 ——
const evalOpen = ref(false)
const evaluating = ref(false)
const evalReport = ref<any>(null)

async function runEvaluate() {
  if (!testSets.value.length) {
    ElMessage.warning('尚无测试集，请先新建测试集')
    return
  }
  evaluating.value = true
  try {
    evalReport.value = await api<any>(`/api/v1/workflows/${workflowId}/evaluate`, { method: 'POST' })
    evalOpen.value = true
  } catch (e: any) {
    ElMessage.error(e.message || '评测失败')
  } finally {
    evaluating.value = false
  }
}

async function loadTestSets() {
  try {
    testSets.value = await api<WorkflowTestSet[]>(`/api/v1/workflows/${workflowId}/test-sets`)
    const remembered = localStorage.getItem(testSetKey.value)
    if (remembered && testSets.value.some((t) => t.id === remembered)) {
      applyTestSet(remembered)
    } else if (remembered) {
      selectedTestSetId.value = ''
    }
  } catch {
    /* 测试集加载失败不影响画布编辑 */
  }
}

/** 按开始节点变量类型整理表单值 */
function buildRunInputs() {
  const out: Record<string, any> = {}
  for (const v of startVars.value) {
    let val = runForm.value[v.name]
    if (val === undefined) continue
    if (v.type === 'number' && String(val).trim() !== '') val = Number(val)
    else if (v.type === 'boolean') val = val === true || val === 'true'
    out[v.name] = val
  }
  for (const [k, val] of Object.entries(runForm.value)) {
    if (!(k in out)) out[k] = val
  }
  return out
}

function scalarText(v: any): string {
  if (v === null || v === undefined) return ''
  if (typeof v === 'object') return String(v.text || v.name || '')
  return String(v)
}

function resolveRunQuery() {
  const inputs = buildRunInputs()
  const q = scalarText(inputs.query).trim()
  if (q) return q
  const first = Object.values(inputs).find((v) => scalarText(v).trim())
  if (first !== undefined) return scalarText(first)
  return selectedTestSet.value?.name || '试运行'
}

async function onRunFile(varName: string, e: Event) {
  const el = e.target as HTMLInputElement
  const file = el.files?.[0]
  el.value = ''
  if (!file) return
  uploadingVar.value = varName
  try {
    const form = new FormData()
    form.append('file', file)
    const res = await api<any>('/api/v1/kb/files/upload', { method: 'POST', body: form })
    runForm.value = { ...runForm.value, [varName]: res }
    ElMessage.success(`已解析 ${res.name}（${res.char_count} 字）`)
  } catch (err: any) {
    ElMessage.error(err.message || '文件上传失败')
  } finally {
    uploadingVar.value = ''
  }
}

function clearRunFile(varName: string) {
  runForm.value = { ...runForm.value, [varName]: null }
}

function openNewSet() {
  ensureRunForm()
  setEditor.value = {
    id: '',
    name: selectedTestSet.value ? `${selectedTestSet.value.name} 副本` : `${wfName.value} 测试集`,
    description: selectedTestSet.value?.description || '',
    expected: (selectedTestSet.value?.expected_keywords || []).join(', '),
  }
  setEditorOpen.value = true
}

function openEditSet() {
  const ts = selectedTestSet.value
  if (!ts) return
  applyTestSet(ts.id)
  setEditor.value = {
    id: ts.id,
    name: ts.name,
    description: ts.description || '',
    expected: (ts.expected_keywords || []).join(', '),
  }
  setEditorOpen.value = true
}

function splitKeywords(raw: string) {
  return raw
    .split(/[,，\s]+/)
    .map((k) => k.trim())
    .filter(Boolean)
}

async function saveTestSet() {
  if (!setEditor.value.name.trim()) {
    ElMessage.warning('请输入测试集名称')
    return
  }
  savingSet.value = true
  try {
    const payload = {
      name: setEditor.value.name.trim(),
      description: setEditor.value.description,
      inputs_json: buildRunInputs(),
      expected_keywords: splitKeywords(setEditor.value.expected),
    }
    let saved: WorkflowTestSet
    if (setEditor.value.id) {
      saved = await api<WorkflowTestSet>(
        `/api/v1/workflows/${workflowId}/test-sets/${setEditor.value.id}`,
        { method: 'PUT', body: JSON.stringify(payload) },
      )
    } else {
      saved = await api<WorkflowTestSet>(`/api/v1/workflows/${workflowId}/test-sets`, {
        method: 'POST',
        body: JSON.stringify(payload),
      })
    }
    await loadTestSets()
    applyTestSet(saved.id)
    setEditorOpen.value = false
    ElMessage.success('测试集已保存')
  } catch (e: any) {
    ElMessage.error(e.message || '保存测试集失败')
  } finally {
    savingSet.value = false
  }
}

async function deleteTestSet() {
  const ts = selectedTestSet.value
  if (!ts) return
  try {
    await ElMessageBox.confirm(`确定删除测试集「${ts.name}」？`, '删除测试集', {
      confirmButtonText: '删除',
      cancelButtonText: '取消',
    })
  } catch {
    return
  }
  try {
    await api(`/api/v1/workflows/${workflowId}/test-sets/${ts.id}`, { method: 'DELETE' })
    runForm.value = {}
    selectedTestSetId.value = ''
    localStorage.removeItem(testSetKey.value)
    await loadTestSets()
    setMenuOpen.value = false
    ElMessage.success('已删除')
  } catch (e: any) {
    ElMessage.error(e.message || '删除失败')
  }
}

function nodeSummary(node: any) {
  const c = node.data.config || {}
  switch (node.data.nodeType) {
    case 'start':
      return `${(c.inputs || []).length} 个输入变量`
    case 'kb_retrieve':
      return `${(c.kb_ids || []).length} 个知识库 · Top${c.top_k || 5}`
    case 'llm':
      return (c.system_prompt || '未配置提示词').slice(0, 20)
    case 'condition':
      return `${(c.branches || []).length} 个分支`
    case 'code_python':
      return `超时 ${c.timeout_sec || 5}s · 无网沙箱`
    case 'input':
      return `${(c.inputs || []).length} 个输入变量`
    case 'output':
      return (c.message_template || '').slice(0, 20) || '空消息'
    case 'reply':
      return (c.content_template || '').slice(0, 20) || '空模板'
    case 'end':
      return '流程结束'
    default:
      return ''
  }
}

function hydrate(dsl: any) {
  hydrating.value = true
  const nodes = (dsl?.nodes || []).map((n: any) => {
    const config = JSON.parse(JSON.stringify(n.config || {}))
    migrateNodeConfig(n.type, config)
    return {
      id: n.id,
      type: 'lingshu',
      position: n.position || { x: 120, y: 160 },
      data: {
        nodeType: n.type,
        label: n.label || nodeMeta(n.type).label,
        config,
      },
    }
  })
  const edges = (dsl?.edges || []).map((e: any, i: number) => ({
    id: `edge_${i}_${e.source}_${e.target}_${e.sourceHandle || ''}`,
    source: e.source,
    target: e.target,
    sourceHandle: e.sourceHandle,
    ...EDGE_OPTIONS,
  }))
  flowNodes.value = nodes
  flowEdges.value = edges
  if (!nodes.length) {
    addNode('start', { x: 120, y: 180 })
    addNode('end', { x: 520, y: 180 })
  }
  counter.value = flowNodes.value.length + 1
  selectedId.value = flowNodes.value[0]?.id || null
  setTimeout(() => (hydrating.value = false), 30)
}

onMounted(async () => {
  try {
    const [w, k] = await Promise.all([
      api<WorkflowItem>(`/api/v1/workflows/${workflowId}`),
      api<KnowledgeBase[]>('/api/v1/kb/knowledge-bases'),
    ])
    wf.value = w
    wfName.value = w.name
    kbs.value = k
    hydrate(w.dsl)
    await loadTestSets()
    ensureRunForm()
    // 进入画布自动适配视图，完整展示排版后的节点与连线
    setTimeout(() => doFit(), 160)
  } catch (e: any) {
    ElMessage.error(e.message || '加载工作流失败')
    router.push('/studio/agents')
  } finally {
    loading.value = false
  }
})

let saveTimer: ReturnType<typeof setTimeout> | null = null
watch(
  [flowNodes, flowEdges],
  () => {
    if (hydrating.value) return
    scheduleSave()
  },
  { deep: true },
)

function scheduleSave() {
  if (saveTimer) clearTimeout(saveTimer)
  saveTimer = setTimeout(() => save(true), 1000)
}

function buildDsl() {
  return {
    dsl_version: '3.0',
    name: wfName.value,
    mode: 'workflow',
    variables: [],
    nodes: flowNodes.value.map((n) => ({
      id: n.id,
      type: n.data.nodeType,
      label: n.data.label,
      position: n.position,
      config: n.data.config,
    })),
    edges: flowEdges.value.map((e) => ({
      source: e.source,
      target: e.target,
      ...(e.sourceHandle ? { sourceHandle: e.sourceHandle } : {}),
    })),
  }
}

async function save(silent = false) {
  if (!wf.value) return
  saving.value = true
  try {
    const updated = await api<WorkflowItem>(`/api/v1/workflows/${wf.value.id}`, {
      method: 'PUT',
      body: JSON.stringify({ name: wfName.value || wf.value.name, dsl: buildDsl() }),
    })
    wf.value = { ...wf.value, ...updated }
    lastSaved.value = new Date()
    if (!silent) ElMessage.success('工作流已保存')
  } catch (e: any) {
    ElMessage.error(e.message || '保存失败')
  } finally {
    saving.value = false
  }
}

async function publish() {
  if (!wf.value) return
  publishing.value = true
  try {
    await save(true)
    wf.value = await api<WorkflowItem>(`/api/v1/workflows/${wf.value.id}/publish`, { method: 'POST' })
    ElMessage.success('工作流已发布，可在智能体编排中挂载')
  } catch (e: any) {
    ElMessage.error(e.message || '发布失败')
  } finally {
    publishing.value = false
  }
}

function addNode(type: string, at?: { x: number; y: number }) {
  const id = `${prefixMap[type] || type}_${counter.value++}`
  let position = at
  if (!position) {
    try {
      position = screenToFlowCoordinate({ x: window.innerWidth / 2, y: window.innerHeight / 2 })
    } catch {
      position = { x: 260, y: 200 }
    }
  }
  const config = defaultConfig(type)
  migrateNodeConfig(type, config)
  flowNodes.value.push({
    id,
    type: 'lingshu',
    position,
    data: { nodeType: type, label: nodeMeta(type).label, config },
  })
  selectedId.value = id
  nodeMenuOpen.value = false
}

function removeNode() {
  if (!selectedId.value) return
  const id = selectedId.value
  flowNodes.value = flowNodes.value.filter((n) => n.id !== id)
  flowEdges.value = flowEdges.value.filter((e) => e.source !== id && e.target !== id)
  selectedId.value = null
}

function onConnect(params: any) {
  const exists = flowEdges.value.some(
    (e) =>
      e.source === params.source &&
      e.target === params.target &&
      (e.sourceHandle || '') === (params.sourceHandle || ''),
  )
  if (exists) return
  flowEdges.value.push({
    id: `edge_${Date.now()}_${params.source}_${params.target}`,
    source: params.source,
    target: params.target,
    sourceHandle: params.sourceHandle,
    ...EDGE_OPTIONS,
  })
}

function onNodeClick(payload: any) {
  selectedId.value = payload.node?.id || payload.id || null
}

function onEdgeClick(payload: any) {
  const edge = payload.edge || payload
  if (edge?.id) flowEdges.value = flowEdges.value.filter((e) => e.id !== edge.id)
}

function onViewportChange(v: any) {
  zoomPct.value = Math.round((v?.zoom ?? 1) * 100)
}

function doZoomIn() {
  zoomIn()
  setTimeout(syncZoom, 220)
}

function doZoomOut() {
  zoomOut()
  setTimeout(syncZoom, 220)
}

function syncZoom() {
  zoomPct.value = Math.round((getViewport()?.zoom ?? 1) * 100)
}

function doFit() {
  fitView({ padding: 0.2 })
  setTimeout(syncZoom, 260)
}

function toggleRunCard(id: string) {
  const st = runStates.value[id]
  if (st) runStates.value = { ...runStates.value, [id]: { ...st, expanded: !st.expanded } }
}

function runCardText(st: RunState) {
  if (st.status === 'running') return '运行中…'
  if (st.status === 'failed') return '✕ 运行失败'
  return `✓ 运行成功 · ${((st.duration_ms ?? 0) / 1000).toFixed(1)}s`
}

function pretty(v: any) {
  try {
    return JSON.stringify(v, null, 2)
  } catch {
    return String(v)
  }
}

function openRun() {
  ensureRunForm()
  runOpen.value = true
}

async function startTestRun() {
  ensureRunForm()
  const inputs = buildRunInputs()
  const query = resolveRunQuery()
  if (!query) {
    ElMessage.warning('请填写开始节点的输入变量')
    return
  }
  runOpen.value = false
  setMenuOpen.value = false
  runStates.value = {}
  runReply.value = ''
  expectedResult.value = selectedTestSet.value?.expected_keywords?.length
    ? { keywords: [...selectedTestSet.value.expected_keywords], matched: [], hit: false }
    : null
  running.value = true
  controller = new AbortController()
  try {
    await streamWorkflow(
      workflowId,
      { query, inputs, dsl: buildDsl() },
      (evt: SseEvent) => handleRunEvent(evt),
      controller.signal,
    )
  } catch (e: any) {
    if (e?.name !== 'AbortError') ElMessage.error(e?.message || '试运行失败')
  } finally {
    running.value = false
    controller = null
  }
}

function quickRun() {
  if (!selectedTestSet.value) return
  applyTestSet(selectedTestSet.value.id)
  startTestRun()
}

function handleRunEvent(evt: SseEvent) {
  const nodeId = evt.node as string
  if (evt.type === 'node_start') {
    runStates.value = {
      ...runStates.value,
      [nodeId]: { status: 'running', inputs: evt.inputs, expanded: false },
    }
  } else if (evt.type === 'node_end') {
    const prev = runStates.value[nodeId]
    runStates.value = {
      ...runStates.value,
      [nodeId]: {
        status: 'success',
        duration_ms: evt.duration_ms,
        inputs: evt.inputs ?? prev?.inputs,
        outputs: evt.outputs,
        expanded: prev?.expanded ?? false,
      },
    }
  } else if (evt.type === 'node_error') {
    const prev = runStates.value[nodeId]
    runStates.value = {
      ...runStates.value,
      [nodeId]: {
        status: 'failed',
        duration_ms: evt.duration_ms,
        inputs: evt.inputs ?? prev?.inputs,
        error: evt.error_msg,
        expanded: true,
      },
    }
  } else if (evt.type === 'error') {
    ElMessage.error(evt.message || '试运行失败')
  } else if (evt.type === 'done') {
    runReply.value = evt.reply || ''
    if (expectedResult.value) {
      const text = runReply.value.toLowerCase()
      const matched = expectedResult.value.keywords.filter((k) =>
        text.includes(k.toLowerCase()),
      )
      expectedResult.value = {
        keywords: expectedResult.value.keywords,
        matched,
        hit: matched.length === expectedResult.value.keywords.length,
      }
    }
  }
}
</script>

<template>
  <div v-loading="loading" class="h-[calc(100vh-58px)] flex flex-col min-h-0 bg-[#f8fafc]">
    <div class="h-[56px] flex-none bg-white border-b border-line px-4 flex items-center justify-between">
      <div class="flex items-center gap-2.5 min-w-0">
        <button class="btn btn-sm btn-ghost !px-2" @click="router.push('/studio/agents')">
          <Icon name="arrow" :size="15" />
        </button>
        <div class="w-8 h-8 rounded-lg bg-gradient-to-br from-indigo-500 to-blue-500 text-white flex items-center justify-center flex-none">
          <Icon name="flow" :size="15" />
        </div>
        <div class="min-w-0">
          <input
            v-model="wfName"
            class="text-[13px] font-semibold text-ink bg-transparent outline-none border-b border-transparent focus:border-indigo-300 max-w-[260px]"
            placeholder="工作流名称"
          />
          <div class="text-[10px] text-ink-3">
            {{ saving ? '保存中…' : lastSaved ? `自动保存于 ${lastSaved.toLocaleTimeString('zh-CN', { hour12: false })}` : '修改后自动保存' }}
            · {{ flowNodes.length }} 节点 / {{ flowEdges.length }} 连线
          </div>
        </div>
      </div>
      <div class="flex items-center gap-2">
        <span class="tag" :class="wf?.status === 'published' ? 'tag-ok' : 'tag-warn'">
          {{ wf?.status === 'published' ? '已发布' : '草稿' }}
        </span>
        <button class="btn btn-sm" :disabled="saving" @click="save()"><Icon name="save" :size="13" /> 保存</button>
        <button class="btn btn-sm btn-primary" :disabled="publishing" @click="publish">
          <Icon name="play" :size="13" /> 发布
        </button>
      </div>
    </div>

    <div class="flex-1 min-h-0 flex">
      <div class="flex-1 min-w-0 relative">
        <VueFlow
          v-model:nodes="flowNodes"
          v-model:edges="flowEdges"
          :default-edge-options="EDGE_OPTIONS"
          :fit-view-on-init="true"
          :min-zoom="0.25"
          :max-zoom="2"
          class="w-full h-full"
          @connect="onConnect"
          @node-click="onNodeClick"
          @edge-click="onEdgeClick"
          @viewport-change="onViewportChange"
        >
          <Background pattern-color="#cbd5e1" :gap="18" />
          <Controls :show-interactive="false" />
          <MiniMap pannable zoomable />

          <template #node-lingshu="p">
            <div
              class="wf-node"
              :class="{ selected: p.selected }"
              :style="{ '--node-color': nodeMeta(p.data.nodeType).color }"
            >
              <Handle type="target" :position="Position.Left" />
              <div class="flex items-center gap-2">
                <span class="wf-node-icon" :style="{ background: nodeMeta(p.data.nodeType).color }">
                  <Icon :name="nodeMeta(p.data.nodeType).icon" :size="13" />
                </span>
                <div class="min-w-0">
                  <div class="text-[11.5px] font-semibold text-ink truncate">{{ p.data.label }}</div>
                  <div class="text-[9px] text-ink-3 mono truncate">{{ p.id }}</div>
                </div>
              </div>
              <div class="text-[9.5px] text-ink-3 mt-1.5 truncate">{{ nodeSummary(p) }}</div>

              <template v-if="p.data.nodeType === 'condition'">
                <Handle
                  v-for="(b, bi) in p.data.config.branches || []"
                  :key="b.branch_id"
                  type="source"
                  :position="Position.Right"
                  :id="b.branch_id"
                  :style="{ top: `${38 + bi * 18}px` }"
                />
                <div class="mt-1 space-y-0.5">
                  <div
                    v-for="(b, bi) in p.data.config.branches || []"
                    :key="`lbl-${b.branch_id}`"
                    class="text-[8.5px] text-ink-3 mono truncate"
                    :style="{ marginTop: bi === 0 ? '2px' : '6px' }"
                  >
                    → {{ b.branch_id }}
                  </div>
                </div>
              </template>
              <Handle v-else type="source" :position="Position.Right" />

              <!-- 试运行内联状态卡片 -->
              <div
                v-if="runStates[p.id]"
                class="wf-run"
                :class="runStates[p.id].status"
                @click.stop="toggleRunCard(p.id)"
              >
                <div class="wf-run-head">
                  <span v-if="runStates[p.id].status === 'running'" class="wf-spinner"></span>
                  <span class="text-[10px] font-semibold">{{ runCardText(runStates[p.id]) }}</span>
                  <span class="ml-auto text-[9px] opacity-70">{{ runStates[p.id].expanded ? '收起' : '展开' }}</span>
                </div>
                <div v-if="runStates[p.id].expanded" class="wf-run-body" @click.stop>
                  <div class="wf-run-label">输入 Input</div>
                  <pre class="wf-run-pre">{{ pretty(runStates[p.id].inputs) }}</pre>

                  <template v-if="runStates[p.id].status === 'failed'">
                    <div class="wf-run-label text-rose-600">错误信息</div>
                    <div class="wf-run-error">{{ runStates[p.id].error }}</div>
                  </template>

                  <template v-else-if="runStates[p.id].status === 'success'">
                    <div class="wf-run-label">输出 Output</div>
                    <div
                      v-if="p.data.nodeType === 'condition' && runStates[p.id].outputs?.branch_results"
                      class="space-y-1 mb-1"
                    >
                      <div
                        v-for="b in runStates[p.id].outputs.branch_results"
                        :key="b.branch_id"
                        class="flex items-center gap-1 text-[9px]"
                        :class="b.matched ? 'text-emerald-600' : 'text-slate-400'"
                      >
                        <span>{{ b.matched ? '✓' : '○' }}</span>
                        <span class="mono truncate">{{ b.branch_id }}</span>
                        <span class="mono text-slate-400 truncate">{{ b.expression }}</span>
                      </div>
                    </div>
                    <pre class="wf-run-pre">{{ pretty(runStates[p.id].outputs) }}</pre>
                  </template>
                </div>
              </div>
            </div>
          </template>
        </VueFlow>

        <!-- 预期关键词校验结果 -->
        <div
          v-if="expectedResult"
          class="absolute top-3 left-1/2 -translate-x-1/2 z-20 rounded-lg px-3 py-2 text-[11.5px] shadow-md border max-w-[560px]"
          :class="expectedResult.hit ? 'bg-emerald-50 border-emerald-200 text-emerald-700' : 'bg-amber-50 border-amber-200 text-amber-700'"
        >
          <span class="font-semibold">{{ expectedResult.hit ? '✓ 预期关键词命中' : '△ 预期关键词未完全命中' }}</span>
          <span class="ml-2">{{ expectedResult.matched.length }}/{{ expectedResult.keywords.length }}</span>
          <span class="ml-2 opacity-80">{{ expectedResult.keywords.join(' / ') }}</span>
          <button class="ml-2 opacity-60 hover:opacity-100" title="关闭" @click="expectedResult = null">×</button>
        </div>

        <!-- 底部悬浮工具栏 -->
        <div class="absolute bottom-4 left-1/2 -translate-x-1/2 flex items-center gap-1 bg-white border border-line rounded-xl shadow-lg px-2 py-1.5 z-10">
          <button class="wf-tool" title="缩小" @click="doZoomOut">−</button>
          <button class="wf-tool text-[10.5px] mono w-[52px]" title="适配画布" @click="doFit">{{ zoomPct }}%</button>
          <button class="wf-tool" title="放大" @click="doZoomIn">+</button>
          <button class="wf-tool text-[10.5px]" @click="doFit">适配</button>
          <div class="w-px h-4 bg-line mx-1"></div>
          <el-popover v-model:visible="nodeMenuOpen" placement="top" :width="184" trigger="click">
            <template #reference>
              <button class="wf-tool text-[11px] gap-1"><Icon name="plus" :size="13" /> 添加节点</button>
            </template>
            <div class="space-y-0.5">
              <button
                v-for="nt in FLOW_NODE_TYPES"
                :key="nt.type"
                class="w-full flex items-center gap-2 px-2 py-1.5 rounded-md hover:bg-surface-2 text-left"
                @click="addNode(nt.type)"
              >
                <span class="w-6 h-6 rounded-md text-white flex items-center justify-center flex-none" :style="{ background: nt.color }">
                  <Icon :name="nt.icon" :size="12" />
                </span>
                <span class="text-[11.5px] text-ink">{{ nt.label }}</span>
                <span class="text-[9px] text-ink-3 ml-auto truncate">{{ nt.desc }}</span>
              </button>
            </div>
          </el-popover>
          <div class="w-px h-4 bg-line mx-1"></div>
          <el-popover v-model:visible="setMenuOpen" placement="top" :width="258" trigger="click">
            <template #reference>
              <button class="wf-tool text-[11px] gap-1 max-w-[178px]" title="选择测试集">
                <Icon name="layers" :size="12" />
                <span class="truncate">{{ selectedTestSet?.name || '未选测试集' }}</span>
                <Icon name="arrow" :size="10" class="opacity-50 rotate-90" />
              </button>
            </template>
            <div class="space-y-0.5">
              <div class="flex items-center justify-between px-1.5 pb-1">
                <span class="text-[10px] text-ink-3">测试集（{{ testSets.length }}）</span>
                <span class="flex items-center gap-2">
                  <button class="text-[10.5px] text-primary" title="批量跑全部测试集并输出通过率报告" @click="runEvaluate">评测报告</button>
                  <button class="text-[10.5px] text-primary" @click="openNewSet">+ 新建</button>
                </span>
              </div>
              <button
                class="set-item"
                :class="{ active: !selectedTestSetId }"
                @click="applyTestSet(''); setMenuOpen = false"
              >
                未选测试集
              </button>
              <button
                v-for="t in testSets"
                :key="t.id"
                class="set-item"
                :class="{ active: t.id === selectedTestSetId }"
                @click="applyTestSet(t.id); setMenuOpen = false"
              >
                <span class="truncate">{{ t.name }}</span>
                <span v-if="t.id === selectedTestSetId" class="ml-auto text-primary">✓</span>
              </button>
              <div v-if="!testSets.length" class="px-1.5 py-2 text-[10px] text-ink-3 leading-4">
                暂无测试集，点击「+ 新建」
              </div>
            </div>
          </el-popover>
          <button
            v-if="selectedTestSet"
            class="wf-tool text-[11px] gap-1 text-emerald-700"
            title="用当前测试集直接运行"
            @click="quickRun"
          >
            <Icon name="play" :size="12" /> 直接运行
          </button>
          <button class="wf-run-btn" :disabled="running" @click="openRun">
            <Icon name="play" :size="12" />
            {{ running ? '运行中…' : '试运行' }}
          </button>
        </div>
      </div>

      <!-- 节点属性面板（全量可编辑） -->
      <aside v-if="selectedNode" class="w-[364px] flex-none bg-white border-l border-line flex flex-col min-h-0">
        <NodeInspector
          :node="selectedNode"
          :nodes="flowNodes"
          :edges="flowEdges"
          :kbs="kbs"
          @remove="removeNode"
        />
      </aside>
    </div>

    <!-- 试运行弹窗：测试集选择 + 动态输入表单 -->
    <el-dialog v-model="runOpen" title="试运行" width="580px">
      <div class="space-y-3">
        <div class="flex items-end gap-2">
          <div class="flex-1 min-w-0">
            <label class="field-label">测试集</label>
            <select
              :value="selectedTestSetId"
              class="input !h-9"
              @change="applyTestSet(($event.target as HTMLSelectElement).value)"
            >
              <option value="">未选测试集</option>
              <option v-for="t in testSets" :key="t.id" :value="t.id">{{ t.name }}</option>
            </select>
          </div>
          <button class="btn btn-sm" @click="openNewSet"><Icon name="plus" :size="12" /> 新建/另存为</button>
          <button class="btn btn-sm" :disabled="!selectedTestSet" @click="openEditSet">
            <Icon name="save" :size="12" /> 编辑
          </button>
          <button class="btn btn-sm btn-danger" :disabled="!selectedTestSet" @click="deleteTestSet">
            <Icon name="trash" :size="12" />
          </button>
        </div>

        <div class="rounded-lg border border-line p-3 space-y-2.5 max-h-[320px] overflow-y-auto">
          <div class="text-[11px] font-medium text-ink-2">开始节点输入变量</div>
          <div v-for="v in startVars" :key="v.name">
            <label class="field-label flex items-center gap-1.5">
              {{ v.name }}
              <span class="tag tag-info">{{ typeLabel(v.type) }}</span>
              <span v-if="v.required" class="text-danger">*</span>
            </label>
            <template v-if="v.type === 'file'">
              <div
                v-if="runForm[v.name]"
                class="flex items-center gap-2 rounded-lg border border-line bg-surface-2 px-2.5 py-2"
              >
                <Icon name="file" :size="13" class="text-primary" />
                <span class="text-[11.5px] text-ink truncate">{{ runForm[v.name].name }}</span>
                <span class="text-[10px] text-ink-3 flex-none">{{ runForm[v.name].char_count }} 字</span>
                <button class="ml-auto text-ink-3 hover:text-danger flex-none" @click="clearRunFile(v.name)">
                  <Icon name="close" :size="12" />
                </button>
              </div>
              <label
                v-else
                class="flex items-center gap-2 rounded-lg border border-dashed border-line px-2.5 py-2 cursor-pointer hover:border-indigo-300"
              >
                <Icon name="upload" :size="13" class="text-ink-3" />
                <span class="text-[11px] text-ink-3">
                  {{ uploadingVar === v.name ? '解析中…' : '选择文件（txt/md/csv/pdf/docx/xlsx/pptx）' }}
                </span>
                <input
                  type="file"
                  class="hidden"
                  accept=".txt,.md,.markdown,.csv,.pdf,.docx,.xlsx,.pptx"
                  @change="onRunFile(v.name, $event)"
                />
              </label>
            </template>
            <input
              v-else
              v-model="runForm[v.name]"
              class="input"
              :type="v.type === 'number' ? 'number' : 'text'"
              :placeholder="`请输入 ${v.name}`"
            />
          </div>
          <div v-if="!startVars.length">
            <label class="field-label">测试 query</label>
            <textarea
              v-model="runForm.query"
              class="textarea"
              rows="3"
              placeholder="开始节点未声明变量，默认以 query 传入"
            ></textarea>
          </div>
        </div>

        <div v-if="selectedTestSet?.expected_keywords?.length" class="flex flex-wrap items-center gap-1">
          <span class="text-[10.5px] text-ink-3">预期关键词：</span>
          <span v-for="k in selectedTestSet.expected_keywords" :key="k" class="tag tag-info">{{ k }}</span>
        </div>

        <div class="rounded-lg bg-surface-2 p-2.5 text-[10.5px] text-ink-3 leading-5">
          将按当前画布（含未保存修改）执行；测试集输入自动回填，试运行结束后在画布顶部提示预期关键词命中情况。
        </div>
      </div>
      <template #footer>
        <button class="btn" @click="runOpen = false">取消</button>
        <button class="btn btn-primary" @click="startTestRun">开始试运行</button>
      </template>
    </el-dialog>

    <!-- 测试集新建 / 编辑 -->
    <el-dialog
      v-model="setEditorOpen"
      :title="setEditor.id ? '编辑测试集' : '新建测试集'"
      width="460px"
      append-to-body
    >
      <div class="space-y-3">
        <div>
          <label class="field-label">名称</label>
          <input v-model="setEditor.name" class="input" placeholder="如：出差制度标准测试" />
        </div>
        <div>
          <label class="field-label">描述（可选）</label>
          <textarea v-model="setEditor.description" class="textarea" rows="2"></textarea>
        </div>
        <div>
          <label class="field-label">预期关键词（逗号分隔，可选）</label>
          <input v-model="setEditor.expected" class="input" placeholder="如：住宿, 标准, 报销" />
        </div>
        <div class="rounded-lg bg-surface-2 p-2.5 text-[10.5px] text-ink-3 leading-5">
          将当前表单中的 {{ startVars.length }} 个开始节点变量值一并保存到该测试集。
        </div>
      </div>
      <template #footer>
        <button class="btn" @click="setEditorOpen = false">取消</button>
        <button class="btn btn-primary" :disabled="savingSet" @click="saveTestSet">
          {{ savingSet ? '保存中…' : '保存' }}
        </button>
      </template>
    </el-dialog>

    <el-dialog v-model="evalOpen" title="评测报告（黄金集批量回归）" width="620px">
      <div v-if="evalReport" class="space-y-3">
        <div class="flex items-center gap-4">
          <div class="text-center flex-none">
            <div
              class="text-[30px] font-bold leading-none"
              :class="evalReport.pass_rate >= 80 ? 'text-emerald-600' : evalReport.pass_rate >= 50 ? 'text-amber-500' : 'text-red-500'"
            >{{ evalReport.pass_rate }}%</div>
            <div class="text-[10px] text-ink-3 mt-1">通过率</div>
          </div>
          <div class="text-[11.5px] text-ink-2 leading-6">
            工作流：{{ evalReport.workflow_name }}<br />
            通过 {{ evalReport.passed }} / {{ evalReport.total }} 条 · 评测人：{{ evalReport.evaluated_by }}
          </div>
        </div>
        <div class="space-y-1.5 max-h-[320px] overflow-y-auto">
          <div
            v-for="r in evalReport.results"
            :key="r.test_set_id"
            class="px-3 py-2 rounded-lg border border-line flex items-start justify-between gap-2"
          >
            <div class="min-w-0">
              <div class="text-[11.5px] font-medium text-ink truncate">{{ r.name }}</div>
              <div v-if="r.error" class="text-[10px] text-red-500 mt-0.5">执行异常：{{ r.error }}</div>
              <div v-else-if="r.missing_keywords.length" class="text-[10px] text-amber-600 mt-0.5">
                缺失关键词：{{ r.missing_keywords.join('、') }}
              </div>
              <div v-else class="text-[10px] text-ink-3 mt-0.5 truncate">{{ r.reply_preview }}</div>
            </div>
            <span class="tag flex-none" :class="r.passed ? 'tag-ok' : 'tag-danger'">{{ r.passed ? '通过' : '未通过' }}</span>
          </div>
        </div>
      </div>
      <template #footer>
        <button class="btn btn-primary" @click="evalOpen = false">关闭</button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.wf-node {
  width: 208px;
  background: #fff;
  border: 1px solid #e2e8f0;
  border-left: 3px solid var(--node-color);
  border-radius: 10px;
  padding: 9px 10px;
  box-shadow: 0 2px 8px rgba(15, 23, 42, 0.06);
  transition: box-shadow 0.15s, border-color 0.15s;
}
.wf-node.selected {
  border-color: #6366f1;
  box-shadow: 0 0 0 2px rgba(99, 102, 241, 0.18), 0 6px 18px rgba(15, 23, 42, 0.1);
}
.wf-node-icon {
  width: 24px;
  height: 24px;
  border-radius: 7px;
  display: flex;
  align-items: center;
  justify-content: center;
  color: #fff;
  flex: none;
}
.wf-tool {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  height: 28px;
  min-width: 28px;
  padding: 0 6px;
  border-radius: 8px;
  color: #475569;
  transition: background 0.15s;
}
.wf-tool:hover {
  background: #f1f5f9;
}
.set-item {
  display: flex;
  align-items: center;
  gap: 6px;
  width: 100%;
  padding: 5px 8px;
  border-radius: 6px;
  font-size: 11.5px;
  color: #334155;
  text-align: left;
}
.set-item:hover,
.set-item.active {
  background: #eef2ff;
  color: #4338ca;
}
.wf-run-btn {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  height: 28px;
  padding: 0 12px;
  border-radius: 8px;
  background: #059669;
  color: #fff;
  font-size: 11.5px;
  font-weight: 600;
}
.wf-run-btn:hover {
  background: #047857;
}
.wf-run {
  width: 260px;
  margin-top: 8px;
  border-radius: 8px;
  border: 1px solid #e2e8f0;
  background: #fff;
  overflow: hidden;
  cursor: pointer;
  box-shadow: 0 4px 12px rgba(15, 23, 42, 0.08);
}
.wf-run-head {
  display: flex;
  align-items: center;
  gap: 5px;
  padding: 4px 8px;
}
.wf-run.running .wf-run-head {
  background: #eff6ff;
  color: #2563eb;
}
.wf-run.success .wf-run-head {
  background: #ecfdf5;
  color: #059669;
}
.wf-run.failed .wf-run-head {
  background: #fef2f2;
  color: #dc2626;
}
.wf-run-body {
  padding: 6px 8px 8px;
  border-top: 1px solid #f1f5f9;
  cursor: default;
}
.wf-run-label {
  font-size: 9px;
  font-weight: 600;
  color: #64748b;
  margin: 4px 0 2px;
}
.wf-run-pre {
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
  font-size: 8.5px;
  line-height: 1.5;
  color: #334155;
  background: #f8fafc;
  border-radius: 5px;
  padding: 4px 6px;
  max-height: 130px;
  overflow: auto;
  white-space: pre-wrap;
  word-break: break-all;
  margin: 0;
}
.wf-run-error {
  font-size: 9px;
  line-height: 1.5;
  color: #dc2626;
  background: #fef2f2;
  border-radius: 5px;
  padding: 4px 6px;
  word-break: break-all;
}
.wf-spinner {
  width: 9px;
  height: 9px;
  border-radius: 50%;
  border: 1.5px solid #bfdbfe;
  border-top-color: #2563eb;
  animation: wf-spin 0.8s linear infinite;
}
@keyframes wf-spin {
  to {
    transform: rotate(360deg);
  }
}
</style>
