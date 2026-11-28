<script setup lang="ts">
import { computed, nextTick, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { api, streamChat, type SseEvent } from '@/api/http'
import type { Citation } from '@/api/types'
import Icon from '@/components/Icon.vue'

interface TraceEvent {
  type: string
  node: string
  label?: string
  node_type?: string
  detail?: any
  latency_ms?: number
  ts: number
}

interface Msg {
  role: 'user' | 'assistant'
  content: string
  citations?: Citation[]
  route?: string | null
  routeReason?: string | null
  forcedLocal?: boolean
  piiMasked?: boolean
  events?: TraceEvent[]
  streaming?: boolean
  error?: string
}

const props = withDefaults(
  defineProps<{
    agentId: string
    dsl?: any | null
    agentName?: string
    suggestions?: string[]
    height?: string
  }>(),
  {
    dsl: null,
    agentName: '',
    suggestions: () => [
      '出差住宿标准是多少？子公司是否适用？',
      'RV-3200 减速箱装配扭矩要求是多少？',
      '公司费用报销的审批时效是多久？',
    ],
    height: '100%',
  },
)

const emit = defineEmits<{
  (e: 'citation-click', citation: Citation): void
  (e: 'run-complete', payload: { citations: Citation[]; route: string | null; events: TraceEvent[] }): void
}>()

const messages = ref<Msg[]>([])
const input = ref('')
const streaming = ref(false)
const attachment = ref<{ name: string; text: string; char_count?: number } | null>(null)
const uploading = ref(false)
const listRef = ref<HTMLElement | null>(null)
const expanded = ref<Record<number, boolean>>({})
let controller: AbortController | null = null

const routeLabel = computed(() => (route: string | null | undefined) => {
  if (route === 'local_vllm') return { text: '本地推理（已锁死）', cls: 'tag-warn' }
  if (route === 'cloud_api') return { text: '云端 API（已脱敏）', cls: 'tag-info' }
  if (route === 'blocked_fail_closed') return { text: 'Fail-Closed 阻断', cls: 'tag-danger' }
  return { text: '未调用模型', cls: 'tag-info' }
})

function routeReasonLabel(reason?: string | null) {
  const map: Record<string, string> = {
    airgap: '气隙模式',
    kb_classification: '挂载高密级知识库',
    sensitive: '命中敏感词 / 图纸编号',
    cloud_unavailable: '云端未配置',
    user_local: '已指定本地模型',
    auto_route: '自动路由',
  }
  return reason ? map[reason] || reason : '安全策略'
}

function scrollBottom() {
  nextTick(() => {
    if (listRef.value) listRef.value.scrollTop = listRef.value.scrollHeight
  })
}

function toggle(idx: number) {
  expanded.value[idx] = !expanded.value[idx]
}

async function onPickFile(e: Event) {
  const el = e.target as HTMLInputElement
  const file = el.files?.[0]
  el.value = ''
  if (!file) return
  uploading.value = true
  try {
    const form = new FormData()
    form.append('file', file)
    const res = await api<any>('/api/v1/kb/files/upload', { method: 'POST', body: form })
    attachment.value = { name: res.name, text: res.text, char_count: res.char_count }
    ElMessage.success(`已解析 ${res.name}（${res.char_count} 字）`)
  } catch (err: any) {
    ElMessage.error(err.message || '文件上传失败')
  } finally {
    uploading.value = false
  }
}

async function send(text?: string) {
  if (streaming.value) return
  const base = (text ?? input.value).trim()
  const att = attachment.value
  if (!base && !att) return
  const query = att
    ? `${base || '请阅读附件并据此回答。'}\n\n【附件：${att.name}】\n${att.text}`
    : base
  input.value = ''
  attachment.value = null
  messages.value.push({ role: 'user', content: query })
  const idx = messages.value.push({ role: 'assistant', content: '', streaming: true }) - 1
  const msg = messages.value[idx]
  streaming.value = true
  const events: TraceEvent[] = []
  msg.events = events
  controller = new AbortController()
  scrollBottom()

  try {
    await streamChat(
      props.agentId,
      { query, dsl: props.dsl || undefined },
      (evt: SseEvent) => {
        if (evt.type === 'token') {
          msg.content += evt.text || ''
          scrollBottom()
        } else if (evt.type === 'citation') {
          msg.citations = evt.citations || []
        } else if (evt.type === 'node_start') {
          events.push({ type: 'node_start', node: evt.node, label: evt.label, node_type: evt.node_type, ts: Date.now() })
        } else if (evt.type === 'node_end') {
          const target = [...events].reverse().find((e) => e.type === 'node_start' && e.node === evt.node)
          if (target) target.latency_ms = evt.latency_ms
        } else if (evt.type === 'trace') {
          events.push({ type: 'trace', node: evt.node, node_type: evt.node_type, detail: evt.detail, ts: Date.now() })
          if (evt.detail?.forced_local) {
            msg.forcedLocal = true
            msg.routeReason = evt.detail.route_reason || null
          }
          if (evt.detail?.pii_masked) msg.piiMasked = true
        } else if (evt.type === 'error') {
          msg.error = evt.message
        } else if (evt.type === 'done') {
          msg.route = evt.route || null
          msg.routeReason = evt.route_reason || msg.routeReason || null
          if (evt.forced_local) msg.forcedLocal = true
          if (evt.pii_masked) msg.piiMasked = true
          if (!msg.content && evt.reply) msg.content = evt.reply
          if (evt.citations?.length) msg.citations = evt.citations
          msg.streaming = false
          emit('run-complete', {
            citations: msg.citations || [],
            route: msg.route || null,
            events,
          })
        }
        scrollBottom()
      },
      controller.signal,
    )
  } catch (e: any) {
    if (e?.name !== 'AbortError') {
      msg.error = e?.message || '请求失败'
      ElMessage.error(msg.error)
    }
  } finally {
    msg.streaming = false
    streaming.value = false
    controller = null
    scrollBottom()
  }
}

function stop() {
  controller?.abort()
  streaming.value = false
}

function reset() {
  controller?.abort()
  messages.value = []
  input.value = ''
  attachment.value = null
  streaming.value = false
}

defineExpose({ reset, send })
</script>

<template>
  <div class="flex flex-col min-h-0" :style="{ height }">
    <div ref="listRef" class="flex-1 min-h-0 overflow-y-auto px-5 py-4 space-y-5">
      <div v-if="messages.length === 0" class="h-full flex flex-col items-center justify-center text-center">
        <div class="w-14 h-14 rounded-2xl bg-gradient-to-br from-indigo-500 to-violet-500 text-white flex items-center justify-center shadow-lg shadow-indigo-200">
          <Icon name="spark" :size="26" />
        </div>
        <div class="text-[16px] font-semibold text-ink mt-4">{{ agentName || '智能问答助手' }}</div>
        <div class="text-[12px] text-ink-3 mt-1 max-w-[380px] leading-6">
          回答严格基于您有权查阅的有效资料，附带引用溯源；无命中时严格拒答并自动登记知识缺口。
        </div>
        <div class="flex flex-wrap justify-center gap-2 mt-5 max-w-[520px]">
          <button
            v-for="s in suggestions"
            :key="s"
            class="text-[12px] px-3 py-1.5 rounded-full border border-line bg-white hover:border-indigo-300 hover:text-primary transition"
            @click="send(s)"
          >
            {{ s }}
          </button>
        </div>
      </div>

      <div v-for="(m, i) in messages" :key="i" class="flex gap-3" :class="m.role === 'user' ? 'justify-end' : ''">
        <div v-if="m.role === 'assistant'" class="w-8 h-8 rounded-lg bg-indigo-50 text-primary flex items-center justify-center flex-none mt-0.5">
          <Icon name="spark" :size="15" />
        </div>
        <div :class="m.role === 'user' ? 'max-w-[78%]' : 'max-w-[86%] min-w-0'">
          <div
            class="rounded-xl2 px-4 py-3 text-[13px] leading-6 whitespace-pre-wrap break-words"
            :class="m.role === 'user' ? 'bg-primary text-white' : 'bg-white border border-line shadow-sm text-ink'"
          >
            <span v-if="m.content">{{ m.content }}</span>
            <span v-else-if="m.streaming" class="text-ink-3">正在检索并生成回答…</span>
            <div v-if="m.error" class="mt-2 text-[12px] text-danger">[错误] {{ m.error }}</div>
          </div>

          <div v-if="m.role === 'assistant' && m.citations?.length" class="mt-2 flex flex-wrap gap-1.5">
            <button
              v-for="(c, ci) in m.citations"
              :key="ci"
              class="inline-flex items-center gap-1.5 text-[11px] px-2 py-1 rounded-md border border-indigo-100 bg-indigo-50/60 text-indigo-700 hover:bg-indigo-100 transition"
              @click="emit('citation-click', c)"
            >
              <Icon name="file" :size="12" />
              {{ c.doc_title }} {{ c.version }}
              <span class="text-indigo-400 mono">{{ (c.score * 100).toFixed(0) }}%</span>
            </button>
          </div>

          <div v-if="m.role === 'assistant' && m.route" class="mt-2 flex items-center gap-2 flex-wrap">
            <span class="tag" :class="routeLabel(m.route).cls">{{ routeLabel(m.route).text }}</span>
            <span v-if="m.piiMasked" class="tag tag-info">PII 已脱敏</span>
            <button class="text-[11px] text-ink-3 hover:text-primary inline-flex items-center gap-1" @click="toggle(i)">
              <Icon name="branch" :size="12" />
              {{ expanded[i] ? '收起运行轨迹' : `运行轨迹（${m.events?.filter((e) => e.type === 'node_start').length || 0} 节点）` }}
            </button>
          </div>

          <div
            v-if="m.role === 'assistant' && m.forcedLocal"
            class="mt-2 rounded-lg bg-amber-50 border border-amber-200 px-2.5 py-1.5 text-[11px] text-amber-700 leading-5"
          >
            命中敏感策略，已自动切回本地模型
            <span class="text-amber-500">（{{ routeReasonLabel(m.routeReason) }}）</span>
          </div>

          <div v-if="expanded[i] && m.events?.length" class="mt-2 rounded-xl border border-line bg-surface-2 p-3 space-y-1.5">
            <div
              v-for="(ev, ei) in m.events"
              :key="ei"
              class="flex items-start gap-2 text-[11px] leading-5"
            >
              <span class="mt-1.5 w-1.5 h-1.5 rounded-full flex-none" :class="ev.type === 'node_start' ? 'bg-emerald-500' : 'bg-indigo-400'"></span>
              <span class="mono text-ink-3 flex-none w-[118px] truncate">
                {{ ev.label || ev.node }}
              </span>
              <span v-if="ev.type === 'node_start'" class="text-ink-2">
                {{ ev.node_type }}<span v-if="ev.latency_ms != null" class="text-emerald-600 mono"> · {{ ev.latency_ms }}ms</span>
              </span>
              <span v-else class="text-ink-3 break-all">{{ JSON.stringify(ev.detail) }}</span>
            </div>
          </div>
        </div>
        <div v-if="m.role === 'user'" class="w-8 h-8 rounded-lg bg-slate-200 text-slate-600 flex items-center justify-center flex-none mt-0.5 text-[12px] font-semibold">
          {{ (m.content || '我').slice(0, 1) }}
        </div>
      </div>
    </div>

    <div class="flex-none border-t border-line bg-white p-3">
      <div
        v-if="attachment"
        class="flex items-center gap-2 mb-2 rounded-lg bg-surface-2 border border-line px-2 py-1.5"
      >
        <Icon name="file" :size="12" class="text-primary" />
        <span class="text-[11px] text-ink truncate">{{ attachment.name }}</span>
        <span class="text-[10px] text-ink-3 flex-none">{{ attachment.char_count }} 字</span>
        <button class="ml-auto text-ink-3 hover:text-danger" @click="attachment = null">
          <Icon name="close" :size="11" />
        </button>
      </div>
      <div class="flex items-end gap-2">
        <label class="btn !h-10 !px-3 cursor-pointer flex-none" title="上传附件（解析后随问题发送）">
          <Icon name="upload" :size="15" />
          <input
            type="file"
            class="hidden"
            accept=".txt,.md,.markdown,.csv,.pdf,.docx,.xlsx,.pptx"
            :disabled="uploading || streaming"
            @change="onPickFile"
          />
        </label>
        <textarea
          v-model="input"
          rows="1"
          class="textarea !min-h-[40px] max-h-[120px]"
          :placeholder="uploading ? '附件解析中…' : '输入问题，Enter 发送 / Shift+Enter 换行'"
          @keydown.enter.exact.prevent="send()"
        ></textarea>
        <button v-if="streaming" class="btn btn-danger !h-10" @click="stop">
          <Icon name="close" :size="15" /> 停止
        </button>
        <button v-else class="btn btn-primary !h-10 !px-4" :disabled="!input.trim()" @click="send()">
          <Icon name="arrow" :size="15" /> 发送
        </button>
      </div>
      <div class="text-[10px] text-slate-400 mt-1.5 flex items-center gap-2">
        <span>严格拒答 · 引用溯源 · 出云 PII 脱敏</span>
        <span class="ml-auto mono">SSE · LangGraph</span>
      </div>
    </div>
  </div>
</template>
