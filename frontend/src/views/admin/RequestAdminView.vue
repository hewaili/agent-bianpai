<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { api } from '@/api/http'
import { useAuthStore } from '@/stores/auth'
import Icon from '@/components/Icon.vue'

const auth = useAuthStore()
const isAdmin = computed(() => auth.user?.role === 'platform_admin')

const rows = ref<any[]>([])
const devs = ref<any[]>([])
const loading = ref(false)
const subsidiaryId = ref('')
const requestType = ref('')
const status = ref('')
const subsidiaries = ref<any[]>([])

const statusMeta: Record<string, { label: string; cls: string }> = {
  open: { label: '待认领', cls: 'tag-info' },
  claimed: { label: '开发中', cls: 'tag-primary' },
  resolved: { label: '已上线', cls: 'tag-ok' },
  rejected: { label: '已回复', cls: 'tag-danger' },
}

async function load() {
  loading.value = true
  try {
    const q = new URLSearchParams()
    if (subsidiaryId.value) q.set('subsidiary_id', subsidiaryId.value)
    if (requestType.value) q.set('request_type', requestType.value)
    if (status.value) q.set('status', status.value)
    rows.value = await api<any[]>(`/api/v1/admin/requests?${q}`)
  } catch (e: any) {
    ElMessage.error(e.message || '加载失败')
  } finally {
    loading.value = false
  }
}

async function loadDevs() {
  if (devs.value.length) return
  try {
    const users = await api<any[]>('/api/v1/admin/users')
    devs.value = users.filter((u) => ['developer', 'platform_admin', 'dept_admin'].includes(u.role) && u.is_active)
  } catch {
    devs.value = []
  }
}

onMounted(async () => {
  load()
  loadDevs()
  try {
    const orgs = await api<any[]>('/api/v1/orgs')
    subsidiaries.value = orgs.filter((o) => o.org_type === 'subsidiary')
  } catch {
    subsidiaries.value = []
  }
})

// —— 指派 ——
const assignOpen = ref(false)
const assigning = ref(false)
const assignTarget = ref<any>(null)
const assignForm = ref({ assignee_id: '' })

function openAssign(r: any) {
  assignTarget.value = r
  assignForm.value = { assignee_id: '' }
  assignOpen.value = true
}

async function submitAssign() {
  if (!assignForm.value.assignee_id) {
    ElMessage.warning('请选择开发者')
    return
  }
  assigning.value = true
  try {
    const res = await api<any>(`/api/v1/admin/requests/${assignTarget.value.id}/assign`, {
      method: 'POST',
      body: JSON.stringify({ assignee_id: assignForm.value.assignee_id }),
    })
    ElMessage.success(`已指派，${res.assignee_id ? '' : ''}待办已送达被指派人`)
    assignOpen.value = false
    load()
  } catch (e: any) {
    ElMessage.error(e.message || '指派失败')
  } finally {
    assigning.value = false
  }
}
</script>

<template>
  <div>
    <div class="page-head">
      <div>
        <div class="page-title">需求与反馈治理</div>
        <div class="page-sub">全集团新需求与智能体反馈 · 指派开发者闭环</div>
      </div>
    </div>

    <div class="flex items-center gap-2 mb-5 text-[12px]">
      <select v-model="subsidiaryId" class="input !w-44" @change="load">
        <option value="">全部子公司</option>
        <option v-for="s in subsidiaries" :key="s.id" :value="s.id">{{ s.name }}</option>
      </select>
      <select v-model="requestType" class="input !w-36" @change="load">
        <option value="">全部类型</option>
        <option value="new_agent">新智能体需求</option>
        <option value="agent_feedback">智能体反馈</option>
      </select>
      <select v-model="status" class="input !w-36" @change="load">
        <option value="">全部状态</option>
        <option v-for="(m, k) in statusMeta" :key="k" :value="k">{{ m.label }}</option>
      </select>
      <button class="btn btn-sm" @click="load"><Icon name="refresh" :size="13" /> 刷新</button>
    </div>

    <div v-loading="loading" class="space-y-2.5">
      <div v-for="r in rows" :key="r.id" class="card p-4 flex items-start justify-between gap-3">
        <div class="min-w-0 flex-1">
          <div class="flex items-center gap-1.5 flex-wrap">
            <span class="text-[13.5px] font-semibold text-ink">{{ r.title }}</span>
            <span class="tag" :class="statusMeta[r.status]?.cls || 'tag-info'">{{ statusMeta[r.status]?.label || r.status }}</span>
            <span :class="r.request_type === 'agent_feedback' ? 'tag tag-warn' : 'tag tag-info'">
              {{ r.request_type === 'agent_feedback' ? '反馈' : '需求' }}
            </span>
            <span v-if="r.request_type === 'new_agent'" class="text-[11px] text-primary font-semibold">{{ r.vote_count }} 人附议</span>
          </div>
          <div class="text-[11px] text-ink-3 mt-1.5 line-clamp-1">{{ r.description }}</div>
          <div class="text-[10px] text-ink-3 mt-1">
            {{ r.subsidiary_name }} · {{ r.submitter_name }}（{{ r.submitter_dept }}）
            <template v-if="r.assignee_name"> · 负责人：{{ r.assignee_name }}</template>
            · {{ new Date(r.created_at).toLocaleDateString('zh-CN') }}
          </div>
        </div>
        <button
          v-if="isAdmin && (r.status === 'open' || r.status === 'claimed')"
          class="btn btn-sm btn-primary flex-none"
          @click="openAssign(r)"
        >{{ r.status === 'claimed' ? '重新指派' : '指派开发者' }}</button>
      </div>
      <div v-if="!loading && !rows.length" class="card empty">暂无需求与反馈</div>
    </div>

    <el-dialog v-model="assignOpen" :title="`指派：${assignTarget?.title || ''}`" width="440px">
      <div class="space-y-3">
        <div class="text-[11.5px] text-ink-2">指派后该开发者将收到「需求派单」站内待办。</div>
        <div>
          <label class="field-label">选择开发者</label>
          <select v-model="assignForm.assignee_id" class="input">
            <option value="">请选择</option>
            <option v-for="d in devs" :key="d.id" :value="d.id">{{ d.name }}（{{ d.employee_no }}）</option>
          </select>
        </div>
      </div>
      <template #footer>
        <button class="btn" @click="assignOpen = false">取消</button>
        <button class="btn btn-primary" :disabled="assigning" @click="submitAssign">{{ assigning ? '指派中…' : '确认指派' }}</button>
      </template>
    </el-dialog>
  </div>
</template>
