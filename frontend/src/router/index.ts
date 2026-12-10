import { createRouter, createWebHistory, type RouteRecordRaw } from 'vue-router'
import { useAuthStore } from '@/stores/auth'

export const DEFAULT_PATH: Record<string, string> = {
  portal: '/portal/workspace',
  studio: '/studio/agents',
  admin: '/admin/overview',
  audit: '/audit/logs',
}

const routes: RouteRecordRaw[] = [
  { path: '/login', name: 'login', component: () => import('@/views/LoginView.vue') },
  { path: '/', redirect: '/portal/workspace' },
  {
    path: '/portal',
    component: () => import('@/layouts/AppShell.vue'),
    meta: { view: 'portal' },
    children: [
      { path: '', redirect: '/portal/workspace' },
      { path: 'workspace', name: 'workspace', component: () => import('@/views/portal/WorkspaceView.vue'), meta: { view: 'portal', title: '智能问答工作台', icon: 'chat' } },
      { path: 'knowledge', name: 'knowledge', component: () => import('@/views/portal/KnowledgeView.vue'), meta: { view: 'portal', title: '知识库与文档', icon: 'book' } },
      { path: 'inbox', name: 'inbox', component: () => import('@/views/portal/InboxView.vue'), meta: { view: 'portal', title: '站内待办中心', icon: 'inbox' } },
      { path: 'market', name: 'market', component: () => import('@/views/portal/MarketView.vue'), meta: { view: 'portal', title: '内部能力市场', icon: 'store' } },
    ],
  },
  {
    path: '/studio',
    component: () => import('@/layouts/AppShell.vue'),
    meta: { view: 'studio' },
    children: [
      { path: '', redirect: '/studio/agents' },
      { path: 'agents', name: 'studio-agents', component: () => import('@/views/studio/AgentListView.vue'), meta: { view: 'studio', title: '智能体编排', icon: 'flow' } },
      { path: 'agents/:id', name: 'studio-editor', component: () => import('@/views/studio/AgentEditorView.vue'), meta: { view: 'studio', title: '智能体编排', icon: 'flow', hideNav: true } },
      { path: 'workflows/:id', name: 'studio-workflow', component: () => import('@/views/studio/WorkflowCanvasView.vue'), meta: { view: 'studio', title: '工作流画布', icon: 'flow', hideNav: true } },
      { path: 'tools', name: 'studio-tools', component: () => import('@/views/studio/ToolsView.vue'), meta: { view: 'studio', title: '工具链与测试台', icon: 'tools' } },
      { path: 'digital-employees', name: 'studio-de', component: () => import('@/views/studio/DigitalEmployeeView.vue'), meta: { view: 'studio', title: '数字员工', icon: 'bot' } },
      { path: 'requests', name: 'studio-requests', component: () => import('@/views/studio/RequestView.vue'), meta: { view: 'studio', title: '需求与反馈', icon: 'review' } },
    ],
  },
  {
    path: '/admin',
    component: () => import('@/layouts/AppShell.vue'),
    meta: { view: 'admin' },
    children: [
      { path: '', redirect: '/admin/overview' },
      { path: 'overview', name: 'admin-overview', component: () => import('@/views/admin/OverviewView.vue'), meta: { view: 'admin', title: '运营总览', icon: 'dashboard' } },
      { path: 'review', name: 'admin-review', component: () => import('@/views/admin/ReviewView.vue'), meta: { view: 'admin', title: '市场上架审批', icon: 'review' } },
      { path: 'users', name: 'admin-users', component: () => import('@/views/admin/UsersView.vue'), meta: { view: 'admin', title: '组织与账号', icon: 'users' } },
      { path: 'billing', name: 'admin-billing', component: () => import('@/views/admin/BillingView.vue'), meta: { view: 'admin', title: '成本与预算', icon: 'layers' } },
      { path: 'requests', name: 'admin-requests', component: () => import('@/views/admin/RequestAdminView.vue'), meta: { view: 'admin', title: '需求与反馈治理', icon: 'review' } },
      { path: 'airgap', name: 'admin-airgap', component: () => import('@/views/admin/AirgapView.vue'), meta: { view: 'admin', title: '涉密离线摆渡', icon: 'package' } },
      { path: 'audit', name: 'admin-audit', component: () => import('@/views/admin/AuditView.vue'), meta: { view: 'admin', title: '全链路审计', icon: 'shield' } },
    ],
  },
  {
    path: '/audit',
    component: () => import('@/layouts/AppShell.vue'),
    meta: { view: 'audit' },
    children: [
      { path: '', redirect: '/audit/logs' },
      { path: 'logs', name: 'audit-logs', component: () => import('@/views/admin/AuditView.vue'), meta: { view: 'audit', title: '合规审计日志', icon: 'shield', readonly: true } },
      { path: 'billing', name: 'audit-billing', component: () => import('@/views/admin/BillingView.vue'), meta: { view: 'audit', title: '成本与预算', icon: 'layers', readonly: true } },
      { path: 'requests', name: 'audit-requests', component: () => import('@/views/admin/RequestAdminView.vue'), meta: { view: 'audit', title: '需求与反馈治理', icon: 'review', readonly: true } },
    ],
  },
  { path: '/:pathMatch(.*)*', redirect: '/portal/workspace' },
]

const router = createRouter({
  history: createWebHistory(),
  routes,
})

router.beforeEach(async (to) => {
  const auth = useAuthStore()
  auth.restore()
  if (to.path === '/login') {
    if (auth.token) {
      const view = auth.views[0] || 'portal'
      return DEFAULT_PATH[view] || '/portal/workspace'
    }
    return true
  }
  if (!auth.token) return '/login'
  if (!auth.user) {
    try {
      await auth.fetchMe()
    } catch {
      auth.logout()
      return '/login'
    }
  }
  const view = (to.meta.view as string) || 'portal'
  if (auth.views.length && !auth.views.includes(view)) {
    return DEFAULT_PATH[auth.views[0]] || '/portal/workspace'
  }
  return true
})

export default router
