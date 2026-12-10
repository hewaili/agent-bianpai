<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { api } from '@/api/http'
import Icon from '@/components/Icon.vue'

const router = useRouter()
const route = useRoute()

const tab = ref<'pool' | 'feedback' | 'mine'>('pool')
const sort = ref<'hot' | 'latest'>('hot')
const rows = ref<any[]>([])
const loading = ref(false)

const statusMeta: Record<string, { label: string; cls: string }> = {
  open: { label: '待认领', cls: 'tag-info' },
  claimed: { label: '开发中', cls: 'tag-primary' },
  resolved: { label: '已上线', cls: 'tag-ok' },
  rejected: { label: '已回复', cls: 'tag-danger' },
}

const tabs = [
  { key: 'pool', label: '需求池' },
  { key: 'feedback', label: '收到的反馈' },
  { key: 'mine', label: '我负责的' },
] as const

async function load() {
  loading.value = true
  try {
    const q = new URLSearchParams({ tab: tab.value, sort: sort.value })
    rows.value = await api<any[]>(`/api/v1/studio/requests?${q}`)
  } catch (e: any) {
    ElMessage.error(e.message || '加载失败')
  } finally {
    loading.value = false
  }
}

function switchTab(t: 'pool' | 'feedback' | 'mine') {
  tab.value = t
  load()
}

async function claim(r: any) {
  try {
    await api(`/api/v1/studio/requests/${r.id}/claim`, { method: 'POST' })
    ElMessage.success('认领成功，可以开始创建智能体了')
    load()
  } catch (e: any) {
    ElMessage.error(e.message || '认领失败')
    load()
  }
}

function goCreate(r: any) {
  router.push({
    path: '/studio/agents',
    query: { draft_title: r.title, draft_desc: r.description || '' },
  })
}

// —— 结单回复 ——
const closeOpen = ref(false)
const closing = ref(false)
const closeTarget = ref<any>(null)
const closeForm = ref({ status: 'resolved', reply_note: '' })

function openClose(r: any) {
  closeTarget.value = r
  closeForm.value = { status: 'resolved', reply_note: '' }
  closeOpen.value = true
}

async function submitClose() {
  closing.value = true
  try {
    await api(`/api/v1/studio/requests/${closeTarget.value.id}/status`, {
      method: 'PATCH',
      body: JSON.stringify(closeForm.value),
    })
    ElMessage.success('已结单并通知提交人')
    closeOpen.value = false
    load()
  } catch (e: any) {
    ElMessage.error(e.message || '操作失败')
  } finally {
    closing.value = false
  }
}

onMounted(() => {
  const t = route.query.tab as any
  if (t && ['pool', 'feedback', 'mine'].includes(t)) tab.value = t
  load()
})
</script>

<template>
  <div>
    <div class="page-head">
      <div>
        <div class="page-title">需求与反馈</div>
        <div class="page-sub">认领员工需求心愿单 · 处理智能体使用反馈</div>
      </div>
    </div>

    <div class="flex items-center justify-between mb-5">
      <div class="inline-flex rounded-xl bg-surface-2 border border-line p-1 gap-1">
        <button
          v-for="t in tabs"
          :key="t.key"
          class="px-4 py-1.5 rounded-lg text-[12px] font-medium transition"
          :class="tab === t.key ? 'bg-white text-ink shadow-sm' : 'text-ink-3 hover:text-ink'"
          @click="switchTab(t.key)"
        >{{ t.label }}</button>
      </div>
      <div v-if="tab === 'pool'" class="inline-flex rounded-xl bg-surface-2 border border-line p-1 gap-1">
        <button
          class="px-3 py-1 rounded-lg text-[11.5px]"
          :class="sort === 'hot' ? 'bg-white text-ink shadow-sm' : 'text-ink-3'"
          @click="sort = 'hot'; load()"
        >按热度</button>
        <button
          class="px-3 py-1 rounded-lg text-[11.5px]"
          :class="sort === 'latest' ? 'bg-white text-ink shadow-sm' : 'text-ink-3'"
          @click="sort = 'latest'; load()"
        >最新</button>
      </div>
    </div>

    <div v-loading="loading" class="space-y-2.5">
      <div v-for="r in rows" :key="r.id" class="card p-4">
        <div class="flex items-start justify-between gap-3">
          <div class="min-w-0 flex-1">
            <div class="flex items-center gap-1.5 flex-wrap">
              <span class="text-[13.5px] font-semibold text-ink">{{ r.title }}</span>
              <span class="tag" :class="statusMeta[r.status]?.cls || 'tag-info'">{{ statusMeta[r.status]?.label || r.status }}</span>
              <span v-if="r.request_type === 'agent_feedback'" class="tag tag-warn">智能体反馈</span>
              <span v-if="r.request_type === 'new_agent'" class="tag tag-info">{{ r.vote_count }} 人附议</span>
              <span v-if="r.scope === 'group'" class="tag tag-primary">集团级</span>
            </div>
            <div class="text-[11.5px] text-ink-2 mt-1.5 leading-5">{{ r.description }}</div>
            <div class="text-[10px] text-ink-3 mt-1.5">
              <template v-if="r.request_type === 'agent_feedback'">
                来自 {{ r.submitter_name }}（{{ r.submitter_dept }}）· 目标智能体「{{ r.target_agent_name || '—' }}」
              </template>
              <template v-else>
                {{ r.submitter_name }} · {{ r.submitter_dept }} · {{ new Date(r.created_at).toLocaleDateString('zh-CN') }}
              </template>
            </div>
            <div v-if="r.reply_note" class="mt-2 rounded-lg bg-emerald-50 border border-emerald-200 p-2 text-[11px] text-emerald-800">
              处理说明：{{ r.reply_note }}
            </div>
          </div>
          <div class="flex-none flex flex-col gap-1.5">
            <template v-if="tab === 'pool'">
              <button v-if="r.status === 'open'" class="btn btn-sm btn-primary" @click="claim(r)">我来认领</button>
            </template>
            <template v-if="r.status === 'claimed' && r.assignee_id">
              <button class="btn btn-sm btn-primary" @click="goCreate(r)"><Icon name="plus" :size="12" /> 去创建智能体</button>
              <button class="btn btn-sm" @click="openClose(r)">标记已解决 / 暂不处理</button>
            </template>
          </div>
        </div>
      </div>
      <div v-if="!loading && !rows.length" class="card empty">
        {{ tab === 'pool' ? '需求池暂无待认领需求' : tab === 'feedback' ? '还没有收到智能体反馈' : '你还没有认领的需求或反馈' }}
      </div>
    </div>

    <el-dialog v-model="closeOpen" title="处理结果" width="460px">
      <div class="space-y-3">
        <div>
          <label class="field-label">处理结论</label>
          <el-radio-group v-model="closeForm.status">
            <el-radio value="resolved">已解决（智能体已上线）</el-radio>
            <el-radio value="rejected">暂不处理</el-radio>
          </el-radio-group>
        </div>
        <div>
          <label class="field-label">处理说明（将通知提交人）</label>
          <textarea v-model="closeForm.reply_note" class="textarea" rows="3" placeholder="如：智能体已上线并在市场发布，欢迎试用"></textarea>
        </div>
      </div>
      <template #footer>
        <button class="btn" @click="closeOpen = false">取消</button>
        <button class="btn btn-primary" :disabled="closing" @click="submitClose">{{ closing ? '提交中…' : '确认并通知提交人' }}</button>
      </template>
    </el-dialog>
  </div>
</template>
