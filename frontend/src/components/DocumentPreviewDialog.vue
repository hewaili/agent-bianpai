<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { api, getToken } from '@/api/http'
import type { DocItem } from '@/api/types'
import Icon from '@/components/Icon.vue'
import WatermarkViewer from '@/components/WatermarkViewer.vue'

const props = defineProps<{ modelValue: boolean; docId: string | null }>()
const emit = defineEmits<{ (e: 'update:modelValue', v: boolean): void }>()

const loading = ref(false)
const content = ref('')
const document = ref<DocItem | null>(null)
const watermark = ref<{ name: string; employee_no: string; timestamp: string; text: string } | null>(null)
const downloadAllowed = ref(false)

const visible = computed({
  get: () => props.modelValue,
  set: (v: boolean) => emit('update:modelValue', v),
})

async function load() {
  if (!props.docId) return
  loading.value = true
  content.value = ''
  try {
    const data = await api<any>(`/api/v1/kb/documents/${props.docId}/preview`)
    document.value = data.document
    content.value = data.content || '（该文档为图纸/二进制附件，仅提供元数据与受控预览）'
    watermark.value = data.watermark
    downloadAllowed.value = data.download_allowed
  } catch (e: any) {
    ElMessage.error(e.message || '预览失败')
    visible.value = false
  } finally {
    loading.value = false
  }
}

watch(
  () => [props.modelValue, props.docId],
  ([open]) => {
    if (open) load()
  },
  { immediate: true },
)

async function download() {
  if (!document.value) return
  try {
    const res = await fetch(`/api/v1/kb/documents/${document.value.id}/download`, {
      headers: { Authorization: `Bearer ${getToken()}` },
    })
    if (!res.ok) {
      const j = await res.json().catch(() => null)
      throw new Error(j?.message || '下载被拒绝')
    }
    const blob = await res.blob()
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = `${document.value.title}.${document.value.file_ext}`
    a.click()
    URL.revokeObjectURL(url)
  } catch (e: any) {
    ElMessage.error(e.message || '下载失败')
  }
}

async function requestDownload() {
  if (!document.value) return
  try {
    await api(`/api/v1/kb/documents/${document.value.id}/request-download`, { method: 'POST' })
    ElMessage.success('已提交下载审批申请，请等待归口负责人处理')
  } catch (e: any) {
    ElMessage.error(e.message || '申请失败')
  }
}
</script>

<template>
  <el-dialog v-model="visible" width="880px" :show-close="true" append-to-body destroy-on-close>
    <template #header>
      <div class="flex items-center gap-3">
        <span class="w-9 h-9 rounded-lg bg-indigo-50 text-primary flex items-center justify-center">
          <Icon name="file" :size="17" />
        </span>
        <div class="min-w-0">
          <div class="text-[15px] font-semibold text-ink truncate">
            {{ document?.title || '文档受控预览' }}
          </div>
          <div class="text-[11px] text-ink-3 flex items-center gap-2 mt-0.5">
            <span>{{ document?.kb_name || '知识库' }}</span>
            <span>·</span>
            <span>{{ document?.version }}</span>
            <span v-if="document" class="tag" :class="`tag-${document.classification}`">{{ document.classification }}</span>
            <span v-if="document?.is_drawing" class="tag tag-warn">图纸</span>
          </div>
        </div>
      </div>
    </template>

    <div v-loading="loading">
      <WatermarkViewer v-if="watermark" :text="watermark.text" class="max-h-[56vh] overflow-y-auto">
        <div class="p-6 text-[13px] leading-7 text-ink-2 whitespace-pre-wrap break-words min-h-[220px]">
          {{ content }}
        </div>
      </WatermarkViewer>

      <div v-if="document?.is_drawing && document.drawing_metadata" class="mt-4 rounded-xl border border-line bg-surface-2 p-4">
        <div class="text-[12px] font-semibold text-ink mb-2">图纸元数据</div>
        <div class="grid grid-cols-2 md:grid-cols-3 gap-2">
          <div v-for="(v, k) in document.drawing_metadata" :key="k" class="text-[11px]">
            <span class="text-ink-3">{{ k }}：</span>
            <span class="text-ink mono">{{ v }}</span>
          </div>
        </div>
      </div>

      <div class="mt-4 flex items-start gap-2 rounded-lg bg-amber-50 border border-amber-200 px-3 py-2.5 text-[11px] text-amber-800">
        <Icon name="shield" :size="14" class="mt-0.5 flex-none" />
        <span>
          本次预览已写入审计日志，页面强制叠加「{{ watermark?.name }} {{ watermark?.employee_no }} {{ watermark?.timestamp }}」水印；
          机密文档默认禁止下载，如需原件请提交审批。
        </span>
      </div>
    </div>

    <template #footer>
      <div class="flex items-center justify-between w-full">
        <span class="text-[11px] text-ink-3">受控预览 · 水印溯源已启用</span>
        <div class="flex gap-2">
          <button v-if="!downloadAllowed" class="btn btn-sm" @click="requestDownload">
            <Icon name="key" :size="14" /> 申请下载
          </button>
          <button class="btn btn-sm btn-primary" :disabled="!downloadAllowed" @click="download">
            <Icon name="download" :size="14" /> {{ downloadAllowed ? '下载原件' : '机密禁下载' }}
          </button>
        </div>
      </div>
    </template>
  </el-dialog>
</template>
