<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { api } from '@/api/http'
import { useAuthStore } from '@/stores/auth'
import Icon from '@/components/Icon.vue'

const auth = useAuthStore()
const users = ref<any[]>([])
const loading = ref(false)
const search = ref('')

const filtered = computed(() =>
  users.value.filter(
    (u) =>
      !search.value ||
      u.username.includes(search.value) ||
      u.name.includes(search.value) ||
      u.employee_no.includes(search.value),
  ),
)

const roleLabel: Record<string, string> = {
  platform_admin: '平台管理员',
  dept_admin: '部门管理员',
  developer: '业务开发者',
  user: '普通员工',
  auditor: '审计员',
  de_owner: '数字员工负责人',
}

async function load() {
  loading.value = true
  try {
    users.value = await api<any[]>('/api/v1/admin/users')
  } catch (e: any) {
    ElMessage.error(e.message || '加载失败')
  } finally {
    loading.value = false
  }
}

onMounted(load)

async function toggle(u: any) {
  if (u.id === auth.user?.id) {
    ElMessage.warning('不能停用当前登录账号')
    return
  }
  const action = u.is_active ? 'disable' : 'enable'
  try {
    await ElMessageBox.confirm(
      u.is_active
        ? `停用 ${u.name}（${u.employee_no}）后其旧 JWT 将立即失效，确认？`
        : `恢复 ${u.name} 的账号？`,
      u.is_active ? '停用账号' : '启用账号',
      { type: 'warning' },
    )
    await api(`/api/v1/admin/users/${u.id}/${action}`, { method: 'POST' })
    ElMessage.success(u.is_active ? '已停用，旧凭证将在 1 秒内失效' : '已启用')
    load()
  } catch (e: any) {
    if (e !== 'cancel') ElMessage.error(e.message || '操作失败')
  }
}
</script>

<template>
  <div class="page">
    <div class="page-head">
      <div>
        <div class="page-title">组织与账号</div>
        <div class="page-sub">集团总部 → 子公司 → 部门三级隔离 · 停用即时自增 token_version 吊销旧 JWT</div>
      </div>
      <div class="flex items-center gap-2">
        <div class="relative w-[220px]">
          <span class="absolute left-2.5 top-2.5 text-slate-400"><Icon name="search" :size="15" /></span>
          <input v-model="search" class="input !pl-8" placeholder="搜索姓名 / 账号 / 工号" />
        </div>
        <button class="btn" @click="load"><Icon name="refresh" :size="15" /> 刷新</button>
      </div>
    </div>

    <div class="card">
      <div class="grid grid-cols-[1.2fr_0.9fr_1fr_1fr_0.7fr_0.9fr_0.9fr] gap-3 px-5 py-2.5 bg-surface-2 text-[11px] font-medium text-ink-3 border-b border-line">
        <span>姓名 / 账号</span><span>工号</span><span>组织</span><span>部门</span><span>密级</span><span>角色 / 状态</span><span class="text-right">操作</span>
      </div>
      <div v-loading="loading">
        <div v-for="u in filtered" :key="u.id" class="grid grid-cols-[1.2fr_0.9fr_1fr_1fr_0.7fr_0.9fr_0.9fr] gap-3 px-5 py-3 border-b border-line/70 items-center">
          <div class="flex items-center gap-2 min-w-0">
            <span class="w-8 h-8 rounded-full bg-gradient-to-br from-slate-500 to-slate-700 text-white flex items-center justify-center text-[11px] font-semibold flex-none">{{ u.name.slice(0, 1) }}</span>
            <div class="min-w-0">
              <div class="text-[12.5px] font-medium text-ink truncate">{{ u.name }}</div>
              <div class="text-[10px] text-ink-3 mono truncate">{{ u.username }}</div>
            </div>
          </div>
          <span class="text-[11px] mono text-ink-2">{{ u.employee_no }}</span>
          <span class="text-[11px] text-ink-2 truncate">{{ u.subsidiary_name }}</span>
          <span class="text-[11px] text-ink-2 truncate">{{ u.dept_name }}</span>
          <span><span class="tag" :class="`tag-${u.clearance_level}`">{{ u.clearance_level }}</span></span>
          <div class="space-y-1">
            <div class="text-[11px] text-ink-2">{{ roleLabel[u.role] || u.role }}</div>
            <span class="tag" :class="u.is_active ? 'tag-ok' : 'tag-danger'">{{ u.is_active ? '正常' : '已停用' }}</span>
          </div>
          <div class="text-right">
            <button class="btn btn-sm" :class="u.is_active ? 'btn-danger' : 'btn-primary'" :disabled="u.id === auth.user?.id" @click="toggle(u)">
              {{ u.is_active ? '停用' : '启用' }}
            </button>
            <div class="text-[9.5px] text-ink-3 mt-1 mono">tv={{ u.token_version }}</div>
          </div>
        </div>
        <div v-if="!filtered.length" class="empty">暂无用户</div>
      </div>
    </div>
  </div>
</template>
