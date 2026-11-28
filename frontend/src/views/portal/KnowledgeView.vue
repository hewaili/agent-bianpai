<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { api } from '@/api/http'
import type { DocItem, KnowledgeBase } from '@/api/types'
import { useAuthStore } from '@/stores/auth'
import Icon from '@/components/Icon.vue'
import DocumentPreviewDialog from '@/components/DocumentPreviewDialog.vue'

const auth = useAuthStore()
const canEdit = computed(() => auth.isDeveloper)

const tab = ref<'docs' | 'gaps' | 'kbs'>('docs')
const docs = ref<DocItem[]>([])
const kbs = ref<KnowledgeBase[]>([])
const gaps = ref<any[]>([])
const loading = ref(false)
const search = ref('')

const previewOpen = ref(false)
const previewDocId = ref<string | null>(null)

const uploadOpen = ref(false)
const uploading = ref(false)
const uploadForm = ref({
  kb_id: '',
  title: '',
  classification: 'internal',
  folder_path: '/',
  is_drawing: false,
  drawing_metadata: '{}',
})
const uploadFile = ref<File | null>(null)

const kbOpen = ref(false)
const kbForm = ref({ name: '', description: '', classification: 'internal' })

const filteredDocs = computed(() =>
  docs.value.filter(
    (d) => !search.value || d.title.includes(search.value) || (d.kb_name || '').includes(search.value),
  ),
)

const classificationLabel: Record<string, string> = { public: '公开', internal: '内部', confidential: '机密' }
const statusLabel: Record<string, string> = { active: '有效', deprecated: '已废止', processing: '处理中', failed: '失败' }

function kbDocCount(kbId: string) {
  return docs.value.filter((d) => d.kb_id === kbId).length
}

async function load() {
  loading.value = true
  try {
    const [d, k, g] = await Promise.all([
      api<DocItem[]>('/api/v1/kb/documents'),
      api<KnowledgeBase[]>('/api/v1/kb/knowledge-bases'),
      api<any[]>('/api/v1/kb/gaps'),
    ])
    docs.value = d
    kbs.value = k
    gaps.value = g
    if (!uploadForm.value.kb_id && k.length) uploadForm.value.kb_id = k[0].id
  } catch (e: any) {
    ElMessage.error(e.message || '加载失败')
  } finally {
    loading.value = false
  }
}

onMounted(load)

function openPreview(doc: DocItem) {
  previewDocId.value = doc.id
  previewOpen.value = true
}

async function toggleStatus(doc: DocItem) {
  const next = doc.status === 'deprecated' ? 'active' : 'deprecated'
  try {
    await ElMessageBox.confirm(
      next === 'deprecated' ? `确认将《${doc.title}》标记为已废止？废止后不再参与有效检索。` : `确认恢复《${doc.title}》为有效版本？`,
      '版本状态变更',
      { type: 'warning' },
    )
    await api(`/api/v1/kb/documents/${doc.id}/status`, { method: 'PATCH', body: JSON.stringify({ status: next }) })
    ElMessage.success('状态已更新')
    load()
  } catch (e: any) {
    if (e !== 'cancel') ElMessage.error(e.message || '操作失败')
  }
}

function pickFile(e: Event) {
  const input = e.target as HTMLInputElement
  uploadFile.value = input.files?.[0] || null
  if (uploadFile.value && !uploadForm.value.title) {
    uploadForm.value.title = uploadFile.value.name.replace(/\.[^.]+$/, '')
  }
}

async function submitUpload() {
  if (!uploadForm.value.kb_id || !uploadForm.value.title || !uploadFile.value) {
    ElMessage.warning('请选择知识库、填写标题并选择文件')
    return
  }
  uploading.value = true
  try {
    const form = new FormData()
    form.append('file', uploadFile.value)
    form.append('kb_id', uploadForm.value.kb_id)
    form.append('title', uploadForm.value.title)
    form.append('classification', uploadForm.value.classification)
    form.append('folder_path', uploadForm.value.folder_path)
    form.append('is_drawing', String(uploadForm.value.is_drawing))
    form.append('drawing_metadata', uploadForm.value.drawing_metadata || '{}')
    const res = await api<any>('/api/v1/kb/documents', { method: 'POST', body: form })
    ElMessage.success(`已入库，切分 ${res.chunks} 个切片并完成向量索引`)
    uploadOpen.value = false
    uploadFile.value = null
    uploadForm.value.title = ''
    load()
  } catch (e: any) {
    ElMessage.error(e.message || '上传失败')
  } finally {
    uploading.value = false
  }
}

async function createKb() {
  if (!kbForm.value.name) return
  try {
    await api('/api/v1/kb/knowledge-bases', { method: 'POST', body: JSON.stringify(kbForm.value) })
    ElMessage.success('知识库已创建')
    kbOpen.value = false
    kbForm.value = { name: '', description: '', classification: 'internal' }
    load()
  } catch (e: any) {
    ElMessage.error(e.message || '创建失败')
  }
}

async function resolveGap(gap: any, status: string) {
  try {
    await api(`/api/v1/kb/gaps/${gap.id}`, { method: 'PATCH', body: JSON.stringify({ status }) })
    ElMessage.success('工单已更新')
    load()
  } catch (e: any) {
    ElMessage.error(e.message || '操作失败')
  }
}

const reasonLabel: Record<string, string> = { no_hit: '无命中', deprecated_only: '仅命中废止版本', user_downvote: '用户反馈不准确' }
</script>

<template>
  <div class="page">
    <div class="page-head">
      <div>
        <div class="page-title">知识库与文档</div>
        <div class="page-sub">统一轻量 DMS · 权限前置检索 · 水印预览 · 知识缺口闭环</div>
      </div>
      <div class="flex items-center gap-2">
        <button v-if="canEdit" class="btn" @click="kbOpen = true"><Icon name="folder" :size="15" /> 新建知识库</button>
        <button v-if="canEdit" class="btn btn-primary" @click="uploadOpen = true"><Icon name="upload" :size="15" /> 上传文档</button>
      </div>
    </div>

    <div class="card">
      <div class="flex items-center justify-between px-5 py-3 border-b border-line">
        <div class="flex items-center gap-1">
          <button
            v-for="t in [
              { key: 'docs', label: `文档与图纸 (${docs.length})`, icon: 'file' },
              { key: 'gaps', label: `知识缺口 (${gaps.filter((g) => g.status === 'open').length})`, icon: 'flag' },
              { key: 'kbs', label: `知识库 (${kbs.length})`, icon: 'folder' },
            ]"
            :key="t.key"
            class="px-3 py-2 rounded-lg text-[12.5px] font-medium transition inline-flex items-center gap-1.5"
            :class="tab === t.key ? 'bg-indigo-50 text-primary' : 'text-ink-3 hover:text-ink'"
            @click="tab = t.key as any"
          >
            <Icon :name="t.icon" :size="14" /> {{ t.label }}
          </button>
        </div>
        <div class="relative w-[220px]">
          <span class="absolute left-2.5 top-2.5 text-slate-400"><Icon name="search" :size="15" /></span>
          <input v-model="search" class="input !pl-8" placeholder="搜索文档标题" />
        </div>
      </div>

      <div v-loading="loading">
        <template v-if="tab === 'docs'">
          <div class="grid grid-cols-[2.2fr_1.1fr_0.6fr_0.8fr_0.7fr_1fr] gap-3 px-5 py-2.5 bg-surface-2 text-[11px] font-medium text-ink-3 border-b border-line">
            <span>文档 / 图纸</span><span>所属知识库</span><span>版本</span><span>密级</span><span>状态</span><span class="text-right">操作</span>
          </div>
          <div v-for="d in filteredDocs" :key="d.id" class="grid grid-cols-[2.2fr_1.1fr_0.6fr_0.8fr_0.7fr_1fr] gap-3 px-5 py-3 border-b border-line/70 items-center hover:bg-surface-2/60">
            <div class="flex items-center gap-2.5 min-w-0">
              <span class="w-8 h-8 rounded-lg bg-slate-100 text-slate-600 flex items-center justify-center flex-none">
                <Icon :name="d.is_drawing ? 'layers' : 'file'" :size="15" />
              </span>
              <div class="min-w-0">
                <div class="text-[12.5px] font-medium text-ink truncate">{{ d.title }}</div>
                <div class="text-[10px] text-ink-3 truncate">
                  {{ d.file_ext.toUpperCase() }} · {{ d.folder_path }}
                  <span v-if="d.is_drawing" class="ml-1 text-amber-600">图纸</span>
                </div>
              </div>
            </div>
            <span class="text-[11.5px] text-ink-2 truncate">{{ d.kb_name }}</span>
            <span class="text-[11px] mono text-ink-2">{{ d.version }}</span>
            <span><span class="tag" :class="`tag-${d.classification}`">{{ classificationLabel[d.classification] }}</span></span>
            <span><span class="tag" :class="d.status === 'active' ? 'tag-ok' : d.status === 'deprecated' ? 'tag-warn' : 'tag-info'">{{ statusLabel[d.status] }}</span></span>
            <div class="flex justify-end gap-1.5">
              <button class="btn btn-sm btn-ghost" @click="openPreview(d)"><Icon name="eye" :size="13" /> 预览</button>
              <button v-if="canEdit" class="btn btn-sm" @click="toggleStatus(d)">
                {{ d.status === 'deprecated' ? '恢复' : '废止' }}
              </button>
            </div>
          </div>
          <div v-if="!filteredDocs.length" class="empty">暂无可见文档（无权文档不会出现在列表，也不返回 403）</div>
        </template>

        <template v-else-if="tab === 'gaps'">
          <div class="grid grid-cols-[2fr_0.9fr_0.7fr_1fr_1fr] gap-3 px-5 py-2.5 bg-surface-2 text-[11px] font-medium text-ink-3 border-b border-line">
            <span>缺口问题</span><span>原因</span><span>状态</span><span>提出时间</span><span class="text-right">处理</span>
          </div>
          <div v-for="g in gaps" :key="g.id" class="grid grid-cols-[2fr_0.9fr_0.7fr_1fr_1fr] gap-3 px-5 py-3 border-b border-line/70 items-center">
            <span class="text-[12px] text-ink truncate">{{ g.query_text }}</span>
            <span class="tag tag-warn">{{ reasonLabel[g.reason] || g.reason }}</span>
            <span><span class="tag" :class="g.status === 'open' ? 'tag-danger' : 'tag-ok'">{{ g.status }}</span></span>
            <span class="text-[11px] text-ink-3">{{ new Date(g.created_at).toLocaleString('zh-CN') }}</span>
            <div class="flex justify-end gap-1.5">
              <button v-if="canEdit && g.status === 'open'" class="btn btn-sm" @click="resolveGap(g, 'resolved')">闭环</button>
              <button v-if="canEdit && g.status === 'open'" class="btn btn-sm btn-ghost" @click="resolveGap(g, 'ignored')">忽略</button>
              <span v-else class="text-[11px] text-ink-3">已处理</span>
            </div>
          </div>
          <div v-if="!gaps.length" class="empty">暂无知识缺口，严格拒答时会自动生成工单</div>
        </template>

        <template v-else>
          <div class="p-5 grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-3">
            <div v-for="kb in kbs" :key="kb.id" class="rounded-xl border border-line p-4 hover:shadow-card transition">
              <div class="flex items-start justify-between">
                <div class="w-9 h-9 rounded-lg bg-indigo-50 text-primary flex items-center justify-center"><Icon name="folder" :size="17" /></div>
                <span class="tag" :class="`tag-${kb.classification}`">{{ classificationLabel[kb.classification] }}</span>
              </div>
              <div class="text-[13px] font-semibold text-ink mt-3">{{ kb.name }}</div>
              <div class="text-[11px] text-ink-3 mt-1 line-clamp-2 leading-5">{{ kb.description || '暂无描述' }}</div>
              <div class="mt-3 flex items-center gap-3 text-[11px] text-ink-3">
                <span class="inline-flex items-center gap-1"><Icon name="file" :size="12" /> {{ kbDocCount(kb.id) }} 篇文档</span>
                <span class="mono">{{ kb.embedding_model }}</span>
              </div>
            </div>
            <div v-if="!kbs.length" class="empty col-span-full">暂无可见知识库</div>
          </div>
        </template>
      </div>
    </div>

    <DocumentPreviewDialog v-model="previewOpen" :doc-id="previewDocId" />

    <el-dialog v-model="uploadOpen" title="上传文档 / 登记图纸" width="560px">
      <div class="space-y-3">
        <div>
          <label class="field-label">所属知识库</label>
          <select v-model="uploadForm.kb_id" class="input">
            <option v-for="kb in kbs" :key="kb.id" :value="kb.id">{{ kb.name }}</option>
          </select>
        </div>
        <div class="grid grid-cols-2 gap-3">
          <div>
            <label class="field-label">文档标题</label>
            <input v-model="uploadForm.title" class="input" placeholder="如：差旅报销制度" />
          </div>
          <div>
            <label class="field-label">密级</label>
            <select v-model="uploadForm.classification" class="input">
              <option value="public">公开</option>
              <option value="internal">内部</option>
              <option value="confidential">机密</option>
            </select>
          </div>
        </div>
        <div class="grid grid-cols-2 gap-3">
          <div>
            <label class="field-label">目录路径</label>
            <input v-model="uploadForm.folder_path" class="input" placeholder="/" />
          </div>
          <div>
            <label class="field-label">类型</label>
            <label class="flex items-center gap-2 h-9 text-[12px] text-ink-2">
              <input v-model="uploadForm.is_drawing" type="checkbox" /> 工程图纸（元数据 + 工艺文本）
            </label>
          </div>
        </div>
        <div>
          <label class="field-label">图纸元数据（JSON，可选）</label>
          <textarea v-model="uploadForm.drawing_metadata" class="textarea mono !text-[11px]" rows="3"></textarea>
        </div>
        <div>
          <label class="field-label">选择文件（≤200MB）</label>
          <div class="flex items-center gap-2.5">
            <label
              class="w-11 h-11 rounded-xl border border-dashed border-line hover:border-indigo-400 hover:bg-indigo-50/40 text-ink-3 hover:text-primary flex items-center justify-center cursor-pointer transition flex-none"
              title="选择文件"
            >
              <Icon name="plus" :size="18" />
              <input type="file" class="hidden" @change="pickFile" />
            </label>

            <div
              v-if="uploadFile"
              class="min-w-0 flex-1 rounded-lg border border-line bg-surface-2 px-2.5 py-2 flex items-center gap-2"
            >
              <Icon name="file" :size="13" class="text-primary flex-none" />
              <span class="text-[11.5px] text-ink truncate">{{ uploadFile.name }}</span>
              <span class="text-[10px] text-ink-3 flex-none">{{ (uploadFile.size / 1024 / 1024).toFixed(2) }} MB</span>
              <button
                class="ml-auto text-ink-3 hover:text-danger flex-none"
                title="移除"
                @click="uploadFile = null"
              >
                <Icon name="close" :size="12" />
              </button>
            </div>
            <span v-else class="text-[11px] text-ink-3 leading-5">
              点击左侧「+」上传文件，支持 pdf / docx / xlsx / pptx / md / dwg 等
            </span>
          </div>
        </div>
      </div>
      <template #footer>
        <button class="btn" @click="uploadOpen = false">取消</button>
        <button class="btn btn-primary" :disabled="uploading" @click="submitUpload">
          {{ uploading ? '上传并切分中…' : '上传并索引' }}
        </button>
      </template>
    </el-dialog>

    <el-dialog v-model="kbOpen" title="新建知识库" width="440px">
      <div class="space-y-3">
        <div>
          <label class="field-label">名称</label>
          <input v-model="kbForm.name" class="input" placeholder="如：集团质量制度库" />
        </div>
        <div>
          <label class="field-label">描述</label>
          <textarea v-model="kbForm.description" class="textarea" rows="3"></textarea>
        </div>
        <div>
          <label class="field-label">密级</label>
          <select v-model="kbForm.classification" class="input">
            <option value="public">公开</option>
            <option value="internal">内部</option>
            <option value="confidential">机密</option>
          </select>
        </div>
      </div>
      <template #footer>
        <button class="btn" @click="kbOpen = false">取消</button>
        <button class="btn btn-primary" @click="createKb">创建</button>
      </template>
    </el-dialog>
  </div>
</template>
