<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { api } from '@/api/http'
import type { NotificationItem } from '@/api/types'
import { useAuthStore } from '@/stores/auth'
import { useInboxStore } from '@/stores/inbox'
import Icon from '@/components/Icon.vue'

const auth = useAuthStore()
const inbox = useInboxStore()
const route = useRoute()
const router = useRouter()
const items = ref<NotificationItem[]>([])
const loading = ref(false)
const tab = ref<'unread' | 'approval' | 'result' | 'all'>('unread')
const comment = ref<Record<string, string>>({})
const handling = ref<string | null>(null)

// 审批类高优待办（需管理员/审批人处理）
const APPROVAL_CATEGORIES = ['market_review', 'de_approval', 'download_approval']

const categoryMeta: Record<string, { label: string; icon: string; cls: string }> = {
  de_approval: { label: '数字员工接管', icon: 'bot', cls: 'tag-warn' },
  market_review: { label: '市场上架审批', icon: 'review', cls: 'tag-primary' },
  market_result: { label: '审批结果', icon: 'review', cls: 'tag-info' },
  download_approval: { label: '机密下载审批', icon: 'download', cls: 'tag-danger' },
  gap_assigned: { label: '知识缺口派单', icon: 'flag', cls: 'tag-info' },
  agent_feedback: { label: '智能体反馈', icon: 'review', cls: 'tag-warn' },
  agent_request_assign: { label: '需求派单', icon: 'flag', cls: 'tag-info' },
  agent_request_result: { label: '需求结果通知', icon: 'check', cls: 'tag-ok' },
}

// 结果类通知（只读不算待处理）
const RESULT_CATEGORIES = ['market_result', 'agent_request_result']

// 待处理的审批/派单（不含结果通知）；结果通知只统计未读
const actionablePending = computed(() =>
  items.value.filter((n) => n.status !== 'handled' && !RESULT_CATEGORIES.includes(n.category)),
)
const resultUnread = computed(() =>
  items.value.filter((n) => RESULT_CATEGORIES.includes(n.category) && n.status === 'unread'),
)
const resultItems = computed(() => items.value.filter((n) => RESULT_CATEGORIES.includes(n.category)))
const approvalCount = computed(() => actionablePending.value.filter((n) => APPROVAL_CATEGORIES.includes(n.category)).length)
const shown = computed(() => {
  if (tab.value === 'all') return items.value
  if (tab.value === 'result') return resultItems.value
  if (tab.value === 'approval') return actionablePending.value.filter((n) => APPROVAL_CATEGORIES.includes(n.category))
  return actionablePending.value
})
const unreadCount = computed(() => actionablePending.value.length + resultUnread.value.length)

function iconWrap(n: NotificationItem) {
  if (n.category === 'de_approval') return 'bg-amber-50 text-amber-600'
  if (n.category === 'market_review') return 'bg-indigo-50 text-indigo-600'
  if (n.category === 'market_result') {
    return n.payload?.decision === 'approved' ? 'bg-emerald-50 text-emerald-600' : 'bg-red-50 text-red-600'
  }
  return 'bg-slate-100 text-slate-600'
}

function formatTime(iso?: string) {
  if (!iso) return '—'
  const d = new Date(iso)
  return Number.isNaN(d.getTime()) ? '—' : d.toLocaleString('zh-CN')
}

async function load() {
  loading.value = true
  try {
    items.value = await api<NotificationItem[]>('/api/v1/inbox')
    // 同步全局红点：待处理数量与侧栏角标保持一致
    void inbox.refresh()
  } catch (e: any) {
    ElMessage.error(e.message || '加载待办失败')
  } finally {
    loading.value = false
  }
}

onMounted(() => {
  const q = String(route.query.tab || '')
  if (q === 'approval' || q === 'result' || q === 'all') tab.value = q
  load()
})

async function handle(n: NotificationItem, action: 'approved' | 'rejected') {
  handling.value = n.id
  try {
    const res = await api<any>(`/api/v1/inbox/${n.id}/handle`, {
      method: 'POST',
      body: JSON.stringify({ action, comment: comment.value[n.id] || '' }),
    })
    ElMessage.success(
      res?.task_status ? `已${action === 'approved' ? '批准' : '退回'}，任务状态：${res.task_status}` : '已处理',
    )
    load()
  } catch (e: any) {
    ElMessage.error(e.message || '处理失败')
  } finally {
    handling.value = null
  }
}

function go(n: NotificationItem) {
  if (n.category === 'market_review' && auth.views.includes('admin')) router.push('/admin/review')
  else if (n.category === 'gap_assigned') router.push('/portal/knowledge')
  else if (n.category === 'agent_feedback') router.push('/studio/requests?tab=feedback')
  else if (n.category === 'agent_request_assign') router.push('/studio/requests?tab=mine')
  else if (n.category === 'agent_request_result') router.push('/portal/market')
}

async function markRead(n: NotificationItem, redirect?: string) {
  if (n.status === 'unread') {
    try {
      await api(`/api/v1/inbox/${n.id}/read`, { method: 'POST' })
    } catch {
      /* 静默失败，不阻断跳转 */
    }
  }
  await load()
  if (redirect) router.push(redirect)
}

function openResult(n: NotificationItem) {
  // 通过 → 前往市场查看；驳回 → 开发者去工作室修改重提，其余回市场
  const target =
    n.payload?.decision === 'approved'
      ? '/portal/market'
      : auth.views.includes('studio')
        ? '/studio/agents'
        : '/portal/market'
  markRead(n, target)
}
</script>

<template>
  <div class="page">
    <div class="page-head">
      <div>
        <div class="page-title">站内待办中心</div>
        <div class="page-sub">审批、评审与派单集中处理</div>
      </div>
      <div class="flex items-center gap-2">
        <span class="tag tag-danger">{{ unreadCount }} 条待处理</span>
        <button class="btn" @click="load"><Icon name="refresh" :size="15" /> 刷新</button>
      </div>
    </div>

    <div class="flex items-center gap-1 mb-4">
      <button class="px-3 py-1.5 rounded-lg text-[12.5px] font-medium" :class="tab === 'unread' ? 'bg-white border border-line shadow-sm text-ink' : 'text-ink-3'" @click="tab = 'unread'">
        待处理 <span v-if="unreadCount" class="ml-0.5 text-red-500">{{ unreadCount }}</span>
      </button>
      <button class="px-3 py-1.5 rounded-lg text-[12.5px] font-medium inline-flex items-center gap-1" :class="tab === 'approval' ? 'bg-white border border-line shadow-sm text-ink' : 'text-ink-3'" @click="tab = 'approval'">
        <span class="relative flex items-center">
          审批类
          <span v-if="approvalCount" class="absolute -top-1 -right-2 w-1.5 h-1.5 rounded-full bg-red-500 animate-pulse"></span>
        </span>
        <span v-if="approvalCount" class="tag tag-danger !py-0 !px-1.5 !text-[10px]">{{ approvalCount }}</span>
      </button>
      <button class="px-3 py-1.5 rounded-lg text-[12.5px] font-medium inline-flex items-center gap-1" :class="tab === 'result' ? 'bg-white border border-line shadow-sm text-ink' : 'text-ink-3'" @click="tab = 'result'">
        <span class="relative flex items-center">
          结果通知
          <span v-if="resultUnread.length" class="absolute -top-1 -right-2 w-1.5 h-1.5 rounded-full bg-red-500 animate-pulse"></span>
        </span>
        <span v-if="resultUnread.length" class="tag tag-danger !py-0 !px-1.5 !text-[10px]">{{ resultUnread.length }}</span>
      </button>
      <button class="px-3 py-1.5 rounded-lg text-[12.5px] font-medium" :class="tab === 'all' ? 'bg-white border border-line shadow-sm text-ink' : 'text-ink-3'" @click="tab = 'all'">全部</button>
    </div>

    <div v-loading="loading" class="space-y-3">
      <div v-for="n in shown" :key="n.id" class="card card-pad">
        <div class="flex items-start gap-3">
          <span class="w-10 h-10 rounded-xl flex items-center justify-center flex-none" :class="iconWrap(n)">
            <Icon :name="categoryMeta[n.category]?.icon || 'inbox'" :size="18" />
          </span>
          <div class="flex-1 min-w-0">
            <div class="flex items-center gap-2 flex-wrap">
              <span class="text-[13.5px] font-semibold text-ink">{{ n.title }}</span>
              <span class="tag" :class="categoryMeta[n.category]?.cls || 'tag-info'">{{ categoryMeta[n.category]?.label || n.category }}</span>
              <span class="tag" :class="n.status === 'handled' ? 'tag-ok' : 'tag-warn'">{{ n.status === 'handled' ? '已处理' : n.status === 'read' ? '已读' : '未读' }}</span>
            </div>
            <div class="text-[11px] text-ink-3 mt-1">{{ new Date(n.created_at).toLocaleString('zh-CN') }} · 编号 {{ n.ref_id.slice(0, 8) }}</div>

            <div v-if="n.payload?.risk_points?.length" class="mt-2 rounded-lg bg-amber-50 border border-amber-200 p-2.5">
              <div class="text-[11px] font-medium text-amber-800 mb-1">风险点清单</div>
              <ul class="text-[11px] text-amber-700 space-y-0.5">
                <li v-for="(r, i) in n.payload.risk_points" :key="i">· {{ r }}</li>
              </ul>
            </div>
            <div v-if="n.payload?.review_level" class="mt-2 text-[11px] text-ink-2">
              审批级别：<span class="tag tag-primary">{{ n.payload.review_level }}</span>
            </div>
            <div v-if="n.payload?.contract_no" class="mt-1 text-[11px] text-ink-3 mono">合同编号：{{ n.payload.contract_no }}</div>

            <div
              v-if="n.category === 'market_result'"
              class="mt-3 rounded-lg border p-3"
              :class="n.payload?.decision === 'approved' ? 'bg-emerald-50 border-emerald-200' : 'bg-red-50 border-red-200'"
            >
              <div class="text-[11.5px] font-semibold" :class="n.payload?.decision === 'approved' ? 'text-emerald-700' : 'text-red-700'">
                {{ n.payload?.decision === 'approved' ? '审批已通过，能力已成功上架' : '审批被驳回，请根据意见修改后重新提交' }}
              </div>
              <div class="text-[11px] text-ink-2 mt-1">
                审批人：{{ n.payload?.reviewer_name || '—' }} · {{ formatTime(n.payload?.reviewed_at) }}
              </div>
              <div
                v-if="n.payload?.decision === 'rejected'"
                class="mt-2 rounded-md bg-white/70 border border-red-200 p-2 text-[11px] text-red-700 leading-5"
              >
                <span class="font-medium">驳回意见：</span>{{ n.payload?.comment || '（审批人未填写意见）' }}
              </div>
              <div class="mt-2 flex items-center gap-2">
                <button class="btn btn-sm" :class="n.payload?.decision === 'approved' ? 'btn-primary' : 'btn-danger'" @click="openResult(n)">
                  {{ n.payload?.decision === 'approved' ? '前往市场查看' : '前往修改并重新提交' }}
                  <Icon name="arrow" :size="13" />
                </button>
                <button v-if="n.status === 'unread'" class="btn btn-sm btn-ghost" @click="markRead(n)">
                  标记已读
                </button>
              </div>
            </div>

            <div v-else-if="n.category === 'agent_request_result'" class="mt-3 rounded-lg border p-3 bg-emerald-50 border-emerald-200">
              <div class="text-[11.5px] text-emerald-800 leading-5">
                {{ n.payload?.reply_note || '你的需求已处理完成' }}
              </div>
              <div class="mt-2">
                <button class="btn btn-sm btn-primary" @click="markRead(n, '/portal/market')">
                  前往心愿单查看 <Icon name="arrow" :size="13" />
                </button>
              </div>
            </div>

            <div v-else-if="n.category === 'de_approval' && n.status !== 'handled'" class="mt-3 flex items-center gap-2">
              <input v-model="comment[n.id]" class="input !h-8 max-w-[320px]" placeholder="审批意见（可选）" />
              <button class="btn btn-sm btn-primary" :disabled="handling === n.id" @click="handle(n, 'approved')">
                <Icon name="check" :size="13" /> 批准放行
              </button>
              <button class="btn btn-sm btn-danger" :disabled="handling === n.id" @click="handle(n, 'rejected')">
                <Icon name="close" :size="13" /> 退回
              </button>
            </div>

            <div v-else-if="n.status !== 'handled'" class="mt-3">
              <button class="btn btn-sm" @click="go(n)">前往处理 <Icon name="arrow" :size="13" /></button>
            </div>
          </div>
        </div>
      </div>
      <div v-if="!shown.length && !loading" class="card empty">暂无待办</div>
    </div>
  </div>
</template>
