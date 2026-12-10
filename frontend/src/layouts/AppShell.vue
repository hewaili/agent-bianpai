<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElNotification } from 'element-plus'
import { useAuthStore } from '@/stores/auth'
import { useInboxStore } from '@/stores/inbox'
import Icon from '@/components/Icon.vue'
import { api } from '@/api/http'
import { DEFAULT_PATH } from '@/router'

const auth = useAuthStore()
const inbox = useInboxStore()
const route = useRoute()
const router = useRouter()
const collapsed = ref(false)

const VIEW_META: Record<string, { label: string; icon: string; desc: string }> = {
  portal: { label: '员工端', icon: 'chat', desc: '统一问答 · 文档 · 待办 · 市场' },
  studio: { label: '开发工作室', icon: 'flow', desc: '画布编排 · 智能体 · 工具链' },
  admin: { label: '集团管理后台', icon: 'dashboard', desc: '网关 · 审批 · 摆渡 · 审计' },
  audit: { label: '合规审计端', icon: 'shield', desc: '全站只读 · 脱敏审计' },
}

const NAV: Record<string, { to: string; label: string; icon: string; name: string }[]> = {
  portal: [
    { to: '/portal/workspace', label: '智能问答工作台', icon: 'chat', name: 'workspace' },
    { to: '/portal/knowledge', label: '知识库与文档', icon: 'book', name: 'knowledge' },
    { to: '/portal/inbox', label: '站内待办中心', icon: 'inbox', name: 'inbox' },
    { to: '/portal/market', label: '内部能力市场', icon: 'store', name: 'market' },
  ],
  studio: [
    { to: '/studio/agents', label: '智能体编排', icon: 'flow', name: 'studio-agents' },
    { to: '/studio/tools', label: '工具链与测试台', icon: 'tools', name: 'studio-tools' },
    { to: '/studio/digital-employees', label: '数字员工', icon: 'bot', name: 'studio-de' },
    { to: '/studio/requests', label: '需求与反馈', icon: 'review', name: 'studio-requests' },
  ],
  admin: [
    { to: '/admin/overview', label: '运营总览', icon: 'dashboard', name: 'admin-overview' },
    { to: '/admin/review', label: '市场上架审批', icon: 'review', name: 'admin-review' },
    { to: '/admin/users', label: '组织与账号', icon: 'users', name: 'admin-users' },
    { to: '/admin/billing', label: '成本与预算', icon: 'layers', name: 'admin-billing' },
    { to: '/admin/requests', label: '需求与反馈治理', icon: 'review', name: 'admin-requests' },
    { to: '/admin/airgap', label: '涉密离线摆渡', icon: 'package', name: 'admin-airgap' },
    { to: '/admin/audit', label: '全链路审计', icon: 'shield', name: 'admin-audit' },
  ],
  audit: [
    { to: '/audit/logs', label: '合规审计日志', icon: 'shield', name: 'audit-logs' },
    { to: '/audit/billing', label: '成本与预算', icon: 'layers', name: 'audit-billing' },
    { to: '/audit/requests', label: '需求与反馈治理', icon: 'review', name: 'audit-requests' },
  ],
}

const currentView = computed(() => (route.meta.view as string) || 'portal')
const viewMeta = computed(() => VIEW_META[currentView.value])
const navItems = computed(() => NAV[currentView.value] || [])
const title = computed(() => (route.meta.title as string) || viewMeta.value.label)
const roleLabel = computed(() => {
  const map: Record<string, string> = {
    platform_admin: '平台管理员',
    dept_admin: '部门管理员',
    developer: '业务开发者',
    user: '普通员工',
    auditor: '审计员',
    de_owner: '数字员工负责人',
  }
  return map[auth.user?.role || ''] || '普通员工'
})
const clearanceLabel = computed(() => {
  const map: Record<string, string> = { public: '公开', internal: '内部', confidential: '机密' }
  return map[auth.user?.clearance_level || 'internal'] || '内部'
})

function badgeFor(item: { name: string }): number {
  if (item.name === 'inbox') return inbox.total
  if (item.name === 'admin-review') return inbox.marketReview
  return 0
}

// 切换视角下拉：员工端按待办总数、管理后台按待审市场上架数同步红点
function viewBadge(view: string): number {
  if (view === 'portal') return inbox.total
  if (view === 'admin') return inbox.marketReview
  return 0
}

// 未读数变化即提示：管理方待审审批 / 提交方审批结果
let lastReview = 0
let lastResult = 0

function notifyReview(count: number) {
  ElNotification({
    title: '待处理审批提醒',
    message: `您有 ${count} 条待处理的智能体发布审批，点击前往处理`,
    type: 'warning',
    duration: 8000,
    onClick: () => router.push('/portal/inbox?tab=approval'),
  })
}

function notifyResult() {
  const onlyRejected = inbox.resultApproved === 0 && inbox.resultRejected > 0
  const onlyApproved = inbox.resultRejected === 0 && inbox.resultApproved > 0
  ElNotification({
    title: onlyRejected ? '审批驳回提醒' : onlyApproved ? '审批通过提醒' : '审批结果提醒',
    message: onlyRejected
      ? `您有 ${inbox.marketResult} 条智能体发布申请未通过，点击查看驳回原因`
      : onlyApproved
        ? `您有 ${inbox.marketResult} 条智能体发布申请已通过，点击查看详情`
        : `您有 ${inbox.marketResult} 条智能体发布审批结果，点击查看详情`,
    type: onlyRejected ? 'error' : onlyApproved ? 'success' : 'warning',
    duration: 8000,
    onClick: () => router.push('/portal/inbox?tab=result'),
  })
}

watch(
  () => inbox.marketReview,
  (v) => {
    if (v > lastReview && v > 0 && auth.user?.role === 'platform_admin') notifyReview(v)
    lastReview = v
  },
)

watch(
  () => inbox.marketResult,
  (v) => {
    if (v > lastResult && v > 0) notifyResult()
    lastResult = v
  },
)

onMounted(async () => {
  await inbox.refresh()
  inbox.startPolling(45000)
})

onUnmounted(() => inbox.stopPolling())

watch(
  () => route.fullPath,
  () => inbox.refresh(),
)

function switchView(view: string) {
  router.push(DEFAULT_PATH[view] || '/portal/workspace')
}

function logout() {
  auth.logout()
  router.push('/login')
}

// —— 个人中心 ——
const profileOpen = ref(false)
const profile = ref<any>(null)
const profileLoading = ref(false)
const changePwd = ref({ old_password: '', new_password: '', confirm: '' })
const changingPwd = ref(false)

async function openProfile() {
  profileOpen.value = true
  profileLoading.value = true
  changePwd.value = { old_password: '', new_password: '', confirm: '' }
  try {
    profile.value = await api('/api/v1/auth/me/profile')
  } catch (e: any) {
    ElMessage.error(e.message || '获取个人信息失败')
  } finally {
    profileLoading.value = false
  }
}

async function submitChangePwd() {
  const f = changePwd.value
  if (!f.old_password || !f.new_password) {
    ElMessage.warning('请填写原密码与新密码')
    return
  }
  if (f.new_password !== f.confirm) {
    ElMessage.warning('两次输入的新密码不一致')
    return
  }
  changingPwd.value = true
  try {
    await api('/api/v1/auth/me/change-password', {
      method: 'POST',
      body: JSON.stringify({ old_password: f.old_password, new_password: f.new_password }),
    })
    ElMessage.success('密码已修改，请使用新密码重新登录')
    profileOpen.value = false
    auth.logout()
    router.push('/login')
  } catch (e: any) {
    ElMessage.error(e.message || '修改失败')
  } finally {
    changingPwd.value = false
  }
}
</script>

<template>
  <div class="h-full flex overflow-hidden">
    <aside
      class="flex-none bg-sidebar text-slate-300 flex flex-col transition-all duration-200"
      :class="collapsed ? 'w-[76px]' : 'w-[248px]'"
    >
      <div class="h-[64px] flex items-center gap-3 px-4 border-b border-white/10">
        <div class="w-9 h-9 rounded-xl bg-gradient-to-br from-indigo-500 to-violet-500 flex items-center justify-center text-white font-bold flex-none shadow-lg shadow-indigo-900/40">
          灵
        </div>
        <div v-if="!collapsed" class="min-w-0">
          <div class="text-white font-semibold text-[15px] leading-tight truncate">智域灵枢</div>
          <div class="text-[10px] text-slate-500 tracking-wide">LINGSHU HUB v3.1</div>
        </div>
      </div>

      <nav class="flex-1 px-3 py-3 space-y-1 overflow-y-auto">
        <router-link
          v-for="item in navItems"
          :key="item.to"
          :to="item.to"
          class="nav-item relative"
          :class="{ active: route.name === item.name || (item.name === 'studio-agents' && route.name === 'studio-editor') }"
          :title="item.label"
        >
          <span class="flex-none"><Icon :name="item.icon" :size="17" /></span>
          <span v-if="!collapsed" class="truncate">{{ item.label }}</span>
          <span
            v-if="badgeFor(item) > 0 && collapsed"
            class="absolute right-1.5 top-1.5 w-2 h-2 rounded-full bg-red-500"
            :class="inbox.hasHighPriority ? 'animate-pulse' : ''"
          ></span>
          <span
            v-else-if="badgeFor(item) > 0"
            class="ml-auto flex-none min-w-[20px] h-5 px-1.5 rounded-full bg-red-500 text-white text-[10px] font-semibold flex items-center justify-center"
            :class="inbox.hasHighPriority ? 'animate-pulse' : ''"
          >
            {{ badgeFor(item) > 99 ? '99+' : badgeFor(item) }}
          </span>
        </router-link>
      </nav>

      <div class="p-3 border-t border-white/10 flex items-center gap-1.5">
        <button
          class="flex-1 min-w-0 flex items-center gap-2.5 px-2.5 py-2 rounded-lg hover:bg-white/5 text-left"
          title="个人中心"
          @click="openProfile"
        >
          <span class="w-8 h-8 rounded-full bg-gradient-to-br from-indigo-500 to-violet-500 flex items-center justify-center text-[12px] font-semibold text-white flex-none">
            {{ auth.user?.name?.slice(0, 1) || 'U' }}
          </span>
          <span v-if="!collapsed" class="min-w-0 flex-1">
            <span class="block text-[12px] font-medium text-slate-100 truncate">{{ auth.user?.name }}</span>
            <span class="block text-[10px] text-slate-500 truncate">{{ roleLabel }} · {{ clearanceLabel }}级</span>
          </span>
        </button>
        <button
          class="flex-none w-8 h-8 rounded-lg hover:bg-white/5 flex items-center justify-center text-slate-500"
          title="退出登录"
          @click="logout"
        >
          <Icon name="logout" :size="14" />
        </button>
      </div>
    </aside>

    <div class="flex-1 min-w-0 flex flex-col">
      <header class="h-[58px] flex-none bg-white border-b border-line flex items-center justify-between px-5">
        <div class="flex items-center gap-3 min-w-0">
          <button class="btn btn-ghost btn-sm !px-2" @click="collapsed = !collapsed" title="折叠侧栏">
            <Icon name="layers" :size="16" />
          </button>
          <div class="h-5 w-px bg-line"></div>
          <div class="min-w-0">
            <div class="text-[14px] font-semibold text-ink truncate">{{ title }}</div>
          </div>
        </div>
        <div class="flex items-center gap-2.5">
          <button class="btn btn-sm relative" title="站内待办中心" @click="router.push('/portal/inbox')">
            <Icon name="inbox" :size="14" />
            <span
              v-if="inbox.total > 0"
              class="absolute -top-1.5 -right-1.5 min-w-[18px] h-[18px] px-1 rounded-full bg-red-500 text-white text-[9px] font-semibold flex items-center justify-center"
              :class="inbox.hasHighPriority ? 'animate-pulse' : ''"
            >
              {{ inbox.badgeText }}
            </span>
          </button>
          <el-dropdown trigger="click" @command="switchView">
            <button class="btn btn-sm">
              <Icon name="layers" :size="14" />
              切换视角
            </button>
            <template #dropdown>
              <el-dropdown-menu>
                <el-dropdown-item v-for="v in auth.views" :key="v" :command="v" :disabled="v === currentView">
                  <span class="flex items-center gap-2">
                    {{ VIEW_META[v]?.label || v }}
                    <span
                      v-if="viewBadge(v) > 0"
                      class="min-w-[18px] h-[18px] px-1 rounded-full bg-red-500 text-white text-[9px] font-semibold inline-flex items-center justify-center"
                      :class="(v === 'admin' || v === 'portal') && inbox.hasHighPriority ? 'animate-pulse' : ''"
                    >
                      {{ viewBadge(v) > 99 ? '99+' : viewBadge(v) }}
                    </span>
                  </span>
                </el-dropdown-item>
              </el-dropdown-menu>
            </template>
          </el-dropdown>
        </div>
      </header>

      <main class="flex-1 min-h-0 overflow-y-auto">
        <router-view />
      </main>
    </div>

    <el-drawer v-model="profileOpen" title="个人中心" size="420px">
      <div v-loading="profileLoading" class="space-y-5">
        <div v-if="profile" class="card !shadow-none">
          <div class="text-[12px] font-semibold text-ink mb-3 flex items-center gap-2">
            <Icon name="users" :size="14" /> 我的身份与权限边界
          </div>
          <div class="space-y-2 text-[11.5px]">
            <div class="flex justify-between"><span class="text-ink-3">姓名</span><span class="text-ink font-medium">{{ profile.name }}</span></div>
            <div class="flex justify-between"><span class="text-ink-3">工号 / 账号</span><span class="text-ink mono">{{ profile.employee_no }}</span></div>
            <div class="flex justify-between"><span class="text-ink-3">邮箱</span><span class="text-ink mono">{{ profile.email || '—' }}</span></div>
            <div class="flex justify-between"><span class="text-ink-3">所属公司</span><span class="text-ink">{{ profile.subsidiary_name }}</span></div>
            <div class="flex justify-between"><span class="text-ink-3">部门</span><span class="text-ink">{{ profile.dept_name }}</span></div>
            <div class="flex justify-between items-center">
              <span class="text-ink-3">角色</span>
              <span class="tag tag-primary">{{ roleLabel }}</span>
            </div>
            <div class="flex justify-between items-center">
              <span class="text-ink-3">可访问密级</span>
              <span class="tag" :class="`tag-${profile.clearance_level}`">{{ profile.clearance_level }}</span>
            </div>
            <div class="flex justify-between"><span class="text-ink-3">最近登录</span><span class="text-ink mono">{{ profile.last_login_at ? new Date(profile.last_login_at).toLocaleString('zh-CN') : '本次' }}</span></div>
          </div>
          <div class="mt-3 rounded-lg bg-surface-2 border border-line p-2.5 text-[11px] text-ink-2 leading-5">
            {{ profile.clearance_desc }}
            <template v-if="profile.is_hq_global_admin"><br />您是集团全局管理员：跨子公司检索时不受数据隔离限制，操作均被审计留痕。</template>
          </div>
        </div>

        <div class="card !shadow-none">
          <div class="text-[12px] font-semibold text-ink mb-3 flex items-center gap-2">
            <Icon name="key" :size="14" /> 修改密码
          </div>
          <div class="space-y-2.5">
            <div>
              <label class="field-label">原密码</label>
              <input v-model="changePwd.old_password" type="password" class="input" autocomplete="current-password" />
            </div>
            <div>
              <label class="field-label">新密码（至少 8 位且含字母与数字）</label>
              <input v-model="changePwd.new_password" type="password" class="input" autocomplete="new-password" />
            </div>
            <div>
              <label class="field-label">确认新密码</label>
              <input v-model="changePwd.confirm" type="password" class="input" autocomplete="new-password" />
            </div>
            <button class="btn btn-primary w-full" :disabled="changingPwd" @click="submitChangePwd">
              {{ changingPwd ? '提交中…' : '确认修改并重新登录' }}
            </button>
            <div class="text-[10.5px] text-ink-3 leading-4">修改成功后当前登录态将立即失效，需使用新密码重新登录。</div>
          </div>
        </div>
      </div>
    </el-drawer>
  </div>
</template>
