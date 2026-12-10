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

// —— 需求心愿单 / 提需求 / 智能体反馈 ——
const activeTab = ref<'items' | 'wishes'>('items')
const wishes = ref<any[]>([])
const wishSort = ref<'hot' | 'latest'>('hot')
const wishLoading = ref(false)

const wishStatusMeta: Record<string, { label: string; cls: string }> = {
  open: { label: '待认领', cls: 'tag-info' },
  claimed: { label: '开发中', cls: 'tag-primary' },
  resolved: { label: '已上线', cls: 'tag-ok' },
  rejected: { label: '已回复', cls: 'tag-danger' },
}

async function loadWishes() {
  wishLoading.value = true
  try {
    wishes.value = await api<any[]>(`/api/v1/market/requests?sort=${wishSort.value}`)
  } catch (e: any) {
    ElMessage.error(e.message || '加载心愿单失败')
  } finally {
    wishLoading.value = false
  }
}

function switchTab(t: 'items' | 'wishes') {
  activeTab.value = t
  if (t === 'wishes' && !wishes.value.length) loadWishes()
}

async function voteWish(w: any) {
  try {
    const res = await api<any>(`/api/v1/market/requests/${w.id}/vote`, { method: 'POST' })
    w.vote_count = res.vote_count
    w.has_voted = res.has_voted
  } catch (e: any) {
    ElMessage.error(e.message || '操作失败')
  }
}

// 提新需求
const wishOpen = ref(false)
const wishSubmitting = ref(false)
const wishForm = ref({ title: '', description: '', scope: 'subsidiary' })

function openWishForm() {
  wishForm.value = { title: '', description: '', scope: 'subsidiary' }
  wishOpen.value = true
}

async function submitWish() {
  if (wishForm.value.title.trim().length < 2) {
    ElMessage.warning('请填写需求标题')
    return
  }
  wishSubmitting.value = true
  try {
    await api('/api/v1/market/requests', {
      method: 'POST',
      body: JSON.stringify({ request_type: 'new_agent', ...wishForm.value }),
    })
    ElMessage.success('需求已提交，邀请同事 +1 附议可加速被认领')
    wishOpen.value = false
    activeTab.value = 'wishes'
    loadWishes()
  } catch (e: any) {
    ElMessage.error(e.message || '提交失败')
  } finally {
    wishSubmitting.value = false
  }
}

// 智能体反馈（直达作者）
const fbOpen = ref(false)
const fbSubmitting = ref(false)
const fbForm = ref({ title: '', description: '' })
const fbTarget = ref<any>(null)

function openFeedback(item: MarketItem) {
  fbTarget.value = item
  fbForm.value = { title: '', description: '' }
  fbOpen.value = true
}

async function sendAgentFeedback() {
  if (fbForm.value.title.trim().length < 2) {
    ElMessage.warning('请填写反馈标题')
    return
  }
  fbSubmitting.value = true
  try {
    await api('/api/v1/market/requests', {
      method: 'POST',
      body: JSON.stringify({
        request_type: 'agent_feedback',
        title: fbForm.value.title.trim(),
        description: fbForm.value.description,
        target_agent_id: fbTarget.value.ref_id,
      }),
    })
    ElMessage.success('反馈已送达智能体作者')
    fbOpen.value = false
  } catch (e: any) {
    ElMessage.error(e.message || '提交失败')
  } finally {
    fbSubmitting.value = false
  }
}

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
  loadFeedback(item.id)
}

// —— L-08a 评价 ——
const feedback = ref<any>(null)
const myRating = ref(0)
const myComment = ref('')
const feedbackSubmitting = ref(false)

async function loadFeedback(itemId: string) {
  try {
    feedback.value = await api<any>(`/api/v1/market/items/${itemId}/feedback`)
  } catch {
    feedback.value = null
  }
}

async function submitFeedback() {
  if (!detail.value) return
  if (!myRating.value) {
    ElMessage.warning('请先选择 1-5 星评分')
    return
  }
  feedbackSubmitting.value = true
  try {
    await api(`/api/v1/market/items/${detail.value.id}/feedback`, {
      method: 'POST',
      body: JSON.stringify({ rating: myRating.value, comment: myComment.value }),
    })
    ElMessage.success('评价已提交')
    myRating.value = 0
    myComment.value = ''
    loadFeedback(detail.value.id)
  } catch (e: any) {
    ElMessage.error(e.message || '提交失败')
  } finally {
    feedbackSubmitting.value = false
  }
}
</script>

<template>
  <div class="page">
    <div class="page-head">
      <div>
        <div class="page-title">内部能力市场</div>
        <div class="page-sub">浏览并订阅集团内部能力</div>
      </div>
      <div class="flex items-center gap-2 text-[12px] text-ink-3">
        <Icon name="layers" :size="14" /> 已订阅 {{ subs.length }} 项
      </div>
    </div>

    <div class="flex items-center justify-between mb-5">
      <div class="inline-flex rounded-xl bg-surface-2 border border-line p-1 gap-1">
        <button
          class="px-4 py-1.5 rounded-lg text-[12px] font-medium transition"
          :class="activeTab === 'items' ? 'bg-white text-ink shadow-sm' : 'text-ink-3 hover:text-ink'"
          @click="switchTab('items')"
        >全部智能体</button>
        <button
          class="px-4 py-1.5 rounded-lg text-[12px] font-medium transition"
          :class="activeTab === 'wishes' ? 'bg-white text-ink shadow-sm' : 'text-ink-3 hover:text-ink'"
          @click="switchTab('wishes')"
        >需求心愿单</button>
      </div>
      <button v-if="activeTab === 'items'" class="btn btn-primary" @click="openWishForm">
        <Icon name="plus" :size="14" /> 没找到？提个新需求
      </button>
    </div>

    <template v-if="activeTab === 'items'">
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
        </div>
        <div class="text-[14px] font-semibold text-ink mt-3">{{ item.title }}</div>
        <div class="text-[11.5px] text-ink-3 mt-1.5 leading-5 line-clamp-2 flex-1">{{ item.summary }}</div>
        <div class="text-[10.5px] text-ink-3 mt-3">发布：{{ item.owner_name || '—' }}</div>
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
          <button
            v-if="item.item_type === 'app'"
            class="btn btn-sm"
            title="向智能体作者反馈使用建议"
            @click="openFeedback(item)"
          >反馈建议</button>
        </div>
      </div>
      <div v-if="!loading && !filtered.length" class="card empty col-span-full">
        暂无已上架能力
        <button class="btn btn-primary mt-3" @click="openWishForm">没找到？提个新需求</button>
      </div>
    </div>
    </template>

    <div v-else>
      <div class="flex items-center justify-between mb-4">
        <div class="inline-flex rounded-xl bg-surface-2 border border-line p-1 gap-1">
          <button
            class="px-3 py-1 rounded-lg text-[11.5px]"
            :class="wishSort === 'hot' ? 'bg-white text-ink shadow-sm' : 'text-ink-3'"
            @click="wishSort = 'hot'; loadWishes()"
          >按热度</button>
          <button
            class="px-3 py-1 rounded-lg text-[11.5px]"
            :class="wishSort === 'latest' ? 'bg-white text-ink shadow-sm' : 'text-ink-3'"
            @click="wishSort = 'latest'; loadWishes()"
          >最新</button>
        </div>
        <button class="btn btn-sm btn-primary" @click="openWishForm"><Icon name="plus" :size="13" /> 提新需求</button>
      </div>
      <div v-loading="wishLoading" class="space-y-2.5">
        <div v-for="w in wishes" :key="w.id" class="card p-4 flex items-center gap-4">
          <button
            class="flex-none w-14 py-1.5 rounded-xl border transition text-center"
            :class="w.has_voted ? 'border-primary bg-primary-soft text-primary' : 'border-line hover:border-primary'"
            :title="w.has_voted ? '点击取消附议' : '+1 附议'"
            @click="voteWish(w)"
          >
            <div class="text-[15px] font-bold leading-none">{{ w.vote_count }}</div>
            <div class="text-[9.5px] mt-0.5">{{ w.has_voted ? '已附议' : '+1' }}</div>
          </button>
          <div class="min-w-0 flex-1">
            <div class="flex items-center gap-1.5 flex-wrap">
              <span class="text-[13px] font-semibold text-ink">{{ w.title }}</span>
              <span class="tag" :class="wishStatusMeta[w.status]?.cls || 'tag-info'">{{ wishStatusMeta[w.status]?.label || w.status }}</span>
              <span v-if="w.scope === 'group'" class="tag tag-warn">集团级</span>
            </div>
            <div class="text-[11px] text-ink-3 mt-1 line-clamp-1">{{ w.description }}</div>
            <div class="text-[10px] text-ink-3 mt-1">{{ w.submitter_name }} · {{ w.submitter_dept }} · {{ new Date(w.created_at).toLocaleDateString('zh-CN') }}</div>
          </div>
          <div v-if="w.reply_note" class="flex-none max-w-[220px] rounded-lg bg-emerald-50 border border-emerald-200 p-2 text-[10.5px] text-emerald-800">
            {{ w.reply_note }}
          </div>
        </div>
        <div v-if="!wishLoading && !wishes.length" class="card empty">心愿单还是空的，来提第一个需求吧</div>
      </div>
    </div>

    <el-dialog v-model="wishOpen" title="提一个新智能体需求" width="520px">
      <div class="space-y-3">
        <div>
          <label class="field-label">需求标题</label>
          <input v-model="wishForm.title" class="input" maxlength="120" placeholder="如：差旅报销自动审核助手" />
        </div>
        <div>
          <label class="field-label">业务场景 / 痛点 / 期望效果</label>
          <textarea v-model="wishForm.description" class="textarea" rows="4" placeholder="描述你的使用场景、目前遇到的痛点、期望智能体帮你做到什么"></textarea>
        </div>
        <div>
          <label class="field-label">可见范围</label>
          <el-radio-group v-model="wishForm.scope">
            <el-radio value="subsidiary">本公司可见</el-radio>
            <el-radio value="group">集团可见（希望全集团都能附议）</el-radio>
          </el-radio-group>
        </div>
        <div class="text-[10.5px] text-ink-3 leading-4">需求提交后进入心愿单，邀请同事 +1 附议，热度越高越优先被开发者认领开发。</div>
      </div>
      <template #footer>
        <button class="btn" @click="wishOpen = false">取消</button>
        <button class="btn btn-primary" :disabled="wishSubmitting" @click="submitWish">{{ wishSubmitting ? '提交中…' : '提交需求' }}</button>
      </template>
    </el-dialog>

    <el-dialog v-model="fbOpen" :title="`反馈建议：${fbTarget?.title || ''}`" width="480px">
      <div class="space-y-3">
        <div class="text-[11px] text-ink-2">反馈将直达该智能体作者，帮助其持续改进。</div>
        <div>
          <label class="field-label">反馈标题</label>
          <input v-model="fbForm.title" class="input" maxlength="120" placeholder="一句话说明你的建议" />
        </div>
        <div>
          <label class="field-label">详细说明（选填）</label>
          <textarea v-model="fbForm.description" class="textarea" rows="3"></textarea>
        </div>
      </div>
      <template #footer>
        <button class="btn" @click="fbOpen = false">取消</button>
        <button class="btn btn-primary" :disabled="fbSubmitting" @click="sendAgentFeedback">{{ fbSubmitting ? '提交中…' : '发送反馈' }}</button>
      </template>
    </el-dialog>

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
          <div v-if="feedback" class="col-span-2">
            <span class="text-ink-3">用户评分：</span>
            <span class="text-amber-500 font-semibold">{{ feedback.average_rating || '—' }}</span>
            <span class="text-ink-3"> / 5（{{ feedback.count }} 条评价）</span>
          </div>
        </div>

        <div v-if="detail.status === 'published'" class="border-t border-line pt-3">
          <div class="text-[12px] font-semibold text-ink mb-2">我要评价</div>
          <div class="flex items-center gap-1.5 mb-2">
            <button
              v-for="n in 5"
              :key="n"
              class="text-[20px] leading-none transition"
              :class="n <= myRating ? 'text-amber-400' : 'text-slate-300 hover:text-amber-300'"
              @click="myRating = n"
            >★</button>
          </div>
          <textarea v-model="myComment" class="textarea" rows="2" placeholder="使用体验（选填）"></textarea>
          <button class="btn btn-sm btn-primary mt-2" :disabled="feedbackSubmitting" @click="submitFeedback">
            {{ feedbackSubmitting ? '提交中…' : '提交评价' }}
          </button>
        </div>

        <div v-if="feedback?.reviews?.length" class="border-t border-line pt-3">
          <div class="text-[12px] font-semibold text-ink mb-2">评价列表</div>
          <div class="space-y-2 max-h-[200px] overflow-y-auto">
            <div v-for="r in feedback.reviews" :key="r.id" class="rounded-lg bg-surface-2 p-2.5">
              <div class="flex items-center justify-between mb-0.5">
                <span class="text-[11px] font-medium text-ink">{{ r.user_name }}</span>
                <span class="text-amber-400 text-[12px]">{{ '★'.repeat(r.rating) }}<span class="text-slate-300">{{ '★'.repeat(5 - r.rating) }}</span></span>
              </div>
              <div v-if="r.comment" class="text-[11px] text-ink-2">{{ r.comment }}</div>
              <div class="text-[9.5px] text-ink-3 mt-0.5">{{ new Date(r.created_at).toLocaleString('zh-CN') }}</div>
            </div>
          </div>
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
