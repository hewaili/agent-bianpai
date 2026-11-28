<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { api } from '@/api/http'
import type { AuditItem } from '@/api/types'
import { useAuthStore } from '@/stores/auth'
import Icon from '@/components/Icon.vue'

const auth = useAuthStore()
const logs = ref<AuditItem[]>([])
const total = ref(0)
const stats = ref<any>(null)
const loading = ref(false)
const actionType = ref('')
const routeTarget = ref('')
const expanded = ref<Record<number, boolean>>({})

const readonly = computed(() => auth.user?.role === 'auditor')

const actionLabel: Record<string, string> = {
  llm_call: '模型调用',
  kb_query: '知识检索',
  kb_upload: '文档上传',
  kb_status_change: '版本变更',
  doc_preview: '原文预览',
  doc_download: '文档下载',
  doc_download_request: '下载申请',
  tool_call: '工具调用',
  de_task_dispatch: '数字员工派发',
  de_task_resume: '断点续跑',
  airgap_export: '摆渡导出',
  airgap_import: '摆渡导入',
  market_review: '市场审批',
}

const routeMeta: Record<string, { label: string; cls: string }> = {
  local_vllm: { label: '本地推理', cls: 'tag-warn' },
  cloud_api: { label: '云端 API', cls: 'tag-info' },
  blocked_fail_closed: { label: 'Fail-Closed 阻断', cls: 'tag-danger' },
  blocked_sandbox: { label: '沙箱拦截', cls: 'tag-danger' },
}

async function load() {
  loading.value = true
  try {
    const params = new URLSearchParams({ limit: '100' })
    if (actionType.value) params.set('action_type', actionType.value)
    if (routeTarget.value) params.set('route_target', routeTarget.value)
    const [res, s] = await Promise.all([
      api<{ total: number; items: AuditItem[] }>(`/api/v1/audit/logs?${params}`),
      api<any>('/api/v1/audit/stats'),
    ])
    logs.value = res.items
    total.value = res.total
    stats.value = s
  } catch (e: any) {
    ElMessage.error(e.message || '加载审计日志失败')
  } finally {
    loading.value = false
  }
}

onMounted(load)

function toggle(id: number) {
  expanded.value[id] = !expanded.value[id]
}
</script>

<template>
  <div class="page">
    <div class="page-head">
      <div>
        <div class="page-title">全链路脱敏审计</div>
        <div class="page-sub">登录 / 文档查阅 / 模型路由 / 工具调用 / 审批 / 摆渡全留痕，入出参自动 PII 脱敏</div>
      </div>
      <div class="flex items-center gap-2">
        <span v-if="readonly" class="tag tag-warn"><Icon name="shield" :size="12" /> 只读视角</span>
        <span class="tag tag-info">累计 {{ total }} 条</span>
        <button class="btn" @click="load"><Icon name="refresh" :size="15" /> 刷新</button>
      </div>
    </div>

    <div class="grid grid-cols-2 md:grid-cols-4 gap-3 mb-4">
      <div v-for="c in [
        { label: 'Prompt Tokens', value: stats?.prompt_tokens ?? 0 },
        { label: 'Completion Tokens', value: stats?.completion_tokens ?? 0 },
        { label: '动作类型', value: (stats?.actions || []).length },
        { label: '路由类型', value: (stats?.routes || []).length },
      ]" :key="c.label" class="card card-pad !p-4">
        <div class="stat-value !text-[20px]">{{ c.value }}</div>
        <div class="stat-label">{{ c.label }}</div>
      </div>
    </div>

    <div class="card">
      <div class="px-5 py-3 border-b border-line flex items-center gap-2 flex-wrap">
        <select v-model="actionType" class="input !w-[160px] !h-8" @change="load">
          <option value="">全部动作</option>
          <option v-for="(label, key) in actionLabel" :key="key" :value="key">{{ label }}</option>
        </select>
        <select v-model="routeTarget" class="input !w-[170px] !h-8" @change="load">
          <option value="">全部路由</option>
          <option value="local_vllm">local_vllm</option>
          <option value="cloud_api">cloud_api</option>
          <option value="blocked_fail_closed">blocked_fail_closed</option>
        </select>
        <span class="text-[10.5px] text-ink-3 ml-auto">敏感字段已掩码：手机号 / 身份证 / 邮箱 / 客户编号 / 银行卡</span>
      </div>

      <div v-loading="loading">
        <div class="grid grid-cols-[1.4fr_1fr_0.9fr_0.8fr_0.9fr] gap-3 px-5 py-2.5 bg-surface-2 text-[11px] font-medium text-ink-3 border-b border-line">
          <span>时间 / Trace</span><span>动作</span><span>路由</span><span>Token / 耗时</span><span class="text-right">状态</span>
        </div>
        <div v-for="log in logs" :key="log.id" class="border-b border-line/70">
          <div class="grid grid-cols-[1.4fr_1fr_0.9fr_0.8fr_0.9fr] gap-3 px-5 py-3 items-center hover:bg-surface-2/60 cursor-pointer" @click="toggle(log.id)">
            <div class="min-w-0">
              <div class="text-[11.5px] text-ink">{{ new Date(log.created_at).toLocaleString('zh-CN') }}</div>
              <div class="text-[10px] text-ink-3 mono truncate">{{ log.trace_id }}</div>
            </div>
            <span class="tag tag-primary">{{ actionLabel[log.action_type] || log.action_type }}</span>
            <span>
              <span v-if="log.route_target" class="tag" :class="routeMeta[log.route_target]?.cls || 'tag-info'">
                {{ routeMeta[log.route_target]?.label || log.route_target }}
              </span>
              <span v-else class="text-[10.5px] text-ink-3">—</span>
            </span>
            <span class="text-[10.5px] text-ink-2 mono">{{ log.prompt_tokens }}/{{ log.completion_tokens }} · {{ log.latency_ms }}ms</span>
            <div class="text-right flex items-center justify-end gap-2">
              <span class="tag" :class="log.status === 'ok' ? 'tag-ok' : 'tag-danger'">{{ log.status }}</span>
              <Icon :name="expanded[log.id] ? 'arrow' : 'eye'" :size="12" class="text-slate-400" />
            </div>
          </div>
          <div v-if="expanded[log.id]" class="px-5 pb-3">
            <div class="grid grid-cols-1 md:grid-cols-2 gap-2">
              <div class="rounded-lg bg-surface-2 border border-line p-2.5">
                <div class="text-[10px] font-medium text-ink-3 mb-1">masked_request</div>
                <pre class="text-[10px] leading-4 text-ink-2 whitespace-pre-wrap break-all max-h-[180px] overflow-auto mono">{{ JSON.stringify(log.masked_request, null, 2) }}</pre>
              </div>
              <div class="rounded-lg bg-surface-2 border border-line p-2.5">
                <div class="text-[10px] font-medium text-ink-3 mb-1">masked_response</div>
                <pre class="text-[10px] leading-4 text-ink-2 whitespace-pre-wrap break-all max-h-[180px] overflow-auto mono">{{ JSON.stringify(log.masked_response, null, 2) }}</pre>
              </div>
            </div>
          </div>
        </div>
        <div v-if="!logs.length && !loading" class="empty">暂无审计日志</div>
      </div>
    </div>
  </div>
</template>
