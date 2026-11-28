<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { api } from '@/api/http'
import Icon from '@/components/Icon.vue'

const stats = ref<any>(null)
const gateway = ref<any>(null)
const auditStats = ref<any>(null)
const loading = ref(false)

async function load() {
  loading.value = true
  try {
    const [s, g, a] = await Promise.all([
      api<any>('/api/v1/admin/overview'),
      api<any>('/api/v1/admin/gateway'),
      api<any>('/api/v1/audit/stats'),
    ])
    stats.value = s
    gateway.value = g
    auditStats.value = a
  } catch (e: any) {
    ElMessage.error(e.message || '加载失败')
  } finally {
    loading.value = false
  }
}

onMounted(load)

function routeWidth(count: number) {
  const total = (stats.value?.route_stats || []).reduce((s: number, r: any) => s + r.count, 0) || 1
  return `${Math.max(4, Math.round((count / total) * 100))}%`
}
</script>

<template>
  <div v-loading="loading" class="page">
    <div class="page-head">
      <div>
        <div class="page-title">运营总览</div>
        <div class="page-sub">组织规模 · 知识资产 · 模型路由 · 知识缺口 · 市场复用</div>
      </div>
      <button class="btn" @click="load"><Icon name="refresh" :size="15" /> 刷新</button>
    </div>

    <div class="grid grid-cols-2 md:grid-cols-4 gap-4">
      <div v-for="c in [
        { label: '平台用户', value: stats?.users, icon: 'users', color: '#4f46e5' },
        { label: '文档与图纸', value: stats?.documents, icon: 'file', color: '#2563eb' },
        { label: '知识切片', value: stats?.chunks, icon: 'layers', color: '#0d9488' },
        { label: '智能体', value: stats?.agents, icon: 'flow', color: '#7c3aed' },
      ]" :key="c.label" class="card card-pad">
        <div class="flex items-center justify-between">
          <div class="w-9 h-9 rounded-xl flex items-center justify-center text-white" :style="{ background: c.color }">
            <Icon :name="c.icon" :size="17" />
          </div>
          <span class="text-[10px] text-ink-3">实时</span>
        </div>
        <div class="stat-value mt-3">{{ c.value ?? '—' }}</div>
        <div class="stat-label">{{ c.label }}</div>
      </div>
    </div>

    <div class="grid grid-cols-1 md:grid-cols-3 gap-4 mt-4">
      <div class="card card-pad">
        <div class="text-[12px] font-semibold text-ink-2">知识缺口（待补充）</div>
        <div class="stat-value mt-2 text-amber-600">{{ stats?.open_gaps ?? 0 }}</div>
        <div class="stat-label">严格拒答自动生成，指派归口人闭环</div>
      </div>
      <div class="card card-pad">
        <div class="text-[12px] font-semibold text-ink-2">市场上架待审</div>
        <div class="stat-value mt-2 text-indigo-600">{{ stats?.pending_market ?? 0 }}</div>
        <div class="stat-label">按 single_dept / three_tier 分级路由</div>
      </div>
      <div class="card card-pad">
        <div class="text-[12px] font-semibold text-ink-2">审计日志总量</div>
        <div class="stat-value mt-2">{{ stats?.audit_logs ?? 0 }}</div>
        <div class="stat-label">入出参自动 PII 脱敏，留存 ≥12 个月</div>
      </div>
    </div>

    <div class="grid grid-cols-1 xl:grid-cols-2 gap-4 mt-4">
      <div class="card">
        <div class="px-5 py-3 border-b border-line flex items-center justify-between">
          <div class="text-[12.5px] font-semibold text-ink">模型路由分布</div>
          <span class="tag" :class="gateway?.airgap_mode ? 'tag-danger' : 'tag-ok'">
            气隙模式：{{ gateway?.airgap_mode ? '开启' : '关闭' }}
          </span>
        </div>
        <div class="p-5 space-y-4">
          <div v-for="r in stats?.route_stats || []" :key="r.route_target">
            <div class="flex items-center justify-between text-[11.5px]">
              <span class="text-ink-2 mono">{{ r.route_target }}</span>
              <span class="text-ink font-medium">{{ r.count }}</span>
            </div>
            <div class="h-2 rounded-full bg-surface-3 mt-1.5 overflow-hidden">
              <div class="h-full rounded-full" :class="r.route_target === 'local_vllm' ? 'bg-amber-500' : r.route_target === 'cloud_api' ? 'bg-indigo-500' : 'bg-red-500'" :style="{ width: routeWidth(r.count) }"></div>
            </div>
          </div>
          <div v-if="!(stats?.route_stats || []).length" class="empty !py-8">暂无模型调用记录</div>
          <div class="grid grid-cols-2 gap-3">
            <div class="rounded-lg bg-surface-2 p-3">
              <div class="text-[16px] font-bold text-ink">{{ auditStats?.prompt_tokens ?? 0 }}</div>
              <div class="text-[10px] text-ink-3">Prompt Tokens</div>
            </div>
            <div class="rounded-lg bg-surface-2 p-3">
              <div class="text-[16px] font-bold text-ink">{{ auditStats?.completion_tokens ?? 0 }}</div>
              <div class="text-[10px] text-ink-3">Completion Tokens</div>
            </div>
          </div>
        </div>
      </div>

      <div class="card">
        <div class="px-5 py-3 border-b border-line text-[12.5px] font-semibold text-ink">AI 网关安全规则（Fail-Closed）</div>
        <div class="p-5">
          <div class="grid grid-cols-2 gap-3 mb-4">
            <div class="rounded-lg border border-line p-3">
              <div class="text-[10px] text-ink-3">本地模型</div>
              <div class="text-[12px] font-medium text-ink mt-1">{{ gateway?.local_model }}</div>
              <div class="text-[10px] text-ink-3 mt-1 truncate">{{ gateway?.local_base_url }}</div>
            </div>
            <div class="rounded-lg border border-line p-3">
              <div class="text-[10px] text-ink-3">云端模型</div>
              <div class="text-[12px] font-medium text-ink mt-1">{{ gateway?.cloud_model }}</div>
              <div class="text-[10px] text-ink-3 mt-1 truncate">{{ gateway?.cloud_base_url }}</div>
            </div>
          </div>
          <ul class="space-y-2">
            <li v-for="(r, i) in gateway?.rules || []" :key="i" class="flex items-start gap-2 text-[11.5px] text-ink-2 leading-5">
              <span class="mt-1.5 w-1.5 h-1.5 rounded-full bg-indigo-500 flex-none"></span>{{ r }}
            </li>
          </ul>
          <div class="mt-4 rounded-lg bg-slate-900 p-3 text-[10.5px] text-slate-400 leading-5">
            本地 GPU 宕机模拟开关：<span class="mono text-slate-200">MOCK_LOCAL_GPU_DOWN={{ gateway?.mock_local_gpu_down }}</span><br />
            出云脱敏字段：{{ (gateway?.pii_fields || []).join(' / ') }}
          </div>
        </div>
      </div>
    </div>
  </div>
</template>
