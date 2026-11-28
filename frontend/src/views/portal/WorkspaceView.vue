<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { api } from '@/api/http'
import type { AgentItem, Citation } from '@/api/types'
import { useAuthStore } from '@/stores/auth'
import Icon from '@/components/Icon.vue'
import ChatPanel from '@/components/ChatPanel.vue'
import DocumentPreviewDialog from '@/components/DocumentPreviewDialog.vue'

const auth = useAuthStore()
const agents = ref<AgentItem[]>([])
const loading = ref(false)
const filter = ref('')
const selectedId = ref<string>('')
const chatRef = ref<InstanceType<typeof ChatPanel> | null>(null)
const previewOpen = ref(false)
const previewDocId = ref<string | null>(null)

const lastRun = ref<{ citations: Citation[]; route: string | null; events: any[] }>({
  citations: [],
  route: null,
  events: [],
})

const selected = computed(() => agents.value.find((a) => a.id === selectedId.value) || null)
const filtered = computed(() =>
  agents.value.filter((a) => !filter.value || a.name.includes(filter.value) || (a.description || '').includes(filter.value)),
)

const routeText = computed(() => {
  if (lastRun.value.route === 'local_vllm') return { text: '本地推理（安全锁死）', cls: 'tag-warn' }
  if (lastRun.value.route === 'cloud_api') return { text: '云端 API（已脱敏）', cls: 'tag-info' }
  if (lastRun.value.route === 'blocked_fail_closed') return { text: 'Fail-Closed 阻断', cls: 'tag-danger' }
  return { text: '等待提问', cls: 'tag-info' }
})

const nodeCount = computed(() => lastRun.value.events.filter((e) => e.type === 'node_start').length)
const totalLatency = computed(() =>
  lastRun.value.events.filter((e) => e.type === 'node_start').reduce((s, e) => s + (e.latency_ms || 0), 0),
)

onMounted(async () => {
  loading.value = true
  try {
    agents.value = await api<AgentItem[]>('/api/v1/agents?scope=published')
    const preferred =
      agents.value.find((a) => a.name === '制度问答助手' && a.status === 'published') ||
      agents.value.find((a) => a.status === 'published') ||
      agents.value[0]
    if (preferred) selectedId.value = preferred.id
  } catch (e: any) {
    ElMessage.error(e.message || '加载智能体失败')
  } finally {
    loading.value = false
  }
})

function selectAgent(id: string) {
  if (selectedId.value === id) return
  selectedId.value = id
  lastRun.value = { citations: [], route: null, events: [] }
  chatRef.value?.reset()
}

function openCitation(c: Citation) {
  previewDocId.value = c.doc_id
  previewOpen.value = true
}

function onRunComplete(payload: { citations: Citation[]; route: string | null; events: any[] }) {
  lastRun.value = payload
}

function kbCount(agent: AgentItem) {
  const ids = new Set<string>()
  for (const n of agent.dsl?.nodes || []) {
    for (const k of n.config?.kb_ids || []) ids.add(k)
  }
  for (const k of agent.dsl?.allowed_kb_ids || []) ids.add(k)
  return ids.size
}
</script>

<template>
  <div class="h-[calc(100vh-58px)] flex min-h-0">
    <aside class="w-[286px] flex-none border-r border-line bg-white flex flex-col min-h-0">
      <div class="p-4 border-b border-line">
        <div class="flex items-center justify-between">
          <div class="text-[13px] font-semibold text-ink">可用智能体</div>
          <span class="tag tag-primary">{{ agents.length }}</span>
        </div>
        <div class="relative mt-3">
          <span class="absolute left-2.5 top-2.5 text-slate-400"><Icon name="search" :size="15" /></span>
          <input v-model="filter" class="input !pl-8" placeholder="搜索智能体" />
        </div>
      </div>
      <div v-loading="loading" class="flex-1 overflow-y-auto p-2 space-y-1.5">
        <button
          v-for="a in filtered"
          :key="a.id"
          class="w-full text-left rounded-xl border p-3 transition"
          :class="a.id === selectedId ? 'border-indigo-300 bg-indigo-50/50 shadow-sm' : 'border-transparent hover:bg-surface-2'"
          @click="selectAgent(a.id)"
        >
          <div class="flex items-center gap-2">
            <span class="w-7 h-7 rounded-lg flex items-center justify-center flex-none" :class="a.mode === 'deep_agent' ? 'bg-violet-50 text-violet-600' : 'bg-indigo-50 text-indigo-600'">
              <Icon :name="a.mode === 'deep_agent' ? 'bot' : 'flow'" :size="14" />
            </span>
            <div class="min-w-0 flex-1">
              <div class="text-[12.5px] font-semibold text-ink truncate">{{ a.name }}</div>
              <div class="text-[10px] text-ink-3 truncate">{{ a.mode === 'deep_agent' ? 'DeepAgent 自主规划' : 'Workflow 画布' }}</div>
            </div>
            <span class="tag" :class="a.status === 'published' ? 'tag-ok' : 'tag-warn'">
              {{ a.status === 'published' ? '已发布' : '草稿' }}
            </span>
          </div>
          <div class="text-[11px] text-ink-3 mt-2 line-clamp-2 leading-5">{{ a.description || '暂无描述' }}</div>
          <div class="flex items-center gap-3 mt-2 text-[10px] text-slate-400">
            <span class="inline-flex items-center gap-1"><Icon name="book" :size="11" /> {{ kbCount(a) }} 个知识库</span>
            <span class="inline-flex items-center gap-1"><Icon name="layers" :size="11" /> v{{ a.version }}</span>
          </div>
        </button>
        <div v-if="!loading && filtered.length === 0" class="empty">暂无可用智能体</div>
      </div>
      <div class="p-3 border-t border-line bg-surface-2">
        <div class="rounded-lg bg-white border border-line p-2.5">
          <div class="flex items-center gap-1.5 text-[11px] font-medium text-ink-2">
            <Icon name="shield" :size="13" class="text-emerald-600" /> 权限前置过滤已启用
          </div>
          <div class="text-[10px] text-ink-3 mt-1 leading-4">
            检索 SQL 强制拼接子公司 / 部门 / 密级条件，无权时统一返回“未找到”。
          </div>
        </div>
      </div>
    </aside>

    <section class="flex-1 min-w-0 flex flex-col bg-canvas">
      <div class="h-[54px] flex-none px-5 bg-white border-b border-line flex items-center justify-between">
        <div class="flex items-center gap-2.5 min-w-0">
          <span class="w-8 h-8 rounded-lg bg-indigo-50 text-primary flex items-center justify-center">
            <Icon name="spark" :size="16" />
          </span>
          <div class="min-w-0">
            <div class="text-[13px] font-semibold text-ink truncate">{{ selected?.name || '选择智能体' }}</div>
            <div class="text-[10px] text-ink-3">{{ selected?.mode === 'deep_agent' ? 'DeepAgent 多步规划' : 'LangGraph Workflow' }} · 版本 v{{ selected?.version || 1 }}</div>
          </div>
        </div>
        <div class="flex items-center gap-2">
          <span class="tag" :class="routeText.cls">{{ routeText.text }}</span>
        </div>
      </div>

      <div v-if="selected" class="flex-1 min-h-0">
        <ChatPanel
          ref="chatRef"
          :key="selected.id"
          :agent-id="selected.id"
          :agent-name="selected.name"
          :dsl="null"
          @citation-click="openCitation"
          @run-complete="onRunComplete"
        />
      </div>
      <div v-else class="flex-1 flex items-center justify-center text-ink-3 text-[13px]">请选择左侧智能体开始对话</div>
    </section>

    <aside class="hidden xl:flex w-[316px] flex-none border-l border-line bg-white flex-col min-h-0">
      <div class="h-[54px] flex-none px-4 border-b border-line flex items-center gap-2 text-[13px] font-semibold text-ink">
        <Icon name="eye" :size="15" class="text-indigo-500" /> 溯源与运行信息
      </div>
      <div class="flex-1 overflow-y-auto p-4 space-y-4">
        <div class="rounded-xl border border-line p-3">
          <div class="text-[11px] font-semibold text-ink-2 mb-2">当前身份</div>
          <div class="space-y-1.5 text-[11px]">
            <div class="flex justify-between"><span class="text-ink-3">姓名 / 工号</span><span class="text-ink">{{ auth.user?.name }} {{ auth.user?.employee_no }}</span></div>
            <div class="flex justify-between"><span class="text-ink-3">所属子公司</span><span class="text-ink truncate max-w-[160px]">{{ auth.user?.subsidiary_name }}</span></div>
            <div class="flex justify-between"><span class="text-ink-3">部门</span><span class="text-ink truncate max-w-[160px]">{{ auth.user?.dept_name }}</span></div>
            <div class="flex justify-between"><span class="text-ink-3">密级权限</span><span class="tag" :class="`tag-${auth.user?.clearance_level}`">{{ auth.user?.clearance_level }}</span></div>
          </div>
        </div>

        <div class="rounded-xl border border-line p-3">
          <div class="text-[11px] font-semibold text-ink-2 mb-2">本次运行</div>
          <div class="grid grid-cols-2 gap-2">
            <div class="rounded-lg bg-surface-2 p-2">
              <div class="text-[16px] font-bold text-ink">{{ nodeCount }}</div>
              <div class="text-[10px] text-ink-3">执行节点</div>
            </div>
            <div class="rounded-lg bg-surface-2 p-2">
              <div class="text-[16px] font-bold text-ink">{{ totalLatency }}<span class="text-[10px] font-normal text-ink-3">ms</span></div>
              <div class="text-[10px] text-ink-3">节点耗时</div>
            </div>
          </div>
        </div>

        <div>
          <div class="text-[11px] font-semibold text-ink-2 mb-2">引用溯源（{{ lastRun.citations.length }}）</div>
          <div v-if="lastRun.citations.length === 0" class="text-[11px] text-slate-400 py-3 text-center rounded-lg bg-surface-2">
            提问后在此显示引用文档
          </div>
          <div v-else class="space-y-2">
            <button
              v-for="(c, i) in lastRun.citations"
              :key="i"
              class="w-full text-left rounded-lg border border-line p-2.5 hover:border-indigo-300 hover:bg-indigo-50/40 transition"
              @click="openCitation(c)"
            >
              <div class="flex items-center justify-between gap-2">
                <span class="text-[11px] font-medium text-ink truncate">{{ c.doc_title }}</span>
                <span class="text-[10px] mono text-indigo-500">{{ (c.score * 100).toFixed(0) }}%</span>
              </div>
              <div class="text-[10px] text-ink-3 mt-1 flex items-center gap-2">
                <span>{{ c.version }}</span>
                <span class="tag" :class="`tag-${c.classification}`">{{ c.classification }}</span>
                <span>{{ c.location?.section || '正文' }}</span>
              </div>
            </button>
          </div>
        </div>

        <div class="rounded-xl bg-slate-900 text-slate-300 p-3">
          <div class="text-[11px] font-semibold text-white flex items-center gap-1.5"><Icon name="shield" :size="13" /> 安全红线</div>
          <ul class="mt-2 space-y-1.5 text-[10px] leading-4 text-slate-400">
            <li>· 敏感问题强制本地模型，本地故障返回 503</li>
            <li>· 无命中严格拒答并登记知识缺口</li>
            <li>· 出云前手机号 / 身份证 / 邮箱自动脱敏</li>
            <li>· 原文预览叠加姓名工号时间水印</li>
          </ul>
        </div>
      </div>
    </aside>

    <DocumentPreviewDialog v-model="previewOpen" :doc-id="previewDocId" />
  </div>
</template>
