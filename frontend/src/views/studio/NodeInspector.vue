<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import Icon from '@/components/Icon.vue'
import VariableSelector from '@/components/VariableSelector.vue'
import KnowledgeBasePicker from '@/components/KnowledgeBasePicker.vue'
import type { KnowledgeBase } from '@/api/types'
import { branchExpression, nodeMeta } from '@/constants/nodes'
import {
  loadGatewayModels,
  modelOptionLabel,
  normalizeModelValue,
  type GatewayModelOption,
} from '@/utils/gatewayModels'
import {
  nodeOutputs,
  sourceOf,
  typeLabel,
  upstreamNodes,
  type VariableSource,
} from '@/utils/workflowVars'

const props = defineProps<{
  node: any
  nodes: any[]
  edges: any[]
  kbs: KnowledgeBase[]
}>()

const emit = defineEmits<{ (e: 'remove'): void }>()

const cfg = computed<any>(() => props.node?.data?.config || {})
const nodeType = computed(() => props.node?.data?.nodeType)
const meta = computed(() => nodeMeta(nodeType.value))

const sources = computed<VariableSource[]>(() =>
  upstreamNodes(props.node?.id, props.nodes, props.edges).map(sourceOf),
)

const kbSources = computed(() => props.nodes.filter((n) => n.data?.nodeType === 'kb_retrieve'))

const outputs = computed(() => nodeOutputs(props.node))

const modelOptions = ref<GatewayModelOption[]>([])
const kbPickerOpen = ref(false)
const localKbs = ref<KnowledgeBase[]>([])
const allKbs = computed<KnowledgeBase[]>(() => {
  const ids = new Set(props.kbs.map((k) => k.id))
  return [...props.kbs, ...localKbs.value.filter((k) => !ids.has(k.id))]
})
const selectedKbs = computed(() =>
  allKbs.value.filter((k) => (cfg.value.kb_ids || []).includes(k.id)),
)

function removeKb(id: string) {
  cfg.value.kb_ids = (cfg.value.kb_ids || []).filter((k: string) => k !== id)
}

function onKbCreated(kb: KnowledgeBase) {
  if (!localKbs.value.some((k) => k.id === kb.id)) localKbs.value = [kb, ...localKbs.value]
}

onMounted(() => {
  loadGatewayModels().then((payload) => (modelOptions.value = payload.models))
  if (cfg.value.model_id) cfg.value.model_id = normalizeModelValue(cfg.value.model_id)
})

const promptField = ref<'system_prompt' | 'user_prompt'>('user_prompt')
const templateField = ref<'content_template' | 'output_template'>(
  nodeType.value === 'end' ? 'output_template' : 'content_template',
)

const TYPE_OPTIONS = ['string', 'number', 'boolean', 'object', 'array', 'file']

// 模板插槽示例统一由 JS 常量输出，避免在模板中出现裸 {{ }}
const TPL_INPUT = '{{input}}'
const TPL_REF = '{{node_id.field}}'
const TPL_ASSIGN = '{ "risk": "{{code_1.result}}" }'

const upstreamChips = computed(() => {
  const chips: { token: string; label: string }[] = []
  for (const src of sources.value) {
    for (const o of src.outputs) {
      chips.push({ token: `{{${src.id}.${o.name}}}`, label: `${src.label} · ${o.name}` })
    }
  }
  return chips
})

const localInputNames = computed(() =>
  (cfg.value.inputs || []).map((i: any) => i.name).filter(Boolean),
)

function addInput() {
  if (!Array.isArray(cfg.value.inputs)) cfg.value.inputs = []
  const n = cfg.value.inputs.length + 1
  cfg.value.inputs.push({
    name: `input_${n}`,
    type: 'string',
    value: { value_type: 'literal', value: '' },
  })
}

function removeInput(index: number) {
  cfg.value.inputs?.splice(index, 1)
}

function addStartInput() {
  if (!Array.isArray(cfg.value.inputs)) cfg.value.inputs = []
  cfg.value.inputs.push({
    name: `var_${cfg.value.inputs.length + 1}`,
    type: 'string',
    required: false,
  })
}

function addOutput() {
  if (!Array.isArray(cfg.value.outputs)) cfg.value.outputs = []
  cfg.value.outputs.push({ name: `output_${cfg.value.outputs.length + 1}`, type: 'string' })
}

function removeOutput(index: number) {
  cfg.value.outputs?.splice(index, 1)
}

function insertToken(field: string, token: string) {
  cfg.value[field] = (cfg.value[field] || '') + token
}

function syncBranch(b: any) {
  if (!b) return
  if (b.branch_id === 'default') {
    b.expression = 'default'
    return
  }
  if (b.left?.value_type === 'ref') {
    b.field = `${b.left.ref_node_id}.${b.left.ref_field}`
  }
  b.expression = branchExpression(b)
}

function onBranchLeft(b: any, value: any) {
  b.left = value
  syncBranch(b)
}

function jsonText(v: any) {
  try {
    return JSON.stringify(v ?? {}, null, 2)
  } catch {
    return '{}'
  }
}

function applyJson(key: string, e: Event) {
  try {
    cfg.value[key] = JSON.parse((e.target as HTMLTextAreaElement).value || '{}')
  } catch {
    /* 保留上一次合法值 */
  }
}

function toggleCitations(checked: boolean) {
  cfg.value.attach_citations = checked
  if (!checked) {
    cfg.value.attach_citations_from = ''
  } else if (!cfg.value.attach_citations_from && kbSources.value.length) {
    cfg.value.attach_citations_from = kbSources.value[0].id
  }
}
</script>

<template>
  <div v-if="node" class="h-full flex flex-col min-h-0">
    <div class="px-4 py-3 border-b border-line">
      <div class="flex items-center gap-2">
        <span
          class="w-8 h-8 rounded-lg text-white flex items-center justify-center flex-none"
          :style="{ background: meta.color }"
        >
          <Icon :name="meta.icon" :size="15" />
        </span>
        <div class="min-w-0 flex-1">
          <input
            v-model="node.data.label"
            class="w-full text-[13px] font-semibold text-ink bg-transparent outline-none border-b border-transparent focus:border-indigo-300"
            placeholder="节点名称"
          />
          <div class="text-[9.5px] text-ink-3 mono">{{ node.id }}</div>
        </div>
        <button class="btn btn-sm btn-danger flex-none" @click="emit('remove')">
          <Icon name="trash" :size="13" />
        </button>
      </div>
    </div>

    <div class="flex-1 min-h-0 overflow-y-auto px-4 py-3 space-y-4">
      <!-- ============ 开始节点 ============ -->
      <template v-if="nodeType === 'start'">
        <section>
          <div class="insp-head">
            <span>输入</span>
            <button class="btn btn-sm btn-ghost" @click="addStartInput"><Icon name="plus" :size="12" /> 添加</button>
          </div>
          <div class="insp-hint">变量名 / 类型 / 是否必填，创建后自动作为「开始」的输出供下游选择</div>
          <div
            v-for="(inp, i) in cfg.inputs || []"
            :key="i"
            class="flex items-center gap-1.5 mb-1.5"
          >
            <input v-model="inp.name" class="input !h-8 flex-1 min-w-0" placeholder="变量名" />
            <select v-model="inp.type" class="input !h-8 w-[88px]">
              <option v-for="t in TYPE_OPTIONS" :key="t" :value="t">{{ typeLabel(t) }}</option>
            </select>
            <label class="text-[10px] text-ink-3 flex items-center gap-1 flex-none">
              <input v-model="inp.required" type="checkbox" /> 必填
            </label>
            <button class="btn btn-sm btn-ghost !px-1.5 flex-none" @click="cfg.inputs.splice(i, 1)">
              <Icon name="close" :size="11" />
            </button>
          </div>
          <div v-if="!(cfg.inputs || []).length" class="empty !py-4">暂无输入变量</div>
        </section>

        <section>
          <div class="insp-head"><span>输出</span><span class="tag tag-info">只读</span></div>
          <div class="insp-outbox">
            <div v-for="o in outputs" :key="o.name" class="flex items-center gap-2">
              <span class="mono text-[11px]">{{ o.name }}</span>
              <span class="tag tag-info">{{ typeLabel(o.type) }}</span>
            </div>
            <div v-if="!outputs.length" class="text-[10.5px] text-slate-400">尚未定义输入变量</div>
          </div>
        </section>
      </template>

      <!-- ============ 知识检索 ============ -->
      <template v-else-if="nodeType === 'kb_retrieve'">
        <section>
          <div class="insp-head"><span>输入</span></div>
          <div class="flex items-center gap-2">
            <div class="flex items-center gap-1 flex-none w-[92px]">
              <span class="text-[11.5px] text-ink">Query</span>
              <span class="text-danger text-[10px]">*</span>
              <span class="tag tag-info">{{ typeLabel('string') }}</span>
            </div>
            <VariableSelector v-model="cfg.query" :sources="sources" :nodes="nodes" class="flex-1 min-w-0" />
          </div>
        </section>

        <section>
          <div class="insp-head">
            <span>知识库配置</span>
            <button class="btn btn-sm btn-ghost" @click="kbPickerOpen = true">
              <Icon name="plus" :size="12" /> 选择知识库
            </button>
          </div>
          <div class="rounded-lg border border-line p-2 min-h-[46px] flex flex-wrap gap-1.5">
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
            <span v-if="!selectedKbs.length" class="text-[10.5px] text-ink-3">
              未选择知识库，点击右上角选择或新建
            </span>
          </div>
          <div class="grid grid-cols-2 gap-2 mt-2">
            <div>
              <label class="field-label">Top K</label>
              <input v-model.number="cfg.top_k" type="number" min="1" max="20" class="input" />
            </div>
            <div>
              <label class="field-label">相似度阈值</label>
              <input v-model.number="cfg.score_threshold" type="number" step="0.01" min="0" max="1" class="input" />
            </div>
          </div>
          <label class="flex items-center gap-2 text-[11.5px] text-ink-2 mt-2">
            <input v-model="cfg.strict_no_hallucination" type="checkbox" />
            开启防幻觉拒答（无命中 / 仅废止资料时严格拒答）
          </label>
        </section>

        <section>
          <div class="insp-head"><span>输出</span><span class="tag tag-info">只读</span></div>
          <div class="insp-outbox space-y-1">
            <div v-for="o in outputs" :key="o.name">
              <div class="flex items-center gap-2">
                <span class="mono text-[11px]">{{ o.name }}</span>
                <span class="tag tag-info">{{ typeLabel(o.type) }}</span>
              </div>
              <div v-for="c in o.children || []" :key="c.name" class="pl-4 mt-0.5 flex items-center gap-2">
                <span class="mono text-[10px] text-ink-3">{{ c.name }}</span>
                <span class="tag">{{ typeLabel(c.type) }}</span>
              </div>
            </div>
          </div>
        </section>
      </template>

      <!-- ============ 大模型 ============ -->
      <template v-else-if="nodeType === 'llm'">
        <section>
          <div class="insp-head"><span>模型</span></div>
          <div class="space-y-2">
            <select v-model="cfg.model_id" class="input">
              <option
                v-for="m in modelOptions"
                :key="m.value"
                :value="m.value"
                :disabled="!m.available"
              >
                {{ modelOptionLabel(m) }}
              </option>
            </select>
            <div>
              <label class="field-label">Temperature · {{ cfg.temperature ?? 0.2 }}</label>
              <input v-model.number="cfg.temperature" type="range" min="0" max="1" step="0.1" class="w-full" />
            </div>
          </div>
        </section>

        <section>
          <div class="insp-head">
            <span>输入</span>
            <button class="btn btn-sm btn-ghost" @click="addInput"><Icon name="plus" :size="12" /> 添加</button>
          </div>
          <div class="text-[10px] text-ink-3 grid grid-cols-[1fr_74px] gap-2 mb-1">
            <span>变量名</span><span>变量值</span>
          </div>
          <div v-for="(inp, i) in cfg.inputs || []" :key="i" class="mb-1.5">
            <div class="flex items-center gap-1.5">
              <input v-model="inp.name" class="input !h-8 w-[86px] mono !text-[11px]" placeholder="如 input" />
              <select v-model="inp.type" class="input !h-8 w-[88px] !text-[10px]">
                <option v-for="t in TYPE_OPTIONS" :key="t" :value="t">{{ typeLabel(t) }}</option>
              </select>
              <VariableSelector v-model="inp.value" :sources="sources" :nodes="nodes" class="flex-1 min-w-0" />
              <button class="btn btn-sm btn-ghost !px-1.5 flex-none" @click="removeInput(i)">
                <Icon name="close" :size="11" />
              </button>
            </div>
          </div>
          <div v-if="!(cfg.inputs || []).length" class="empty !py-4">暂无输入变量，点击右上角添加</div>
        </section>

        <section>
          <div class="insp-head">
            <span>提示词配置</span>
            <div class="flex items-center gap-1">
              <button
                v-for="name in localInputNames"
                :key="name"
                class="chip"
                @click="insertToken(promptField, `{{${name}}}`)"
              >
                {{ name }}
              </button>
            </div>
          </div>
          <label class="field-label">系统提示词（System Prompt）</label>
          <textarea
            v-model="cfg.system_prompt"
            class="textarea"
            rows="4"
            placeholder="角色设定与回复约束"
            @focus="promptField = 'system_prompt'"
          ></textarea>
          <label class="field-label mt-2">用户提示词（User Prompt）</label>
          <textarea
            v-model="cfg.user_prompt"
            class="textarea mono !text-[11px]"
            rows="5"
            :placeholder="'例如：' + TPL_INPUT"
            @focus="promptField = 'user_prompt'"
          ></textarea>
          <div class="text-[9.5px] text-ink-3 mt-1">
            点击上方变量胶囊可插入 <span class="mono">{{ TPL_INPUT }}</span>，也兼容
            <span class="mono">{{ TPL_REF }}</span>
          </div>
        </section>

        <section>
          <div class="insp-head">
            <span>输出</span>
            <button class="btn btn-sm btn-ghost" @click="addOutput"><Icon name="plus" :size="12" /> 添加</button>
          </div>
          <div v-for="(o, i) in cfg.outputs || []" :key="i" class="flex items-center gap-1.5 mb-1.5">
            <input v-model="o.name" class="input !h-8 flex-1 mono !text-[11px]" placeholder="输出变量名" />
            <select v-model="o.type" class="input !h-8 w-[88px] !text-[10px]">
              <option v-for="t in TYPE_OPTIONS" :key="t" :value="t">{{ typeLabel(t) }}</option>
            </select>
            <button
              class="btn btn-sm btn-ghost !px-1.5 flex-none"
              :disabled="(cfg.outputs || []).length <= 1"
              @click="removeOutput(i)"
            >
              <Icon name="close" :size="11" />
            </button>
          </div>
        </section>
      </template>

      <!-- ============ 条件分支 ============ -->
      <template v-else-if="nodeType === 'condition'">
        <section>
          <div class="insp-head">
            <span>条件分支</span>
            <button
              class="btn btn-sm btn-ghost"
              @click="cfg.branches.push({ branch_id: `branch_${(cfg.branches || []).length}`, operator: '==', value: '', expression: 'default' })"
            >
              <Icon name="plus" :size="12" /> 添加
            </button>
          </div>
          <div v-for="(b, i) in cfg.branches || []" :key="i" class="rounded-lg border border-line p-2 mb-2 space-y-2">
            <div class="flex items-center gap-2">
              <span class="text-[10px] mono px-1.5 py-0.5 rounded bg-surface-2 text-ink-2">{{ b.branch_id }}</span>
              <span v-if="b.branch_id === 'default'" class="tag tag-warn">默认出口</span>
              <button
                v-if="b.branch_id !== 'default'"
                class="btn btn-sm btn-ghost !px-1.5 ml-auto"
                @click="cfg.branches.splice(i, 1)"
              >
                <Icon name="close" :size="11" />
              </button>
            </div>
            <template v-if="b.branch_id !== 'default'">
              <VariableSelector :model-value="b.left || null" :sources="sources" :nodes="nodes" ref-only placeholder="选择上游变量" @update:model-value="onBranchLeft(b, $event)" />
              <div class="flex items-center gap-1.5">
                <select v-model="b.operator" class="input !h-8 w-[72px] mono !text-[11px]" @change="syncBranch(b)">
                  <option value="==">==</option>
                  <option value="!=">!=</option>
                  <option value=">">&gt;</option>
                  <option value=">=">&gt;=</option>
                  <option value="<">&lt;</option>
                  <option value="<=">&lt;=</option>
                </select>
                <input v-model="b.value" class="input !h-8 flex-1 mono !text-[11px]" placeholder="比较值" @input="syncBranch(b)" />
              </div>
              <div class="text-[9.5px] text-ink-3 mono truncate">表达式：{{ b.expression }}</div>
            </template>
            <div v-else class="text-[10px] text-ink-3">以上分支均不命中时走此出口</div>
          </div>
        </section>

        <section>
          <div class="insp-head"><span>输出</span></div>
          <div v-for="(o, i) in cfg.outputs || []" :key="i" class="flex items-center gap-1.5 mb-1.5">
            <input v-model="o.name" class="input !h-8 flex-1 mono !text-[11px]" />
            <select v-model="o.type" class="input !h-8 w-[88px] !text-[10px]">
              <option v-for="t in TYPE_OPTIONS" :key="t" :value="t">{{ typeLabel(t) }}</option>
            </select>
          </div>
        </section>
      </template>

      <!-- ============ Python 代码 ============ -->
      <template v-else-if="nodeType === 'code_python'">
        <div class="rounded-lg bg-rose-50 border border-rose-200 p-2.5 text-[10.5px] text-rose-700 leading-5">
          代码仅在独立无网沙箱容器执行（network_mode: none、内存 ≤ 256MB），主进程不会执行用户代码。
        </div>
        <section>
          <div class="insp-head">
            <span>输入</span>
            <button class="btn btn-sm btn-ghost" @click="addInput"><Icon name="plus" :size="12" /> 添加</button>
          </div>
          <div v-for="(inp, i) in cfg.inputs || []" :key="i" class="flex items-center gap-1.5 mb-1.5">
            <input v-model="inp.name" class="input !h-8 w-[86px] mono !text-[11px]" placeholder="变量名" />
            <VariableSelector v-model="inp.value" :sources="sources" :nodes="nodes" class="flex-1 min-w-0" />
            <button class="btn btn-sm btn-ghost !px-1.5 flex-none" @click="removeInput(i)">
              <Icon name="close" :size="11" />
            </button>
          </div>
          <div v-if="!(cfg.inputs || []).length" class="empty !py-4">暂无输入变量</div>
        </section>
        <section>
          <div class="insp-head"><span>代码</span></div>
          <textarea v-model="cfg.code" class="textarea mono !text-[11px] !leading-5" rows="12"></textarea>
          <div class="mt-2">
            <label class="field-label">超时（秒）</label>
            <input v-model.number="cfg.timeout_sec" type="number" min="1" max="10" class="input" />
          </div>
        </section>
        <section>
          <div class="insp-head"><span>输出</span></div>
          <div v-for="(o, i) in cfg.outputs || []" :key="i" class="flex items-center gap-1.5 mb-1.5">
            <input v-model="o.name" class="input !h-8 flex-1 mono !text-[11px]" />
            <select v-model="o.type" class="input !h-8 w-[88px] !text-[10px]">
              <option v-for="t in TYPE_OPTIONS" :key="t" :value="t">{{ typeLabel(t) }}</option>
            </select>
          </div>
        </section>
      </template>

      <!-- ============ 输入节点 ============ -->
      <template v-else-if="nodeType === 'input'">
        <section>
          <div class="insp-head">
            <span>输入变量</span>
            <button class="btn btn-sm btn-ghost" @click="addInput"><Icon name="plus" :size="12" /> 添加</button>
          </div>
          <div class="insp-hint">从开始节点或上游读取变量（支持文件），作为本节点输出供下游引用</div>
          <div v-for="(inp, i) in cfg.inputs || []" :key="i" class="flex items-center gap-1.5 mb-1.5">
            <input v-model="inp.name" class="input !h-8 w-[86px] mono !text-[11px]" placeholder="变量名" />
            <select v-model="inp.type" class="input !h-8 w-[88px] !text-[10px]">
              <option v-for="t in TYPE_OPTIONS" :key="t" :value="t">{{ typeLabel(t) }}</option>
            </select>
            <VariableSelector v-model="inp.value" :sources="sources" :nodes="nodes" class="flex-1 min-w-0" />
            <button class="btn btn-sm btn-ghost !px-1.5 flex-none" @click="removeInput(i)">
              <Icon name="close" :size="11" />
            </button>
          </div>
          <div v-if="!(cfg.inputs || []).length" class="empty !py-4">
            未配置映射时将透传开始节点的全部输入
          </div>
        </section>

        <section>
          <div class="insp-head"><span>输出</span><span class="tag tag-info">只读</span></div>
          <div class="insp-outbox">
            <div v-for="o in outputs" :key="o.name" class="flex items-center gap-2">
              <span class="mono text-[11px]">{{ o.name }}</span>
              <span class="tag tag-info">{{ typeLabel(o.type) }}</span>
            </div>
            <div v-if="!outputs.length" class="text-[10.5px] text-slate-400">尚未配置输入变量</div>
          </div>
        </section>
      </template>

      <!-- ============ 输出节点 ============ -->
      <template v-else-if="nodeType === 'output'">
        <section>
          <div class="insp-head"><span>消息内容</span></div>
          <div class="insp-hint">
            执行到该节点时立即把文字推送到对话流，可用于「正在查询…」「已检索到 3 篇资料」等过程提示
          </div>
          <div v-if="upstreamChips.length" class="flex flex-wrap gap-1 mb-1.5">
            <button
              v-for="c in upstreamChips"
              :key="`out-${c.token}`"
              class="chip"
              @click="insertToken('message_template', c.token)"
            >
              {{ c.label }}
            </button>
          </div>
          <textarea
            v-model="cfg.message_template"
            class="textarea"
            rows="4"
            placeholder="如：正在查询知识库，请稍候…"
          ></textarea>
          <label class="flex items-center gap-2 text-[11.5px] text-ink-2 mt-2">
            <input v-model="cfg.is_final" type="checkbox" /> 作为最终回答（覆盖对话正文）
          </label>
          <label v-if="!cfg.is_final" class="flex items-center gap-2 text-[11.5px] text-ink-2 mt-1">
            <input v-model="cfg.append_newline" type="checkbox" /> 消息后追加换行
          </label>
        </section>

        <section>
          <div class="insp-head"><span>输出</span></div>
          <div v-for="(o, i) in cfg.outputs || []" :key="i" class="flex items-center gap-1.5 mb-1.5">
            <input v-model="o.name" class="input !h-8 flex-1 mono !text-[11px]" />
            <select v-model="o.type" class="input !h-8 w-[88px] !text-[10px]">
              <option v-for="t in TYPE_OPTIONS" :key="t" :value="t">{{ typeLabel(t) }}</option>
            </select>
          </div>
        </section>
      </template>

      <!-- ============ 回复 / 结束 ============ -->
      <template v-else-if="nodeType === 'reply' || nodeType === 'end'">
        <section>
          <div class="insp-head">
            <span>输入</span>
            <button class="btn btn-sm btn-ghost" @click="addInput"><Icon name="plus" :size="12" /> 添加</button>
          </div>
          <div v-for="(inp, i) in cfg.inputs || []" :key="i" class="flex items-center gap-1.5 mb-1.5">
            <input v-model="inp.name" class="input !h-8 w-[86px] mono !text-[11px]" placeholder="如 content" />
            <VariableSelector v-model="inp.value" :sources="sources" :nodes="nodes" class="flex-1 min-w-0" />
            <button class="btn btn-sm btn-ghost !px-1.5 flex-none" @click="removeInput(i)">
              <Icon name="close" :size="11" />
            </button>
          </div>
          <div v-if="!(cfg.inputs || []).length" class="empty !py-3">未绑定输入变量时使用下方模板</div>
        </section>

        <section>
          <div class="insp-head">
            <span>{{ nodeType === 'end' ? '输出模板' : '回复模板' }}</span>
          </div>
          <div v-if="upstreamChips.length" class="flex flex-wrap gap-1 mb-1.5">
            <button v-for="c in upstreamChips" :key="c.token" class="chip" @click="insertToken(templateField, c.token)">
              {{ c.label }}
            </button>
          </div>
          <textarea
            v-model="cfg[templateField]"
            class="textarea mono !text-[11px]"
            rows="5"
            placeholder="可插入上游变量或填写正文"
            @focus="templateField = nodeType === 'end' ? 'output_template' : 'content_template'"
          ></textarea>
          <label v-if="nodeType === 'reply'" class="flex items-center gap-2 text-[11.5px] text-ink-2 mt-2">
            <input :checked="!!cfg.attach_citations_from" type="checkbox" @change="toggleCitations(($event.target as HTMLInputElement).checked)" />
            引用溯源（附加检索来源）
          </label>
          <div v-if="nodeType === 'reply' && cfg.attach_citations_from" class="mt-1">
            <select v-model="cfg.attach_citations_from" class="input">
              <option v-for="n in kbSources" :key="n.id" :value="n.id">{{ n.id }}</option>
            </select>
          </div>
          <label v-if="nodeType === 'end'" class="flex items-center gap-2 text-[11.5px] text-ink-2 mt-2">
            <input v-model="cfg.attach_citations" type="checkbox" /> 附加引用溯源
          </label>
          <label v-if="nodeType === 'reply'" class="flex items-center gap-2 text-[11.5px] text-ink-2 mt-2">
            <input v-model="cfg.record_knowledge_gap" type="checkbox" /> 同时登记知识缺口工单
          </label>
        </section>

        <section>
          <div class="insp-head"><span>输出</span></div>
          <div v-for="(o, i) in cfg.outputs || []" :key="i" class="flex items-center gap-1.5 mb-1.5">
            <input v-model="o.name" class="input !h-8 flex-1 mono !text-[11px]" />
            <select v-model="o.type" class="input !h-8 w-[88px] !text-[10px]">
              <option v-for="t in TYPE_OPTIONS" :key="t" :value="t">{{ typeLabel(t) }}</option>
            </select>
          </div>
        </section>
      </template>

      <!-- ============ 工具调用（历史节点） ============ -->
      <template v-else-if="nodeType === 'tool_call'">
        <section>
          <div class="insp-head"><span>工具</span></div>
          <div class="text-[11px] text-ink-3">
            工具调用节点由工具链模块提供；如需在画布中挂载工具，请在「工具链与测试台」完成双层鉴权配置。
          </div>
        </section>
      </template>

      <!-- ============ 变量赋值（历史节点） ============ -->
      <template v-else-if="nodeType === 'assign'">
        <section>
          <div class="insp-head"><span>变量赋值（JSON）</span></div>
          <textarea
            class="textarea mono !text-[11px]"
            rows="6"
            :value="jsonText(cfg.assignments)"
            @input="applyJson('assignments', $event)"
          ></textarea>
          <div class="text-[10px] text-ink-3 mt-1">
            值支持插槽，例如 <span class="mono">{{ TPL_ASSIGN }}</span>
          </div>
        </section>
      </template>

      <div v-else class="text-[11.5px] text-ink-3 py-6 text-center">该节点无需额外配置</div>
    </div>

    <KnowledgeBasePicker
      v-model:visible="kbPickerOpen"
      v-model="cfg.kb_ids"
      :kbs="allKbs"
      @created="onKbCreated"
    />
  </div>
</template>

<style scoped>
.insp-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  font-size: 11.5px;
  font-weight: 600;
  color: #334155;
  margin-bottom: 6px;
}
.insp-hint {
  font-size: 10px;
  color: #94a3b8;
  margin-bottom: 6px;
  line-height: 1.5;
}
.insp-outbox {
  border: 1px solid #e2e8f0;
  border-radius: 8px;
  padding: 8px 9px;
  background: #f8fafc;
}
.chip {
  font-size: 9.5px;
  padding: 1px 6px;
  border-radius: 999px;
  border: 1px solid #c7d2fe;
  background: #eef2ff;
  color: #4338ca;
  max-width: 120px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.chip:hover {
  background: #e0e7ff;
}
</style>
