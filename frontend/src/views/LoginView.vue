<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { useAuthStore } from '@/stores/auth'
import { api } from '@/api/http'
import { DEFAULT_PATH } from '@/router'
import Icon from '@/components/Icon.vue'

const auth = useAuthStore()
const router = useRouter()
const username = ref('dev_suba')
const password = ref('Dev@123')
const seeding = ref(false)
const demoEnabled = ref(true)
const mockAdapters = ref(false)

interface SeedAccount {
  username: string
  password: string
  name: string
  role: string
  label: string
}
const accounts = ref<SeedAccount[]>([
  { username: 'admin_hq', password: 'Admin@123', name: '张总', role: 'platform_admin', label: '总部全局管理员' },
  { username: 'dev_suba', password: 'Dev@123', name: '李工', role: 'developer', label: '子公司A 机密研发' },
  { username: 'fin_subb', password: 'Fin@123', name: '王财务', role: 'user', label: '子公司B 内部财务' },
  { username: 'auditor_hq', password: 'Audit@123', name: '赵审计', role: 'auditor', label: '集团审计员（只读）' },
])

onMounted(async () => {
  try {
    const caps = await api<{ demo_switch_enabled: boolean; mock_adapters: boolean }>(
      '/api/v1/auth/capabilities',
    )
    demoEnabled.value = !!caps.demo_switch_enabled
    mockAdapters.value = !!caps.mock_adapters
  } catch {
    /* 能力探测失败时保持默认展示，点击后按后端返回提示 */
  }
  if (!demoEnabled.value) return
  try {
    const data = await api<SeedAccount[]>('/api/v1/auth/seed-accounts')
    if (data?.length) accounts.value = data
  } catch {
    /* ignore */
  }
})

function go() {
  const view = auth.views[0] || 'portal'
  router.push(DEFAULT_PATH[view] || '/portal/workspace')
}

async function submit() {
  if (!username.value || !password.value) {
    ElMessage.warning('请输入账号与密码')
    return
  }
  try {
    await auth.login(username.value, password.value)
    ElMessage.success(`欢迎回来，${auth.user?.name}`)
    go()
  } catch (e: any) {
    ElMessage.error(e.message || '登录失败')
  }
}

async function quick(account: SeedAccount) {
  seeding.value = true
  try {
    await auth.switchMock(account.username)
    ElMessage.success(`已切换到 ${account.label}`)
    go()
  } catch (e: any) {
    ElMessage.error(e.message || '切换失败')
    username.value = account.username
    password.value = account.password
  } finally {
    seeding.value = false
  }
}
</script>

<template>
  <div class="min-h-screen grid grid-cols-1 lg:grid-cols-[1.1fr_0.9fr] bg-[#0b1120]">
    <section class="relative hidden lg:flex flex-col justify-between p-12 overflow-hidden">
      <div class="absolute -top-24 -left-24 w-[420px] h-[420px] rounded-full bg-indigo-600/20 blur-3xl"></div>
      <div class="absolute bottom-0 right-0 w-[380px] h-[380px] rounded-full bg-violet-600/10 blur-3xl"></div>

      <div class="relative">
        <div class="flex items-center gap-3">
          <div class="w-11 h-11 rounded-xl bg-gradient-to-br from-indigo-500 to-violet-500 flex items-center justify-center text-white font-bold text-lg shadow-xl shadow-indigo-900/50">灵</div>
          <div>
            <div class="text-white text-[20px] font-bold">智域灵枢</div>
            <div class="text-[11px] text-slate-400 tracking-[0.2em]">LINGSHU HUB · v3.1</div>
          </div>
        </div>

        <h1 class="text-white text-[38px] font-bold leading-[1.2] mt-14 max-w-[560px]">
          企业私域智能体中枢<br />
          <span class="text-transparent bg-clip-text bg-gradient-to-r from-indigo-300 to-violet-300">有权限 · 有溯源 · 可编排</span>
        </h1>
        <p class="text-slate-400 text-[14px] leading-7 mt-5 max-w-[520px]">
          统一管理集团与 12 家子公司的知识库与图纸资料，实现跨子公司零越权查询、防幻觉拒答、原文水印溯源，
          并以类 Coze 的画布编排让智能体真正跑起来。
        </p>

        <div class="grid grid-cols-2 gap-3 mt-10 max-w-[520px]">
          <div class="rounded-xl border border-white/10 bg-white/[0.04] p-4">
            <div class="text-indigo-300"><Icon name="flow" :size="18" /></div>
            <div class="text-white text-[13px] font-semibold mt-2">双引擎编排</div>
            <div class="text-slate-400 text-[11px] mt-1">LangGraph Workflow + DeepAgent 自主规划</div>
          </div>
          <div class="rounded-xl border border-white/10 bg-white/[0.04] p-4">
            <div class="text-emerald-300"><Icon name="shield" :size="18" /></div>
            <div class="text-white text-[13px] font-semibold mt-2">Fail-Closed 网关</div>
            <div class="text-slate-400 text-[11px] mt-1">敏感请求锁死本地，绝不降级云端</div>
          </div>
          <div class="rounded-xl border border-white/10 bg-white/[0.04] p-4">
            <div class="text-amber-300"><Icon name="book" :size="18" /></div>
            <div class="text-white text-[13px] font-semibold mt-2">权限前置检索</div>
            <div class="text-slate-400 text-[11px] mt-1">SQL 级子公司 / 部门 / 密级过滤</div>
          </div>
          <div class="rounded-xl border border-white/10 bg-white/[0.04] p-4">
            <div class="text-violet-300"><Icon name="bot" :size="18" /></div>
            <div class="text-white text-[13px] font-semibold mt-2">断点人工接管</div>
            <div class="text-slate-400 text-[11px] mt-1">PostgresSaver 挂起 / 站内审批续跑</div>
          </div>
        </div>
      </div>

      <div class="relative text-[11px] text-slate-500">
        模块化单体 · Vue 3 + FastAPI + PostgreSQL 16 + pgvector · 无外部 IM 强绑定
      </div>
    </section>

    <section class="bg-canvas flex items-center justify-center p-6 lg:p-10">
      <div class="w-full max-w-[430px]">
        <div class="lg:hidden flex items-center gap-3 mb-8">
          <div class="w-10 h-10 rounded-xl bg-gradient-to-br from-indigo-500 to-violet-500 flex items-center justify-center text-white font-bold">灵</div>
          <div class="text-ink text-[18px] font-bold">智域灵枢</div>
        </div>

        <div class="card card-pad !p-7">
          <div class="text-[19px] font-bold text-ink">登录企业门户</div>
          <div class="text-[12px] text-ink-3 mt-1">独立账号密码 + JWT · 停用即时吊销</div>

          <div class="mt-6 space-y-4">
            <div>
              <label class="field-label">登录账号</label>
              <input v-model="username" class="input" placeholder="请输入账号" @keyup.enter="submit" />
            </div>
            <div>
              <label class="field-label">密码</label>
              <input v-model="password" type="password" class="input" placeholder="请输入密码" @keyup.enter="submit" />
            </div>
            <button class="btn btn-primary w-full !h-10" :disabled="auth.loading" @click="submit">
              <Icon name="arrow" :size="16" />
              {{ auth.loading ? '登录中…' : '登录' }}
            </button>
          </div>

          <div class="divider"></div>

          <template v-if="demoEnabled">
            <div class="flex items-center justify-between mb-3">
              <div class="text-[12px] font-medium text-ink-2">一键切换演示角色</div>
              <span class="tag tag-info">{{ mockAdapters ? 'USE_MOCK_ADAPTERS' : 'DEMO_SWITCH_ENABLED' }}</span>
            </div>
            <div class="grid grid-cols-2 gap-2.5">
              <button
                v-for="a in accounts"
                :key="a.username"
                class="text-left rounded-xl border border-line bg-surface-2 hover:border-indigo-300 hover:bg-indigo-50/40 transition p-3"
                :disabled="seeding"
                @click="quick(a)"
              >
                <div class="flex items-center justify-between">
                  <span class="text-[12px] font-semibold text-ink">{{ a.name }}</span>
                  <span class="tag" :class="a.role === 'platform_admin' ? 'tag-primary' : a.role === 'auditor' ? 'tag-warn' : a.role === 'developer' ? 'tag-info' : 'tag-ok'">
                    {{ a.role }}
                  </span>
                </div>
                <div class="text-[10px] text-ink-3 mt-1 leading-4">{{ a.label }}</div>
              </button>
            </div>
          </template>
          <div v-else class="rounded-xl border border-line bg-surface-2 px-3 py-3 text-[11px] text-ink-3 leading-5">
            当前环境已关闭演示角色切换，请使用账号密码登录；如需一键切换，请在 .env 设置
            <span class="mono text-ink-2">DEMO_SWITCH_ENABLED=true</span> 并重启后端。
          </div>

          <div class="mt-5 rounded-lg bg-surface-3 px-3 py-2.5 text-[11px] text-ink-3 leading-5">
            默认密码：Admin@123 / Dev@123 / Fin@123 / Audit@123。审计员视角全站只读，后端写接口统一 403。
          </div>
        </div>

        <div class="text-center text-[11px] text-slate-400 mt-5">
          智域灵枢 · 企业私域智能体中枢平台 © 2026
        </div>
      </div>
    </section>
  </div>
</template>
