<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElNotification } from 'element-plus'
import { useAuthStore } from '@/stores/auth'
import { useInboxStore } from '@/stores/inbox'
import Icon from '@/components/Icon.vue'
import { DEFAULT_PATH } from '@/router'

const auth = useAuthStore()
const inbox = useInboxStore()
const route = useRoute()
const router = useRouter()
const collapsed = ref(false)

const VIEW_META: Record<string, { label: string; icon: string; desc: string }> = {
  portal: { label: '员工端', icon: 'chat', desc: '统一问答 · 文档 · 待办 · 市场' },
  studio: { label: '开发工作室', icon: 'flow', desc: '画布编排 · DeepAgent · 工具链' },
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
  ],
  admin: [
    { to: '/admin/overview', label: '运营总览', icon: 'dashboard', name: 'admin-overview' },
    { to: '/admin/review', label: '市场上架审批', icon: 'review', name: 'admin-review' },
    { to: '/admin/users', label: '组织与账号', icon: 'users', name: 'admin-users' },
    { to: '/admin/airgap', label: '涉密离线摆渡', icon: 'package', name: 'admin-airgap' },
    { to: '/admin/audit', label: '全链路审计', icon: 'shield', name: 'admin-audit' },
  ],
  audit: [{ to: '/audit/logs', label: '合规审计日志', icon: 'shield', name: 'audit-logs' }],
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

      <div v-if="!collapsed" class="px-3 pt-4 pb-2">
        <div class="flex items-center gap-2 px-2.5 py-2 rounded-lg bg-white/5 border border-white/5">
          <span class="w-7 h-7 rounded-lg bg-indigo-500/20 text-indigo-300 flex items-center justify-center">
            <Icon :name="viewMeta.icon" :size="15" />
          </span>
          <div class="min-w-0">
            <div class="text-[12px] font-semibold text-slate-100">{{ viewMeta.label }}</div>
            <div class="text-[10px] text-slate-500 truncate">{{ viewMeta.desc }}</div>
          </div>
          <span
            v-if="viewBadge(currentView) > 0"
            class="ml-auto flex-none min-w-[20px] h-5 px-1.5 rounded-full bg-red-500 text-white text-[10px] font-semibold flex items-center justify-center"
            :class="inbox.hasHighPriority ? 'animate-pulse' : ''"
            :title="`${viewBadge(currentView)} 条待处理`"
          >
            {{ viewBadge(currentView) > 99 ? '99+' : viewBadge(currentView) }}
          </span>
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

      <div class="p-3 border-t border-white/10">
        <button
          class="w-full flex items-center gap-2.5 px-2.5 py-2 rounded-lg hover:bg-white/5 text-left"
          @click="logout"
        >
          <span class="w-8 h-8 rounded-full bg-gradient-to-br from-slate-600 to-slate-700 flex items-center justify-center text-[12px] font-semibold text-white flex-none">
            {{ auth.user?.name?.slice(0, 1) || 'U' }}
          </span>
          <span v-if="!collapsed" class="min-w-0 flex-1">
            <span class="block text-[12px] font-medium text-slate-100 truncate">{{ auth.user?.name }}</span>
            <span class="block text-[10px] text-slate-500 truncate">{{ roleLabel }} · {{ clearanceLabel }}级</span>
          </span>
          <span v-if="!collapsed" class="text-slate-500"><Icon name="logout" :size="14" /></span>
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
            <div class="text-[11px] text-ink-3 truncate">{{ auth.user?.subsidiary_name }} · {{ auth.user?.dept_name }}</div>
          </div>
        </div>
        <div class="flex items-center gap-2.5">
          <span class="tag tag-primary">{{ roleLabel }}</span>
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
          <div class="hidden md:flex items-center gap-2 pl-2 border-l border-line">
            <span class="text-[12px] text-ink-2">{{ auth.user?.employee_no }}</span>
            <span class="tag" :class="`tag-${auth.user?.clearance_level === 'confidential' ? 'danger' : auth.user?.clearance_level === 'internal' ? 'internal' : 'public'}`">
              {{ clearanceLabel }}
            </span>
          </div>
        </div>
      </header>

      <main class="flex-1 min-h-0 overflow-y-auto">
        <router-view />
      </main>
    </div>
  </div>
</template>
