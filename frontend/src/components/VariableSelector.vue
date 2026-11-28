<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import Icon from '@/components/Icon.vue'
import {
  SYSTEM_VARS,
  refCapsule,
  typeLabel,
  type OutputVar,
  type VariableSource,
  type VariableValue,
} from '@/utils/workflowVars'

const props = withDefaults(
  defineProps<{
    modelValue?: VariableValue | null
    sources: VariableSource[]
    nodes?: any[]
    refOnly?: boolean
    placeholder?: string
  }>(),
  {
    modelValue: null,
    nodes: () => [],
    refOnly: false,
    placeholder: '选择变量',
  },
)

const emit = defineEmits<{
  (e: 'update:modelValue', value: VariableValue | null): void
}>()

const open = ref(false)
const mode = ref<'ref' | 'literal'>('ref')
const active = ref<string>('__sys__')
const literal = ref('')

const isRef = computed(() => props.modelValue?.value_type === 'ref')
const isLiteral = computed(
  () => props.modelValue?.value_type === 'literal' && !!props.modelValue?.value,
)

const capsule = computed(() => refCapsule(props.modelValue, props.nodes))

const activeOutputs = computed<OutputVar[]>(() => {
  if (active.value === '__sys__') return SYSTEM_VARS
  const src = props.sources.find((s) => s.id === active.value)
  return src?.outputs || []
})

const activeLabel = computed(() => {
  if (active.value === '__sys__') return '系统变量'
  return props.sources.find((s) => s.id === active.value)?.label || ''
})

watch(
  () => props.modelValue,
  (v) => {
    mode.value = v?.value_type === 'literal' ? 'literal' : 'ref'
    literal.value = v?.value_type === 'literal' ? v.value || '' : ''
  },
  { immediate: true },
)

watch(
  () => props.sources.map((s) => s.id).join(','),
  () => {
    if (active.value !== '__sys__' && !props.sources.some((s) => s.id === active.value)) {
      active.value = props.sources[0]?.id || '__sys__'
    }
  },
)

function pickRef(sourceId: string, field: string) {
  emit('update:modelValue', { value_type: 'ref', ref_node_id: sourceId, ref_field: field })
  open.value = false
}

function pickChild(sourceId: string, parent: OutputVar, child: OutputVar) {
  pickRef(sourceId, `${parent.name}.${child.name}`)
}

function applyLiteral() {
  emit('update:modelValue', { value_type: 'literal', value: literal.value })
  open.value = false
}

function clear() {
  emit('update:modelValue', null)
}

function openMenu() {
  if (!props.sources.length) active.value = '__sys__'
  else if (active.value === '__sys__' && !props.refOnly) {
    // 保持系统变量分组为默认，便于快速选 sys.*
  }
}
</script>

<template>
  <el-popover v-model:visible="open" placement="bottom-end" :width="336" trigger="click" popper-class="vs-popper">
    <template #reference>
      <button
        type="button"
        class="vs-trigger"
        :class="{ filled: isRef, literal: isLiteral }"
        @click="openMenu"
      >
        <template v-if="isRef">
          <span class="vs-dot"></span>
          <span class="vs-text" :title="capsule">{{ capsule }}</span>
          <span class="vs-clear" title="清除" @click.stop="clear"><Icon name="close" :size="10" /></span>
        </template>
        <template v-else-if="isLiteral">
          <span class="vs-text literal-text" :title="modelValue?.value">{{ modelValue?.value }}</span>
          <span class="vs-clear" title="清除" @click.stop="clear"><Icon name="close" :size="10" /></span>
        </template>
        <template v-else>
          <span class="vs-placeholder">{{ placeholder }}</span>
          <Icon name="arrow" :size="11" class="opacity-50" />
        </template>
      </button>
    </template>

    <div>
      <div v-if="!refOnly" class="flex items-center gap-1 p-0.5 rounded-lg bg-surface-2 mb-2">
        <button
          class="flex-1 py-1 rounded-md text-[11px] font-medium transition"
          :class="mode === 'ref' ? 'bg-white text-primary shadow-sm' : 'text-ink-3'"
          @click="mode = 'ref'"
        >
          引用上游变量
        </button>
        <button
          class="flex-1 py-1 rounded-md text-[11px] font-medium transition"
          :class="mode === 'literal' ? 'bg-white text-primary shadow-sm' : 'text-ink-3'"
          @click="mode = 'literal'"
        >
          手动输入
        </button>
      </div>

      <div v-if="mode === 'ref'" class="flex gap-2 h-[226px]">
        <div class="w-[132px] flex-none border-r border-line pr-1 overflow-y-auto">
          <div class="vs-group">系统变量</div>
          <button
            class="vs-source"
            :class="{ active: active === '__sys__' }"
            @click="active = '__sys__'"
            @mouseenter="active = '__sys__'"
          >
            <span class="vs-source-icon" style="background: #64748b"><Icon name="key" :size="11" /></span>
            <span class="truncate">系统变量</span>
            <Icon name="arrow" :size="10" class="ml-auto opacity-40" />
          </button>

          <div class="vs-group">上游节点</div>
          <button
            v-for="s in sources"
            :key="s.id"
            class="vs-source"
            :class="{ active: active === s.id }"
            @click="active = s.id"
            @mouseenter="active = s.id"
          >
            <span class="vs-source-icon" :style="{ background: s.color }"><Icon :name="s.icon" :size="11" /></span>
            <span class="truncate">{{ s.label }}</span>
            <Icon name="arrow" :size="10" class="ml-auto opacity-40" />
          </button>
          <div v-if="!sources.length" class="px-1.5 py-2 text-[10px] text-ink-3 leading-4">
            当前节点暂无上游节点，请先连线
          </div>
        </div>

        <div class="flex-1 min-w-0 overflow-y-auto">
          <div class="vs-group !pl-0">{{ activeLabel }} · 输出变量</div>
          <template v-for="o in activeOutputs" :key="o.name">
            <button class="vs-output" @click="pickRef(active, o.name)">
              <span class="mono truncate">{{ o.name }}</span>
              <span class="vs-type">{{ typeLabel(o.type) }}</span>
            </button>
            <button
              v-for="c in o.children || []"
              :key="`${o.name}.${c.name}`"
              class="vs-output !pl-6"
              @click="pickChild(active, o, c)"
            >
              <span class="mono truncate">{{ o.name }}.{{ c.name }}</span>
              <span class="vs-type">{{ typeLabel(c.type) }}</span>
            </button>
          </template>
          <div v-if="!activeOutputs.length" class="px-1.5 py-2 text-[10px] text-ink-3">该节点未声明输出变量</div>
        </div>
      </div>

      <div v-else class="space-y-2">
        <textarea
          v-model="literal"
          class="textarea !text-[11px]"
          rows="3"
          placeholder="输入固定值，支持 {{node.field}} 插槽"
        ></textarea>
        <button class="btn btn-primary w-full !h-8" @click="applyLiteral">确定</button>
      </div>
    </div>
  </el-popover>
</template>

<style scoped>
.vs-trigger {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  min-width: 0;
  max-width: 100%;
  height: 28px;
  padding: 0 7px;
  border-radius: 7px;
  border: 1px dashed #cbd5e1;
  background: #fff;
  font-size: 11px;
  color: #94a3b8;
  transition: border-color 0.15s, background 0.15s;
}
.vs-trigger:hover {
  border-color: #818cf8;
}
.vs-trigger.filled {
  border-style: solid;
  border-color: #bfdbfe;
  background: #eff6ff;
  color: #1d4ed8;
}
.vs-trigger.literal {
  border-style: solid;
  border-color: #e2e8f0;
  background: #f8fafc;
  color: #334155;
}
.vs-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: #3b82f6;
  flex: none;
}
.vs-text {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.literal-text {
  max-width: 150px;
}
.vs-placeholder {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.vs-clear {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 14px;
  height: 14px;
  border-radius: 50%;
  color: #64748b;
  flex: none;
}
.vs-clear:hover {
  background: rgba(15, 23, 42, 0.08);
  color: #ef4444;
}
.vs-group {
  font-size: 9px;
  font-weight: 600;
  color: #94a3b8;
  padding: 4px 6px 2px;
}
.vs-source {
  display: flex;
  align-items: center;
  gap: 5px;
  width: 100%;
  padding: 4px 6px;
  border-radius: 6px;
  font-size: 11px;
  color: #334155;
  text-align: left;
}
.vs-source:hover,
.vs-source.active {
  background: #eef2ff;
  color: #4338ca;
}
.vs-source-icon {
  width: 18px;
  height: 18px;
  border-radius: 5px;
  color: #fff;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex: none;
}
.vs-output {
  display: flex;
  align-items: center;
  gap: 6px;
  width: 100%;
  padding: 4px 6px;
  border-radius: 6px;
  font-size: 11px;
  color: #334155;
  text-align: left;
}
.vs-output:hover {
  background: #eef2ff;
  color: #4338ca;
}
.vs-type {
  margin-left: auto;
  font-size: 9px;
  padding: 1px 4px;
  border-radius: 4px;
  background: #f1f5f9;
  color: #64748b;
  flex: none;
}
</style>
