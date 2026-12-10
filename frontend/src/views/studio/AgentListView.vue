<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { api } from '@/api/http'
import type { AgentItem, AiDraft, KnowledgeBase, ToolItem } from '@/api/types'
import Icon from '@/components/Icon.vue'

const router = useRouter()
const route = useRoute()
const agents = ref<AgentItem[]>([])
const loading = ref(false)
const filter = ref('')

const typeOpen = ref(false)
const formOpen = ref(false)
const formTab = ref<'manual' | 'ai'>('manual')
const submitting = ref(false)
const aiLoading = ref(false)
const form = ref({ name: '', description: '', icon: 'bot' })
const aiBrief = ref('')

// AI 创建三步：输入需求 -> 可编辑草稿预览 -> 落库跳转
const aiStep = ref<'input' | 'preview'>('input')
const aiDraft = ref<AiDraft | null>(null)
const candidateKbs = ref<KnowledgeBase[]>([])
const candidateTools = ref<ToolItem[]>([])
const aiForm = ref({
  name: '',
  description: '',
  system_prompt: '',
  opening_statement: '',
  icon: 'bot',
  suggested_questions: [] as string[],
  kb_ids: [] as string[],
  tool_ids: [] as string[],
})

const AI_EXAMPLES = [
  '做一个报销合规检查助手，核对发票与差旅住宿标准',
  '做一个设备工艺查询助手，只查工艺知识库并给出来源',
]

const marketOpen = ref(false)
const marketAgent = ref<AgentItem | null>(null)
const marketForm = ref({ title: '', summary: '', visibility: 'subsidiary', version: '1.0.0' })

const ICON_CHOICES = [
  { name: 'bot', label: '助手' },
  { name: 'flow', label: '流程' },
  { name: 'book', label: '知识' },
  { name: 'spark', label: '灵感' },
  { name: 'chat', label: '对话' },
]

const filtered = computed(() =>
  agents.value.filter((a) => !filter.value || a.name.includes(filter.value)),
)

async function load() {
  loading.value = true
  try {
    agents.value = await api<AgentItem[]>('/api/v1/agents?scope=mine')
  } catch (e: any) {
    ElMessage.error(e.message || '加载失败')
  } finally {
    loading.value = false
  }
}

onMounted(() => {
  load()
  // 需求认领后跳转：预填标题与描述并直接打开创建弹窗
  if (route.query.draft_title) {
    form.value.name = String(route.query.draft_title).slice(0, 100)
    form.value.description = String(route.query.draft_desc || '').slice(0, 500)
    formOpen.value = true
  }
})

async function removeAgent(agent: AgentItem) {
  try {
    await ElMessageBox.confirm(
      `确定删除草稿「${agent.name}」吗？该操作会同时删除其版本记录，且不可恢复。`,
      '删除智能体',
      { type: 'warning', confirmButtonText: '删除', cancelButtonText: '取消' },
    )
  } catch {
    return
  }
  try {
    await api(`/api/v1/agents/${agent.id}`, { method: 'DELETE' })
    agents.value = agents.value.filter((a) => a.id !== agent.id)
    ElMessage.success('已删除')
  } catch (e: any) {
    ElMessage.error(e.message || '删除失败')
  }
}

function openForm() {
  typeOpen.value = false
  form.value = { name: '', description: '', icon: 'bot' }
  aiBrief.value = ''
  aiStep.value = 'input'
  aiDraft.value = null
  formTab.value = 'manual'
  formOpen.value = true
}

async function createManual() {
  if (!form.value.name.trim()) {
    ElMessage.warning('请输入智能体名称')
    return
  }
  submitting.value = true
  try {
    const agent = await api<AgentItem>('/api/v1/agents', {
      method: 'POST',
      body: JSON.stringify({
        name: form.value.name.trim(),
        description: form.value.description,
        icon: form.value.icon,
        agent_mode: 'autonomous',
      }),
    })
    ElMessage.success('创建成功，进入编排页')
    formOpen.value = false
    router.push(`/studio/agents/${agent.id}`)
  } catch (e: any) {
    ElMessage.error(e.message || '创建失败')
  } finally {
    submitting.value = false
  }
}

async function loadCandidates() {
  if (candidateKbs.value.length && candidateTools.value.length) return
  try {
    const [kbs, tools] = await Promise.all([
      api<KnowledgeBase[]>('/api/v1/kb/knowledge-bases'),
      api<ToolItem[]>('/api/v1/tools'),
    ])
    candidateKbs.value = kbs
    candidateTools.value = tools
  } catch (e: any) {
    ElMessage.error(e.message || '加载候选知识库/工具失败')
  }
}

async function generateAi() {
  if (aiBrief.value.trim().length < 2) {
    ElMessage.warning('请用一句话描述你想要的智能体')
    return
  }
  aiLoading.value = true
  try {
    const draft = await api<AiDraft>('/api/v1/agents/ai-draft', {
      method: 'POST',
      body: JSON.stringify({ requirement: aiBrief.value.trim() }),
    })
    aiDraft.value = draft
    const sq = [...(draft.suggested_questions || [])].slice(0, 3)
    while (sq.length < 3) sq.push('')
    aiForm.value = {
      name: draft.name || '',
      description: draft.description || '',
      system_prompt: draft.system_prompt || '',
      opening_statement: draft.opening_statement || '',
      icon: draft.icon || 'bot',
      suggested_questions: sq,
      kb_ids: [...(draft.recommended_kb_ids || [])],
      tool_ids: [...(draft.recommended_tool_ids || [])],
    }
    await loadCandidates()
    // 二次白名单：只保留候选中真实存在的 id
    aiForm.value.kb_ids = aiForm.value.kb_ids.filter((id) => candidateKbs.value.some((k) => k.id === id))
    aiForm.value.tool_ids = aiForm.value.tool_ids.filter((id) => candidateTools.value.some((t) => t.id === id))
    aiStep.value = 'preview'
    ElMessage.success(
      draft.source === 'llm' ? 'AI 已生成草稿，可微调后创建' : '已生成草稿（模型暂不可用，使用本地模板）',
    )
  } catch (e: any) {
    ElMessage.error(e.message || 'AI 创建失败')
  } finally {
    aiLoading.value = false
  }
}

function toggleAiKb(id: string) {
  const arr = aiForm.value.kb_ids
  aiForm.value.kb_ids = arr.includes(id) ? arr.filter((x) => x !== id) : [...arr, id]
}

function toggleAiTool(id: string) {
  const arr = aiForm.value.tool_ids
  aiForm.value.tool_ids = arr.includes(id) ? arr.filter((x) => x !== id) : [...arr, id]
}

async function confirmAiCreate() {
  if (!aiForm.value.name.trim()) {
    ElMessage.warning('请填写智能体名称')
    return
  }
  submitting.value = true
  try {
    const agent = await api<AgentItem>('/api/v1/agents', {
      method: 'POST',
      body: JSON.stringify({
        name: aiForm.value.name.trim(),
        description: aiForm.value.description,
        icon: aiForm.value.icon || 'bot',
        agent_mode: 'autonomous',
        system_prompt: aiForm.value.system_prompt,
        opening_statement: aiForm.value.opening_statement,
        kb_ids: aiForm.value.kb_ids,
        tool_ids: aiForm.value.tool_ids,
        suggested_questions: aiForm.value.suggested_questions.filter((q) => q.trim()),
      }),
    })
    ElMessage.success('已创建，进入编排页')
    formOpen.value = false
    router.push(`/studio/agents/${agent.id}`)
  } catch (e: any) {
    ElMessage.error(e.message || '创建失败')
  } finally {
    submitting.value = false
  }
}

async function publish(agent: AgentItem) {
  try {
    await api(`/api/v1/agents/${agent.id}/publish`, { method: 'POST' })
    ElMessage.success('已发布新版本')
    load()
  } catch (e: any) {
    ElMessage.error(e.message || '发布失败')
  }
}

function openMarket(agent: AgentItem) {
  marketAgent.value = agent
  marketForm.value = {
    title: agent.name,
    summary: agent.description || '',
    visibility: 'subsidiary',
    version: '1.0.0',
  }
  marketOpen.value = true
}

async function submitMarket() {
  if (!marketAgent.value) return
  try {
    const res = await api<any>('/api/v1/market/items', {
      method: 'POST',
      body: JSON.stringify({ item_type: 'app', ref_id: marketAgent.value.id, ...marketForm.value }),
    })
    ElMessage.success(`已提交上架申请（${res.review_level === 'three_tier' ? '三级评审' : '部门直批'}）`)
    marketOpen.value = false
  } catch (e: any) {
    ElMessage.error(e.message || '提交失败')
  }
}

function kbCount(agent: AgentItem) {
  if (agent.kb_ids?.length) return agent.kb_ids.length
  const ids = new Set<string>()
  for (const n of agent.dsl?.nodes || []) for (const k of n.config?.kb_ids || []) ids.add(k)
  for (const k of agent.dsl?.allowed_kb_ids || []) ids.add(k)
  return ids.size
}
</script>

<template>
  <div class="page">
    <div class="page-head">
      <div>
        <div class="page-title">智能体工作室</div>
        <div class="page-sub">当前空间智能体 · 自主规划 / 对话流 · 工作流可视化编排</div>
      </div>
      <div class="flex items-center gap-2">
        <div class="relative w-[220px]">
          <span class="absolute left-2.5 top-2.5 text-slate-400"><Icon name="search" :size="15" /></span>
          <input v-model="filter" class="input !pl-8" placeholder="搜索智能体" />
        </div>
        <button class="btn btn-primary" @click="typeOpen = true"><Icon name="plus" :size="15" /> 新建项目</button>
      </div>
    </div>

    <div v-loading="loading" class="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-4">
      <div
        v-for="a in filtered"
        :key="a.id"
        class="card p-5 flex flex-col hover:shadow-lg transition cursor-pointer"
        @click="router.push(`/studio/agents/${a.id}`)"
      >
        <div class="flex items-start justify-between">
          <div
            class="w-10 h-10 rounded-xl flex items-center justify-center text-white shadow-md"
            :class="a.agent_mode === 'chatflow' ? 'bg-gradient-to-br from-emerald-500 to-teal-500 shadow-emerald-200' : 'bg-gradient-to-br from-indigo-500 to-violet-500 shadow-indigo-200'"
          >
            <Icon :name="a.icon || (a.agent_mode === 'chatflow' ? 'flow' : 'bot')" :size="18" />
          </div>
          <span class="tag" :class="a.status === 'published' ? 'tag-ok' : 'tag-warn'">
            {{ a.status === 'published' ? '已发布' : '草稿' }}
          </span>
        </div>
        <div class="text-[14px] font-semibold text-ink mt-3">{{ a.name }}</div>
        <div class="text-[11.5px] text-ink-3 mt-1.5 leading-5 line-clamp-2 flex-1">
          {{ a.description || '暂无描述' }}
        </div>
        <div class="flex items-center gap-3 mt-3 text-[10.5px] text-ink-3">
          <span class="tag" :class="a.agent_mode === 'chatflow' ? 'tag-ok' : 'tag-primary'">
            {{ a.agent_mode === 'chatflow' ? '对话流模式' : '自主规划模式' }}
          </span>
          <span class="inline-flex items-center gap-1"><Icon name="book" :size="11" /> {{ kbCount(a) }} 库</span>
          <span class="inline-flex items-center gap-1"><Icon name="layers" :size="11" /> v{{ a.version }}</span>
        </div>
        <div class="flex items-center gap-2 mt-4" @click.stop>
          <button class="btn btn-sm flex-1" @click="router.push(`/studio/agents/${a.id}`)">
            <Icon name="flow" :size="13" /> 编排
          </button>
          <button class="btn btn-sm" :disabled="a.status === 'published'" @click="publish(a)">
            <Icon name="play" :size="12" /> 发布
          </button>
          <button class="btn btn-sm btn-soft" @click="openMarket(a)"><Icon name="store" :size="13" /> 上架</button>
          <button
            v-if="a.status !== 'published'"
            class="btn btn-sm btn-ghost !px-2 text-danger"
            title="删除草稿"
            @click="removeAgent(a)"
          >
            <Icon name="trash" :size="13" />
          </button>
        </div>
      </div>
      <div v-if="!loading && !filtered.length" class="card empty col-span-full">
        还没有智能体，点击右上角「新建项目」开始
      </div>
    </div>

    <!-- 第一步：选择项目类型 -->
    <el-dialog v-model="typeOpen" title="新建项目" width="560px">
      <div class="grid grid-cols-2 gap-3">
        <button
          class="rounded-xl border border-line p-4 text-left transition hover:border-indigo-300 hover:bg-indigo-50/40"
          @click="openForm"
        >
          <div class="w-9 h-9 rounded-lg bg-gradient-to-br from-indigo-500 to-violet-500 text-white flex items-center justify-center">
            <Icon name="bot" :size="17" />
          </div>
          <div class="text-[13px] font-semibold text-ink mt-3">创建智能体</div>
          <div class="text-[11px] text-ink-3 mt-1 leading-5">
            自主规划或绑定对话流，配置人设、模型、知识库与开场白
          </div>
        </button>
        <div class="rounded-xl border border-dashed border-line p-4 opacity-60">
          <div class="w-9 h-9 rounded-lg bg-slate-200 text-slate-500 flex items-center justify-center">
            <Icon name="layers" :size="17" />
          </div>
          <div class="text-[13px] font-semibold text-ink mt-3">更多项目类型</div>
          <div class="text-[11px] text-ink-3 mt-1 leading-5">知识库项目、插件项目即将开放</div>
        </div>
      </div>
    </el-dialog>

    <!-- 第二步：创建智能体表单 -->
    <el-dialog
      v-model="formOpen"
      title="创建智能体"
      :width="formTab === 'ai' && aiStep === 'preview' ? '780px' : '560px'"
    >
      <div class="flex items-center gap-1 p-1 rounded-lg bg-surface-2 mb-4">
        <button
          class="flex-1 py-1.5 rounded-md text-[12px] font-medium transition"
          :class="formTab === 'manual' ? 'bg-white text-primary shadow-sm' : 'text-ink-3'"
          @click="formTab = 'manual'"
        >
          自主创建
        </button>
        <button
          class="flex-1 py-1.5 rounded-md text-[12px] font-medium transition"
          :class="formTab === 'ai' ? 'bg-white text-primary shadow-sm' : 'text-ink-3'"
          @click="formTab = 'ai'"
        >
          AI 创建
        </button>
      </div>

      <div v-if="formTab === 'manual'" class="space-y-4">
        <div>
          <label class="field-label">名称</label>
          <input v-model="form.name" class="input" placeholder="如：设备故障诊断助手" />
        </div>
        <div>
          <label class="field-label">功能介绍</label>
          <textarea
            v-model="form.description"
            class="textarea"
            rows="3"
            placeholder="说明职责、适用场景与数据范围"
          ></textarea>
        </div>
        <div>
          <label class="field-label">图标</label>
          <div class="flex items-center gap-2">
            <button
              v-for="ic in ICON_CHOICES"
              :key="ic.name"
              class="w-9 h-9 rounded-lg border flex items-center justify-center transition"
              :class="form.icon === ic.name ? 'border-indigo-400 bg-indigo-50 text-primary' : 'border-line text-ink-3 hover:border-indigo-200'"
              :title="ic.label"
              @click="form.icon = ic.name"
            >
              <Icon :name="ic.name" :size="16" />
            </button>
          </div>
        </div>
      </div>

      <div v-else-if="aiStep === 'input'" class="space-y-4">
        <div>
          <label class="field-label">用一句话描述你的智能体</label>
          <textarea
            v-model="aiBrief"
            class="textarea"
            rows="5"
            placeholder="例如：帮我做一个根据设备型号和故障现象给出维修建议的助手，只能查工艺知识库并标注来源"
          ></textarea>
        </div>
        <div class="flex flex-wrap gap-2">
          <button
            v-for="ex in AI_EXAMPLES"
            :key="ex"
            class="text-[11.5px] px-3 py-1.5 rounded-full border border-line bg-white hover:border-indigo-300 hover:text-primary transition"
            @click="aiBrief = ex"
          >
            {{ ex }}
          </button>
        </div>
        <div class="rounded-lg bg-indigo-50/60 border border-indigo-100 p-2.5 text-[11px] text-indigo-700 leading-5">
          AI 只会在你有权访问的知识库/工具中挑选匹配项，生成名称、人设、开场白与 3 条推荐问题；创建后可继续微调。
        </div>
      </div>

      <div v-else class="space-y-4 max-h-[62vh] overflow-y-auto pr-1">
        <div class="flex items-center gap-2 flex-wrap">
          <span class="tag tag-primary">AI 草稿（可编辑）</span>
          <span v-if="aiDraft?.source === 'template'" class="tag tag-warn">模型暂不可用 · 本地模板</span>
          <span v-else class="tag tag-ok">已生成</span>
        </div>
        <div class="grid grid-cols-2 gap-3">
          <div>
            <label class="field-label">名称</label>
            <input v-model="aiForm.name" class="input" maxlength="30" placeholder="智能体名称" />
          </div>
          <div>
            <label class="field-label">图标</label>
            <div class="flex items-center gap-2">
              <button
                v-for="ic in ICON_CHOICES"
                :key="ic.name"
                class="w-9 h-9 rounded-lg border flex items-center justify-center transition"
                :class="aiForm.icon === ic.name ? 'border-indigo-400 bg-indigo-50 text-primary' : 'border-line text-ink-3 hover:border-indigo-200'"
                :title="ic.label"
                @click="aiForm.icon = ic.name"
              >
                <Icon :name="ic.name" :size="16" />
              </button>
            </div>
          </div>
        </div>
        <div>
          <label class="field-label">简介</label>
          <textarea v-model="aiForm.description" class="textarea" rows="2" maxlength="200" placeholder="一句话说明职责与数据范围"></textarea>
        </div>
        <div>
          <label class="field-label">人设与回复逻辑</label>
          <textarea v-model="aiForm.system_prompt" class="textarea" rows="7" placeholder="# 角色 …（仅依据检索内容作答，无命中严格拒答）"></textarea>
        </div>
        <div>
          <label class="field-label">开场白</label>
          <textarea v-model="aiForm.opening_statement" class="textarea" rows="2" placeholder="用户进入对话时展示的第一句话"></textarea>
        </div>
        <div>
          <label class="field-label">推荐问题（3 条）</label>
          <div class="space-y-2">
            <input
              v-for="(_, qi) in [0, 1, 2]"
              :key="qi"
              v-model="aiForm.suggested_questions[qi]"
              class="input !h-9"
              :placeholder="`推荐问题 ${qi + 1}`"
            />
          </div>
        </div>
        <div>
          <label class="field-label">匹配知识库（已自动勾选，可调整）</label>
          <div class="rounded-lg border border-line divide-y divide-line max-h-[150px] overflow-y-auto">
            <button
              v-for="kb in candidateKbs"
              :key="kb.id"
              class="w-full flex items-center gap-2 px-3 py-2 text-left text-[12px] hover:bg-surface-2 transition"
              @click="toggleAiKb(kb.id)"
            >
              <span
                class="w-4 h-4 rounded border flex items-center justify-center flex-none"
                :class="aiForm.kb_ids.includes(kb.id) ? 'bg-primary border-primary text-white' : 'border-line text-transparent'"
              >
                <Icon name="check" :size="11" />
              </span>
              <span class="text-ink truncate">{{ kb.name }}</span>
              <span class="tag tag-info ml-auto flex-none">{{ kb.classification }}</span>
            </button>
            <div v-if="!candidateKbs.length" class="px-3 py-3 text-[11.5px] text-ink-3">暂无可用知识库</div>
          </div>
        </div>
        <div>
          <label class="field-label">匹配工具（已自动勾选，可调整）</label>
          <div class="rounded-lg border border-line divide-y divide-line max-h-[150px] overflow-y-auto">
            <button
              v-for="tool in candidateTools"
              :key="tool.id"
              class="w-full flex items-center gap-2 px-3 py-2 text-left text-[12px] hover:bg-surface-2 transition"
              @click="toggleAiTool(tool.id)"
            >
              <span
                class="w-4 h-4 rounded border flex items-center justify-center flex-none"
                :class="aiForm.tool_ids.includes(tool.id) ? 'bg-primary border-primary text-white' : 'border-line text-transparent'"
              >
                <Icon name="check" :size="11" />
              </span>
              <span class="text-ink truncate">{{ tool.name }}</span>
              <span class="tag tag-info ml-auto flex-none">{{ tool.domain }}</span>
            </button>
            <div v-if="!candidateTools.length" class="px-3 py-3 text-[11.5px] text-ink-3">暂无可用工具</div>
          </div>
        </div>
      </div>

      <template #footer>
        <button class="btn" @click="formOpen = false">取消</button>
        <template v-if="formTab === 'manual'">
          <button class="btn btn-primary" :disabled="submitting" @click="createManual">
            {{ submitting ? '创建中…' : '创建并进入编排' }}
          </button>
        </template>
        <template v-else-if="aiStep === 'input'">
          <button class="btn btn-primary" :disabled="aiLoading" @click="generateAi">
            {{ aiLoading ? 'AI 生成中…' : '✨ AI 生成草稿' }}
          </button>
        </template>
        <template v-else>
          <button class="btn" :disabled="aiLoading || submitting" @click="generateAi">
            {{ aiLoading ? '重新生成中…' : '重新生成' }}
          </button>
          <button class="btn btn-primary" :disabled="submitting" @click="confirmAiCreate">
            {{ submitting ? '创建中…' : '确认创建并进入编排' }}
          </button>
        </template>
      </template>
    </el-dialog>

    <el-dialog v-model="marketOpen" title="提交上架申请" width="480px">
      <div class="space-y-3">
        <div>
          <label class="field-label">标题</label>
          <input v-model="marketForm.title" class="input" />
        </div>
        <div>
          <label class="field-label">简介</label>
          <textarea v-model="marketForm.summary" class="textarea" rows="3"></textarea>
        </div>
        <div class="grid grid-cols-2 gap-3">
          <div>
            <label class="field-label">可见范围</label>
            <select v-model="marketForm.visibility" class="input">
              <option value="dept">本部门</option>
              <option value="subsidiary">本子公司</option>
              <option value="group">集团可见</option>
            </select>
          </div>
          <div>
            <label class="field-label">版本</label>
            <input v-model="marketForm.version" class="input" />
          </div>
        </div>
        <div class="rounded-lg bg-amber-50 border border-amber-200 p-2.5 text-[11px] text-amber-800 leading-5">
          跨部门可见、挂载内部工具 / 机密知识库或含自定义代码节点时，系统自动路由至三级串行评审。
        </div>
      </div>
      <template #footer>
        <button class="btn" @click="marketOpen = false">取消</button>
        <button class="btn btn-primary" @click="submitMarket">提交申请</button>
      </template>
    </el-dialog>
  </div>
</template>
