<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { api } from '@/api/http'
import type { ToolItem } from '@/api/types'
import { useAuthStore } from '@/stores/auth'
import Icon from '@/components/Icon.vue'

const auth = useAuthStore()
const tools = ref<ToolItem[]>([])
const loading = ref(false)
const selected = ref<ToolItem | null>(null)
const paramsText = ref('{}')
const running = ref(false)
const result = ref<any>(null)
const createOpen = ref(false)
const creating = ref(false)
const form = ref({
  name: '',
  domain: 'general',
  protocol: 'python_func',
  data_scope_desc: '按请求人实时权限过滤',
  requires_internet: false,
  credentials: '',
  endpoint_url: '',
})

const domains = ['general', 'hr', 'finance', 'erp', 'plm', 'crm']
const domainLabel: Record<string, string> = { general: '通用', hr: '人力', finance: '财务', erp: 'ERP', plm: 'PLM', crm: 'CRM' }

async function load() {
  loading.value = true
  try {
    tools.value = await api<ToolItem[]>('/api/v1/tools')
    if (!selected.value && tools.value.length) select(tools.value[0])
  } catch (e: any) {
    ElMessage.error(e.message || '加载工具失败')
  } finally {
    loading.value = false
  }
}

// —— L-08b 工具健康统计 ——
const health = ref<any[]>([])
const healthOpen = ref(false)

async function openHealth() {
  healthOpen.value = true
  try {
    health.value = await api<any[]>('/api/v1/tools/stats')
  } catch (e: any) {
    ElMessage.error(e.message || '加载健康统计失败')
  }
}

onMounted(load)

function select(t: ToolItem) {
  selected.value = t
  result.value = null
  paramsText.value = t.name.includes('合同') ? '{"contract_no": ""}' : '{}'
}

async function runTest() {
  if (!selected.value) return
  running.value = true
  result.value = null
  try {
    let params = {}
    try {
      params = JSON.parse(paramsText.value || '{}')
    } catch {
      ElMessage.warning('参数不是合法 JSON')
      return
    }
    result.value = await api<any>(`/api/v1/tools/${selected.value.id}/test`, {
      method: 'POST',
      body: JSON.stringify({ params }),
    })
    ElMessage.success('试调用完成（凭据仅服务端解密注入）')
  } catch (e: any) {
    ElMessage.error(e.message || '调用失败')
  } finally {
    running.value = false
  }
}

async function createTool() {
  if (!form.value.name) {
    ElMessage.warning('请输入工具名称')
    return
  }
  creating.value = true
  try {
    await api('/api/v1/tools', { method: 'POST', body: JSON.stringify(form.value) })
    ElMessage.success('工具已注册，凭据已加密托管')
    createOpen.value = false
    form.value = {
      name: '',
      domain: 'general',
      protocol: 'python_func',
      data_scope_desc: '按请求人实时权限过滤',
      requires_internet: false,
      credentials: '',
      endpoint_url: '',
    }
    load()
  } catch (e: any) {
    ElMessage.error(e.message || '注册失败')
  } finally {
    creating.value = false
  }
}
</script>

<template>
  <div class="page">
    <div class="page-head">
      <div>
        <div class="page-title">工具链与测试台</div>
        <div class="page-sub">OpenAPI / 自定义函数 / MCP · 凭据加密托管 · 按请求人权限过滤</div>
      </div>
      <div class="flex items-center gap-2">
        <button class="btn" @click="openHealth"><Icon name="dashboard" :size="15" /> 健康统计</button>
        <button v-if="auth.isDeveloper" class="btn btn-primary" @click="createOpen = true"><Icon name="plus" :size="15" /> 注册工具</button>
      </div>
    </div>

    <div class="grid grid-cols-1 xl:grid-cols-[380px_1fr] gap-4">
      <div class="card">
        <div class="px-4 py-3 border-b border-line text-[12.5px] font-semibold text-ink flex items-center justify-between">
          <span>已注册工具</span><span class="tag tag-info">{{ tools.length }}</span>
        </div>
        <div v-loading="loading" class="p-2 space-y-1.5 max-h-[calc(100vh-230px)] overflow-y-auto">
          <button
            v-for="t in tools"
            :key="t.id"
            class="w-full text-left rounded-xl border p-3 transition"
            :class="selected?.id === t.id ? 'border-indigo-300 bg-indigo-50/50' : 'border-transparent hover:bg-surface-2'"
            @click="select(t)"
          >
            <div class="flex items-center gap-2">
              <span class="w-7 h-7 rounded-lg bg-violet-50 text-violet-600 flex items-center justify-center flex-none"><Icon name="tools" :size="14" /></span>
              <span class="text-[12.5px] font-semibold text-ink flex-1 truncate">{{ t.name }}</span>
              <span class="tag tag-info">{{ domainLabel[t.domain] || t.domain }}</span>
            </div>
            <div class="text-[10.5px] text-ink-3 mt-1.5 truncate">{{ t.data_scope_desc }}</div>
            <div class="flex items-center gap-2 mt-1.5">
              <span class="tag" :class="t.credential_status.includes('未') ? 'tag-warn' : 'tag-ok'">{{ t.credential_status }}</span>
              <span class="tag" :class="t.requires_internet ? 'tag-danger' : 'tag-info'">{{ t.requires_internet ? '需出网' : '不出网' }}</span>
            </div>
          </button>
          <div v-if="!tools.length && !loading" class="empty">暂无工具</div>
        </div>
      </div>

      <div class="card">
        <div class="px-5 py-3 border-b border-line flex items-center justify-between">
          <div>
            <div class="text-[12.5px] font-semibold text-ink">{{ selected?.name || '选择工具进行试调用' }}</div>
            <div class="text-[10.5px] text-ink-3 mt-0.5">按请求人权限过滤：{{ auth.user?.subsidiary_name }} / {{ auth.user?.dept_name }} / {{ auth.user?.clearance_level }}</div>
          </div>
          <span class="tag tag-primary mono">{{ selected?.protocol || '—' }}</span>
        </div>
        <div class="p-5 space-y-4">
          <div>
            <label class="field-label">调用参数（JSON）</label>
            <textarea v-model="paramsText" class="textarea mono !text-[11px]" rows="5"></textarea>
          </div>
          <div class="flex items-center gap-2">
            <button class="btn btn-primary" :disabled="!selected || running" @click="runTest">
              <Icon name="play" :size="14" /> {{ running ? '调用中…' : '试调用' }}
            </button>
            <span class="text-[11px] text-ink-3">凭据仅服务端使用，不在响应中返回</span>
          </div>

          <div v-if="result" class="rounded-xl border border-line overflow-hidden">
            <div class="px-4 py-2.5 bg-surface-2 border-b border-line flex items-center gap-3 flex-wrap">
              <span class="tag tag-ok">{{ result.credential_status }}</span>
              <span class="tag tag-info">{{ result.row_count }} 行</span>
              <span class="tag tag-primary mono">sub: {{ result.injected_user_context?.subsidiary_id?.slice(0, 8) }}</span>
              <span class="tag tag-info mono">clearance: {{ result.injected_user_context?.clearance_level }}</span>
            </div>
            <pre class="p-4 text-[11px] leading-5 text-ink-2 overflow-auto max-h-[320px] mono">{{ JSON.stringify(result.result, null, 2) }}</pre>
          </div>
          <div v-else class="rounded-xl bg-surface-2 border border-line p-4 text-[11.5px] text-ink-3 leading-6">
            调用内部系统时使用平台托管凭据，但数据始终按
            <span class="text-ink font-medium">当前请求人</span> 的权限范围过滤。
          </div>
        </div>
      </div>
    </div>

    <el-dialog v-model="createOpen" title="注册工具" width="520px">
      <div class="space-y-3">
        <div class="grid grid-cols-2 gap-3">
          <div>
            <label class="field-label">工具名称</label>
            <input v-model="form.name" class="input" placeholder="如：PLM 图纸元数据查询" />
          </div>
          <div>
            <label class="field-label">所属域</label>
            <select v-model="form.domain" class="input">
              <option v-for="d in domains" :key="d" :value="d">{{ domainLabel[d] }}</option>
            </select>
          </div>
        </div>
        <div>
          <label class="field-label">数据范围说明</label>
          <input v-model="form.data_scope_desc" class="input" />
        </div>
        <div>
          <label class="field-label">系统凭据（加密存储，不回传）</label>
          <input v-model="form.credentials" class="input" placeholder="API Key / OAuth Secret" />
        </div>
        <div class="grid grid-cols-2 gap-3">
          <div>
            <label class="field-label">模拟端点</label>
            <select v-model="form.endpoint_url" class="input">
              <option value="">自动匹配</option>
              <option value="mock_erp_inventory">mock_erp_inventory</option>
              <option value="mock_crm_contract">mock_crm_contract</option>
              <option value="mock_echo">mock_echo</option>
            </select>
          </div>
          <label class="flex items-center gap-2 text-[12px] text-ink-2 mt-6">
            <input v-model="form.requires_internet" type="checkbox" /> 需要出网（气隙模式禁用）
          </label>
        </div>
      </div>
      <template #footer>
        <button class="btn" @click="createOpen = false">取消</button>
        <button class="btn btn-primary" :disabled="creating" @click="createTool">注册</button>
      </template>
    </el-dialog>

    <el-dialog v-model="healthOpen" title="工具健康统计（近 7 日）" width="680px">
      <div class="space-y-1.5">
        <div
          v-for="h in health"
          :key="h.tool_id"
          class="flex items-center justify-between px-3.5 py-2.5 rounded-lg border border-line"
        >
          <div class="min-w-0">
            <div class="text-[12px] font-semibold text-ink truncate">{{ h.tool_name }}</div>
            <div class="text-[10px] text-ink-3 mt-0.5">
              {{ h.total }} 次调用 · 失败 {{ h.failed }} 次 · 平均耗时 {{ h.avg_latency_ms || 0 }}ms
            </div>
          </div>
          <div class="text-right flex-none">
            <div
              v-if="h.success_rate != null"
              class="text-[13px] font-bold"
              :class="h.success_rate >= 95 ? 'text-emerald-600' : h.success_rate >= 80 ? 'text-amber-500' : 'text-red-500'"
            >{{ h.success_rate }}%</div>
            <div v-else class="text-[11px] text-ink-3">近 7 日无调用</div>
            <div class="text-[9.5px] text-ink-3">成功率</div>
          </div>
        </div>
        <div v-if="!health.length" class="empty">暂无统计数据</div>
      </div>
    </el-dialog>
  </div>
</template>
