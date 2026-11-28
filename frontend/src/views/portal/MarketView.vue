<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { api } from '@/api/http'
import type { MarketItem } from '@/api/types'
import Icon from '@/components/Icon.vue'

const items = ref<MarketItem[]>([])
const subs = ref<any[]>([])
const loading = ref(false)
const filter = ref<'all' | 'app' | 'tool' | 'kb_pack' | 'template'>('all')
const detail = ref<MarketItem | null>(null)
const detailOpen = ref(false)

const filtered = computed(() =>
  items.value.filter((i) => filter.value === 'all' || i.item_type === filter.value),
)
const subscribedIds = computed(() => new Set(subs.value.map((s) => s.item_id)))

const typeMeta: Record<string, { label: string; icon: string }> = {
  app: { label: '应用', icon: 'flow' },
  tool: { label: '工具', icon: 'tools' },
  kb_pack: { label: '知识包', icon: 'book' },
  template: { label: '模板', icon: 'copy' },
}
const visibilityLabel: Record<string, string> = { dept: '本部门', subsidiary: '本子公司', group: '集团可见' }
const reviewLabel: Record<string, string> = { single_dept: '部门直批', three_tier: '三级评审' }

async function load() {
  loading.value = true
  try {
    const [its, mysubs] = await Promise.all([
      api<MarketItem[]>('/api/v1/market/items'),
      api<any[]>('/api/v1/market/subscriptions'),
    ])
    items.value = its
    subs.value = mysubs
  } catch (e: any) {
    ElMessage.error(e.message || '加载市场失败')
  } finally {
    loading.value = false
  }
}

onMounted(load)

async function subscribe(item: MarketItem) {
  try {
    await api(`/api/v1/market/items/${item.id}/subscribe`, { method: 'POST' })
    ElMessage.success('订阅成功，可在订阅列表中一键使用')
    load()
  } catch (e: any) {
    ElMessage.error(e.message || '订阅失败')
  }
}

function openDetail(item: MarketItem) {
  detail.value = item
  detailOpen.value = true
}
</script>

<template>
  <div class="page">
    <div class="page-head">
      <div>
        <div class="page-title">内部能力市场</div>
        <div class="page-sub">应用 / 工具 / 知识包 / 模板 · 自动校验 · 分级审批 · 一键订阅</div>
      </div>
      <div class="flex items-center gap-2 text-[12px] text-ink-3">
        <Icon name="layers" :size="14" /> 已订阅 {{ subs.length }} 项
      </div>
    </div>

    <div class="flex items-center gap-1.5 mb-5">
      <button
        v-for="t in [
          { key: 'all', label: '全部' },
          { key: 'app', label: '应用' },
          { key: 'tool', label: '工具' },
          { key: 'kb_pack', label: '知识包' },
          { key: 'template', label: '模板' },
        ]"
        :key="t.key"
        class="px-3.5 py-1.5 rounded-full text-[12.5px] font-medium border"
        :class="filter === t.key ? 'bg-primary text-white border-primary' : 'bg-white border-line text-ink-2 hover:border-line-strong'"
        @click="filter = t.key as any"
      >
        {{ t.label }}
      </button>
    </div>

    <div v-loading="loading" class="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-4">
      <div v-for="item in filtered" :key="item.id" class="card p-5 flex flex-col hover:shadow-lg transition">
        <div class="flex items-start justify-between">
          <div class="w-10 h-10 rounded-xl bg-gradient-to-br from-indigo-500 to-violet-500 text-white flex items-center justify-center shadow-md shadow-indigo-200">
            <Icon :name="typeMeta[item.item_type]?.icon || 'flow'" :size="18" />
          </div>
          <div class="flex items-center gap-1.5">
            <span class="tag tag-info">{{ reviewLabel[item.review_level] }}</span>
            <span class="tag" :class="item.status === 'published' ? 'tag-ok' : 'tag-warn'">{{ item.status === 'published' ? '已上架' : item.status }}</span>
          </div>
        </div>
        <div class="text-[14px] font-semibold text-ink mt-3">{{ item.title }}</div>
        <div class="text-[11.5px] text-ink-3 mt-1.5 leading-5 line-clamp-2 flex-1">{{ item.summary }}</div>
        <div class="flex items-center gap-2 mt-3 text-[10.5px] text-ink-3">
          <span class="tag tag-primary">{{ typeMeta[item.item_type]?.label }}</span>
          <span>{{ visibilityLabel[item.visibility] || item.visibility }}</span>
          <span class="mono">v{{ item.version }}</span>
          <span class="ml-auto">by {{ item.owner_name || '—' }}</span>
        </div>
        <div class="flex items-center gap-2 mt-4">
          <button class="btn btn-sm flex-1" @click="openDetail(item)">查看详情</button>
          <button
            class="btn btn-sm flex-1"
            :class="subscribedIds.has(item.id) ? 'btn-soft' : 'btn-primary'"
            :disabled="item.status !== 'published'"
            @click="subscribe(item)"
          >
            <Icon :name="subscribedIds.has(item.id) ? 'check' : 'plus'" :size="13" />
            {{ subscribedIds.has(item.id) ? '已订阅' : '一键订阅' }}
          </button>
        </div>
      </div>
      <div v-if="!loading && !filtered.length" class="card empty col-span-full">暂无已上架能力</div>
    </div>

    <el-dialog v-model="detailOpen" width="560px" :title="detail?.title">
      <div v-if="detail" class="space-y-4">
        <div class="flex items-center gap-2">
          <span class="tag tag-primary">{{ typeMeta[detail.item_type]?.label }}</span>
          <span class="tag tag-info">{{ reviewLabel[detail.review_level] }}</span>
          <span class="tag" :class="detail.status === 'published' ? 'tag-ok' : 'tag-warn'">{{ detail.status }}</span>
          <span class="tag" :class="detail.sample_test_passed ? 'tag-ok' : 'tag-danger'">{{ detail.sample_test_passed ? '示例试跑通过' : '试跑未通过' }}</span>
        </div>
        <p class="text-[12.5px] text-ink-2 leading-6">{{ detail.summary }}</p>
        <div class="rounded-xl bg-surface-2 border border-line p-3 grid grid-cols-2 gap-2 text-[11px]">
          <div><span class="text-ink-3">可见范围：</span>{{ visibilityLabel[detail.visibility] }}</div>
          <div><span class="text-ink-3">版本：</span>{{ detail.version }}</div>
          <div><span class="text-ink-3">上架人：</span>{{ detail.owner_name || '—' }}</div>
          <div><span class="text-ink-3">试跑：</span>{{ detail.sample_test_passed ? '通过' : '未通过' }}</div>
        </div>
        <div class="rounded-lg bg-indigo-50 border border-indigo-200 p-3 text-[11px] text-indigo-800 leading-5">
          订阅后调用内部工具时，平台使用加密托管的系统凭据，但强制注入您本人的实时权限上下文做业务数据过滤，杜绝代理越权。
        </div>
      </div>
      <template #footer>
        <button class="btn" @click="detailOpen = false">关闭</button>
        <button v-if="detail" class="btn btn-primary" :disabled="detail.status !== 'published'" @click="subscribe(detail); detailOpen = false">
          一键订阅
        </button>
      </template>
    </el-dialog>
  </div>
</template>
