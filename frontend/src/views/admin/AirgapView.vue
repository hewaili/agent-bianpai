<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { api, getToken } from '@/api/http'
import type { KnowledgeBase } from '@/api/types'
import Icon from '@/components/Icon.vue'

const kbs = ref<KnowledgeBase[]>([])
const packages = ref<any[]>([])
const loading = ref(false)
const kbId = ref('')
const exporting = ref(false)
const exportResult = ref<any>(null)
const importFile = ref<File | null>(null)
const importSha = ref('')
const importing = ref(false)
const importResult = ref<any>(null)

const exportPackages = computed(() => packages.value.filter((p) => p.direction === 'export'))

async function load() {
  loading.value = true
  try {
    const [k, p] = await Promise.all([
      api<KnowledgeBase[]>('/api/v1/kb/knowledge-bases'),
      api<any[]>('/api/v1/airgap/packages'),
    ])
    kbs.value = k
    packages.value = p
    if (!kbId.value && k.length) kbId.value = k[0].id
  } catch (e: any) {
    ElMessage.error(e.message || '加载失败')
  } finally {
    loading.value = false
  }
}

onMounted(load)

async function exportPackage() {
  if (!kbId.value) {
    ElMessage.warning('请选择知识库')
    return
  }
  exporting.value = true
  exportResult.value = null
  try {
    const res = await api<any>('/api/v1/airgap/export', {
      method: 'POST',
      body: JSON.stringify({ kb_id: kbId.value }),
    })
    exportResult.value = res
    ElMessage.success('已生成 AES-256 加密 .zls 摆渡包')
    load()
  } catch (e: any) {
    ElMessage.error(e.message || '导出失败')
  } finally {
    exporting.value = false
  }
}

async function downloadPackage(p: any) {
  try {
    const res = await fetch(`/api/v1/airgap/packages/${p.id}/download`, {
      headers: { Authorization: `Bearer ${getToken()}` },
    })
    if (!res.ok) throw new Error('下载失败')
    const blob = await res.blob()
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = p.package_name
    a.click()
    URL.revokeObjectURL(url)
  } catch (e: any) {
    ElMessage.error(e.message || '下载失败')
  }
}

function pickFile(e: Event) {
  const input = e.target as HTMLInputElement
  importFile.value = input.files?.[0] || null
}

async function importPackage() {
  if (!importFile.value || !importSha.value.trim()) {
    ElMessage.warning('请选择 .zls 文件并填写 SHA-256 校验值')
    return
  }
  importing.value = true
  importResult.value = null
  try {
    const form = new FormData()
    form.append('file', importFile.value)
    form.append('expected_sha256', importSha.value.trim())
    const res = await api<any>('/api/v1/airgap/import', { method: 'POST', body: form })
    importResult.value = res
    ElMessage.success('验签通过，已解密导入并重建本地索引')
    load()
  } catch (e: any) {
    ElMessage.error(e.message || '导入失败（验签不通过会拒绝）')
  } finally {
    importing.value = false
  }
}

function copySha(v: string) {
  navigator.clipboard?.writeText(v)
  ElMessage.success('已复制 SHA-256')
}
</script>

<template>
  <div class="page">
    <div class="page-head">
      <div>
        <div class="page-title">涉密离线摆渡</div>
        <div class="page-sub">AES-256 加密 .zls 包 · SHA-256 验签 · 篡改直接拒绝导入 · 全程审计留痕</div>
      </div>
      <span class="tag" :class="kbs.length ? 'tag-primary' : 'tag-info'">AIRGAP_MODE 配置项已就绪</span>
    </div>

    <div class="grid grid-cols-1 xl:grid-cols-2 gap-4">
      <div class="card">
        <div class="px-5 py-3 border-b border-line flex items-center gap-2">
          <Icon name="upload" :size="15" class="text-indigo-500" />
          <span class="text-[12.5px] font-semibold text-ink">导出加密摆渡包</span>
        </div>
        <div class="p-5 space-y-3">
          <div>
            <label class="field-label">选择知识库</label>
            <select v-model="kbId" class="input">
              <option v-for="kb in kbs" :key="kb.id" :value="kb.id">{{ kb.name }}（{{ kb.classification }}）</option>
            </select>
          </div>
          <button class="btn btn-primary" :disabled="exporting" @click="exportPackage">
            <Icon name="package" :size="14" /> {{ exporting ? '打包加密中…' : '导出 .zls 摆渡包' }}
          </button>

          <div v-if="exportResult" class="rounded-xl border border-emerald-200 bg-emerald-50 p-3">
            <div class="text-[12px] font-semibold text-emerald-800">{{ exportResult.package_name }}</div>
            <div class="text-[10.5px] text-emerald-700 mt-1">包含 {{ exportResult.documents }} 篇文档 · AES-256-GCM 加密</div>
            <div class="mt-2 flex items-center gap-2">
              <code class="text-[10px] mono text-emerald-800 bg-white/70 rounded px-2 py-1 truncate max-w-[280px]">{{ exportResult.sha256_checksum }}</code>
              <button class="btn btn-sm" @click="copySha(exportResult.sha256_checksum)"><Icon name="copy" :size="12" /> 复制</button>
            </div>
            <div class="text-[10px] text-emerald-700 mt-1">将 .zls 文件与 SHA-256 一起通过摆渡介质带到涉密区导入。</div>
          </div>
        </div>
      </div>

      <div class="card">
        <div class="px-5 py-3 border-b border-line flex items-center gap-2">
          <Icon name="download" :size="15" class="text-violet-500" />
          <span class="text-[12.5px] font-semibold text-ink">导入涉密摆渡包</span>
        </div>
        <div class="p-5 space-y-3">
          <div>
            <label class="field-label">选择 .zls 文件</label>
            <input type="file" class="block w-full text-[12px] text-ink-2 file:mr-3 file:py-2 file:px-3 file:rounded-lg file:border-0 file:bg-violet-50 file:text-violet-700" @change="pickFile" />
          </div>
          <div>
            <label class="field-label">期望 SHA-256 校验值</label>
            <input v-model="importSha" class="input mono !text-[11px]" placeholder="粘贴摆渡包 SHA-256" />
          </div>
          <button class="btn btn-primary" :disabled="importing" @click="importPackage">
            <Icon name="shield" :size="14" /> {{ importing ? '验签导入中…' : '验签并导入' }}
          </button>
          <div v-if="importResult" class="rounded-xl border border-emerald-200 bg-emerald-50 p-3 text-[11px] text-emerald-800">
            导入成功：{{ importResult.documents }} 篇文档已重建本地向量索引。
          </div>
          <div class="rounded-lg bg-amber-50 border border-amber-200 p-2.5 text-[10.5px] text-amber-800 leading-5">
            任何字节篡改都会导致 SHA-256 不一致，系统直接拒绝导入并写入审计日志。
          </div>
        </div>
      </div>
    </div>

    <div class="card mt-4">
      <div class="px-5 py-3 border-b border-line text-[12.5px] font-semibold text-ink">摆渡记录</div>
      <div v-loading="loading">
        <div class="grid grid-cols-[0.6fr_1.4fr_1.8fr_0.8fr_0.9fr] gap-3 px-5 py-2.5 bg-surface-2 text-[11px] font-medium text-ink-3 border-b border-line">
          <span>方向</span><span>包名</span><span>SHA-256</span><span>状态</span><span class="text-right">操作</span>
        </div>
        <div v-for="p in packages" :key="p.id" class="grid grid-cols-[0.6fr_1.4fr_1.8fr_0.8fr_0.9fr] gap-3 px-5 py-3 border-b border-line/70 items-center">
          <span class="tag" :class="p.direction === 'export' ? 'tag-primary' : 'tag-info'">{{ p.direction }}</span>
          <span class="text-[11.5px] text-ink truncate">{{ p.package_name }}</span>
          <span class="text-[10px] mono text-ink-3 truncate">{{ p.sha256_checksum }}</span>
          <span class="tag tag-ok">{{ p.status }}</span>
          <div class="text-right">
            <button v-if="p.direction === 'export'" class="btn btn-sm" @click="downloadPackage(p)"><Icon name="download" :size="12" /> 下载</button>
            <span v-else class="text-[10px] text-ink-3">已导入</span>
          </div>
        </div>
        <div v-if="!packages.length" class="empty">暂无摆渡记录</div>
      </div>
    </div>
  </div>
</template>
