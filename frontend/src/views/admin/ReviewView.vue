<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { api } from '@/api/http'
import type { MarketItem } from '@/api/types'
import { useInboxStore } from '@/stores/inbox'
import Icon from '@/components/Icon.vue'

const inbox = useInboxStore()

const items = ref<MarketItem[]>([])
const loading = ref(false)
const tab = ref<'pending_review' | 'all'>('pending_review')
const decisionOpen = ref(false)
const current = ref<MarketItem | null>(null)
const decision = ref<'approved' | 'rejected'>('approved')
const comment = ref('')
const busy = ref(false)

const shown = computed(() =>
  items.value.filter((i) => (tab.value === 'all' ? true : i.status === 'pending_review')),
)
const pendingCount = computed(() => items.value.filter((i) => i.status === 'pending_review').length)

const reviewLabel: Record<string, string> = { single_dept: '部门直批', three_tier: '三级串行评审' }
const visibilityLabel: Record<string, string> = { dept: '本部门', subsidiary: '本子公司', group: '集团可见' }

async function load() {
  loading.value = true
  try {
    items.value = await api<MarketItem[]>('/api/v1/market/items?status=all')
  } catch (e: any) {
    ElMessage.error(e.message || '加载失败')
  } finally {
    loading.value = false
  }
}

onMounted(load)

function openDecision(item: MarketItem, d: 'approved' | 'rejected') {
  current.value = item
  decision.value = d
  comment.value = ''
  decisionOpen.value = true
}

async function submit() {
  if (!current.value) return
  busy.value = true
  try {
    const res = await api<any>(`/api/v1/market/reviews/${current.value.id}/decision`, {
      method: 'POST',
      body: JSON.stringify({ decision: decision.value, comment: comment.value }),
    })
    ElMessage.success(
      res.status === 'published'
        ? '终审通过，已自动上架'
        : res.status === 'rejected'
          ? '已驳回'
          : `已通过 ${res.stage} 阶段（${res.approved_count}/${res.required_stages}）`,
    )
    decisionOpen.value = false
    load()
    // 审批后即时刷新全局红点（管理员待审数扣减、提交方可轮询获取结果通知）
    void inbox.refresh()
  } catch (e: any) {
    ElMessage.error(e.message || '审批失败')
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <div class="page">
    <div class="page-head">
      <div>
        <div class="page-title">市场上架审批</div>
        <div class="page-sub">自动分级：本部门纯模板单级直批；跨部门 / 带工具 / 含代码 / 涉密走三级串行评审</div>
      </div>
      <div class="flex items-center gap-2">
        <span class="tag tag-warn">{{ pendingCount }} 项待审</span>
        <button class="btn" @click="load"><Icon name="refresh" :size="15" /> 刷新</button>
      </div>
    </div>

    <div class="flex items-center gap-1 mb-4">
      <button class="px-3 py-1.5 rounded-lg text-[12.5px] font-medium" :class="tab === 'pending_review' ? 'bg-white border border-line shadow-sm text-ink' : 'text-ink-3'" @click="tab = 'pending_review'">待审批</button>
      <button class="px-3 py-1.5 rounded-lg text-[12.5px] font-medium" :class="tab === 'all' ? 'bg-white border border-line shadow-sm text-ink' : 'text-ink-3'" @click="tab = 'all'">全部</button>
    </div>

    <div v-loading="loading" class="space-y-3">
      <div v-for="item in shown" :key="item.id" class="card card-pad">
        <div class="flex items-start justify-between gap-4">
          <div class="min-w-0 flex-1">
            <div class="flex items-center gap-2 flex-wrap">
              <span class="text-[14px] font-semibold text-ink">{{ item.title }}</span>
              <span class="tag tag-primary">{{ reviewLabel[item.review_level] }}</span>
              <span class="tag tag-info">{{ visibilityLabel[item.visibility] }}</span>
              <span class="tag" :class="item.status === 'published' ? 'tag-ok' : item.status === 'rejected' ? 'tag-danger' : 'tag-warn'">{{ item.status }}</span>
              <span class="tag" :class="item.sample_test_passed ? 'tag-ok' : 'tag-danger'">{{ item.sample_test_passed ? '试跑通过' : '试跑未通过' }}</span>
            </div>
            <div class="text-[11.5px] text-ink-3 mt-1.5 leading-5">{{ item.summary }}</div>
            <div class="text-[10.5px] text-ink-3 mt-2">
              上架人：{{ item.owner_name || item.owner_id.slice(0, 8) }} · 版本 {{ item.version }} · 提交时间 {{ new Date(item.created_at).toLocaleString('zh-CN') }}
            </div>
          </div>
          <div v-if="item.status === 'pending_review'" class="flex flex-col gap-2 flex-none">
            <button class="btn btn-sm btn-primary" @click="openDecision(item, 'approved')"><Icon name="check" :size="13" /> 通过本阶段</button>
            <button class="btn btn-sm btn-danger" @click="openDecision(item, 'rejected')"><Icon name="close" :size="13" /> 驳回</button>
          </div>
        </div>
      </div>
      <div v-if="!loading && !shown.length" class="card empty">暂无待审批的上架申请</div>
    </div>

    <el-dialog v-model="decisionOpen" :title="decision === 'approved' ? '通过审批' : '驳回申请'" width="460px">
      <div v-if="current" class="space-y-3">
        <div class="rounded-lg bg-surface-2 border border-line p-3">
          <div class="text-[12px] font-semibold text-ink">{{ current.title }}</div>
          <div class="text-[11px] text-ink-3 mt-1">审批级别：{{ reviewLabel[current.review_level] }} · 可见范围：{{ visibilityLabel[current.visibility] }}</div>
        </div>
        <div>
          <label class="field-label">审批意见</label>
          <textarea v-model="comment" class="textarea" rows="4" placeholder="填写审批意见（可选）"></textarea>
        </div>
        <div class="rounded-lg bg-indigo-50 border border-indigo-200 p-2.5 text-[11px] text-indigo-800 leading-5">
          三级评审按 信息化中心 → 安全合规 → 业务归口 串行推进；当前通过后将自动流转至下一阶段，终审通过自动上架。
        </div>
      </div>
      <template #footer>
        <button class="btn" @click="decisionOpen = false">取消</button>
        <button class="btn" :class="decision === 'approved' ? 'btn-primary' : 'btn-danger'" :disabled="busy" @click="submit">
          {{ decision === 'approved' ? '确认通过' : '确认驳回' }}
        </button>
      </template>
    </el-dialog>
  </div>
</template>
