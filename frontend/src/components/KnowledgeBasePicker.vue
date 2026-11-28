<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { api } from '@/api/http'
import type { KnowledgeBase } from '@/api/types'
import Icon from '@/components/Icon.vue'

const props = withDefaults(
  defineProps<{
    visible: boolean
    modelValue: string[]
    kbs: KnowledgeBase[]
  }>(),
  { modelValue: () => [] },
)

const emit = defineEmits<{
  (e: 'update:visible', value: boolean): void
  (e: 'update:modelValue', value: string[]): void
  (e: 'created', kb: KnowledgeBase): void
}>()

const selected = ref<string[]>([])
const keyword = ref('')
const showCreate = ref(false)
const creating = ref(false)
const newKb = ref({ name: '', description: '', classification: 'internal' })

const CLASS_OPTIONS = [
  { value: 'public', label: 'public · 公开' },
  { value: 'internal', label: 'internal · 内部' },
  { value: 'confidential', label: 'confidential · 机密' },
]

watch(
  () => props.visible,
  (v) => {
    if (v) {
      selected.value = [...props.modelValue]
      keyword.value = ''
      showCreate.value = false
    }
  },
)

const filtered = computed(() =>
  props.kbs.filter((k) => !keyword.value || k.name.includes(keyword.value)),
)

const selectedNames = computed(() => props.kbs.filter((k) => selected.value.includes(k.id)))

function toggle(id: string, checked: boolean) {
  const set = new Set(selected.value)
  if (checked) set.add(id)
  else set.delete(id)
  selected.value = [...set]
}

async function createKb() {
  if (!newKb.value.name.trim()) {
    ElMessage.warning('请输入知识库名称')
    return
  }
  creating.value = true
  try {
    const res = await api<{ id: string; name: string }>('/api/v1/kb/knowledge-bases', {
      method: 'POST',
      body: JSON.stringify({
        name: newKb.value.name.trim(),
        description: newKb.value.description,
        classification: newKb.value.classification,
      }),
    })
    const kb: KnowledgeBase = {
      id: res.id,
      name: res.name,
      description: newKb.value.description,
      classification: newKb.value.classification,
    }
    emit('created', kb)
    selected.value = [...selected.value, kb.id]
    newKb.value = { name: '', description: '', classification: 'internal' }
    showCreate.value = false
    ElMessage.success('知识库已创建并选中')
  } catch (e: any) {
    ElMessage.error(e.message || '创建知识库失败')
  } finally {
    creating.value = false
  }
}

function confirm() {
  emit('update:modelValue', selected.value)
  emit('update:visible', false)
}
</script>

<template>
  <el-dialog
    :model-value="visible"
    title="选择知识库"
    width="580px"
    append-to-body
    @update:model-value="emit('update:visible', $event)"
  >
    <div class="space-y-3">
      <div class="flex items-center gap-2">
        <div class="relative flex-1 min-w-0">
          <span class="absolute left-2.5 top-2.5 text-slate-400"><Icon name="search" :size="14" /></span>
          <input v-model="keyword" class="input !pl-8 !h-9" placeholder="搜索知识库名称" />
        </div>
        <button class="btn btn-sm flex-none" @click="showCreate = !showCreate">
          <Icon name="plus" :size="12" /> 新建知识库
        </button>
      </div>

      <div v-if="showCreate" class="rounded-lg border border-indigo-100 bg-indigo-50/40 p-3 space-y-2">
        <div class="flex items-center gap-2">
          <input v-model="newKb.name" class="input !h-8 flex-1" placeholder="知识库名称" />
          <select v-model="newKb.classification" class="input !h-8 w-[150px] !text-[11px]">
            <option v-for="c in CLASS_OPTIONS" :key="c.value" :value="c.value">{{ c.label }}</option>
          </select>
        </div>
        <input v-model="newKb.description" class="input !h-8" placeholder="描述（可选）" />
        <div class="flex items-center gap-2">
          <button class="btn btn-sm btn-primary" :disabled="creating" @click="createKb">
            {{ creating ? '创建中…' : '创建并选中' }}
          </button>
          <button class="btn btn-sm" @click="showCreate = false">取消</button>
          <span class="text-[10px] text-ink-3 ml-auto">机密库会强制本地推理（Fail-Closed）</span>
        </div>
      </div>

      <div class="flex items-center justify-between">
        <span class="text-[11px] text-ink-3">现有知识库（{{ filtered.length }}）</span>
        <span class="text-[11px] text-ink-3">已选 {{ selected.length }} 个</span>
      </div>

      <div class="max-h-[320px] overflow-y-auto rounded-lg border border-line divide-y divide-line">
        <label
          v-for="kb in filtered"
          :key="kb.id"
          class="flex items-center gap-2.5 px-3 py-2.5 cursor-pointer hover:bg-surface-2"
        >
          <input
            type="checkbox"
            :checked="selected.includes(kb.id)"
            @change="toggle(kb.id, ($event.target as HTMLInputElement).checked)"
          />
          <div class="min-w-0 flex-1">
            <div class="text-[12px] text-ink truncate">{{ kb.name }}</div>
            <div v-if="kb.description" class="text-[10px] text-ink-3 truncate">{{ kb.description }}</div>
          </div>
          <span class="tag flex-none" :class="`tag-${kb.classification}`">{{ kb.classification }}</span>
        </label>
        <div v-if="!filtered.length" class="px-3 py-6 text-center text-[11px] text-slate-400">
          没有匹配的知识库，可点击「新建知识库」
        </div>
      </div>

      <div v-if="selectedNames.length" class="flex flex-wrap gap-1.5">
        <span v-for="kb in selectedNames" :key="kb.id" class="tag tag-info">{{ kb.name }}</span>
      </div>
    </div>

    <template #footer>
      <button class="btn" @click="emit('update:visible', false)">取消</button>
      <button class="btn btn-primary" @click="confirm">确定（{{ selected.length }}）</button>
    </template>
  </el-dialog>
</template>
