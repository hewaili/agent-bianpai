<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { api } from '@/api/http'
import { useAuthStore } from '@/stores/auth'
import Icon from '@/components/Icon.vue'

const auth = useAuthStore()
const users = ref<any[]>([])
const orgs = ref<any[]>([])
const loading = ref(false)
const search = ref('')

// 写操作仅管理员可见（auditor 只读）
const isAdmin = computed(() => auth.user?.role === 'platform_admin')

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

const roleOptions = Object.entries(roleLabel).map(([value, label]) => ({ value, label }))
const clearanceOptions = ['public', 'internal', 'confidential'].map((v) => ({ value: v, label: v }))

// —— 新增员工 ——
const createOpen = ref(false)
const creating = ref(false)
const createForm = ref({
  employee_no: '',
  name: '',
  email: '',
  subsidiary_id: '',
  dept_id: '',
  role: 'user',
  clearance_level: 'internal',
  password: '',
})
const subsidiaryOptions = computed(() => orgs.value.filter((o) => o.org_type === 'subsidiary' || o.org_type === 'hq'))
const deptOptions = computed(() => {
  const sub = createForm.value.subsidiary_id
  return orgs.value.filter((o) => o.org_type === 'dept' && (sub ? o.subsidiary_id === sub : true))
})
const editDeptOptions = computed(() => {
  const sub = editForm.value.subsidiary_id
  return orgs.value.filter((o) => o.org_type === 'dept' && (sub ? o.subsidiary_id === sub : true))
})

function genPassword() {
  const chars = 'abcdefghjkmnpqrstuvwxyzABCDEFGHJKMNPQRSTUVWXYZ23456789'
  let pwd = ''
  for (let i = 0; i < 12; i++) pwd += chars[Math.floor(Math.random() * chars.length)]
  createForm.value.password = pwd + 'A1'
}

async function loadOrgs() {
  try {
    orgs.value = await api<any[]>('/api/v1/orgs')
  } catch {
    orgs.value = []
  }
}

async function load() {
  loading.value = true
  try {
    users.value = await api<any[]>('/api/v1/admin/users')
    if (!orgs.value.length) await loadOrgs()
  } catch (e: any) {
    ElMessage.error(e.message || '加载失败')
  } finally {
    loading.value = false
  }
}

onMounted(load)

async function create() {
  const f = createForm.value
  if (!f.employee_no.trim() || !f.name.trim() || !f.password) {
    ElMessage.warning('请填写工号、姓名与初始密码')
    return
  }
  creating.value = true
  try {
    await api('/api/v1/admin/users', {
      method: 'POST',
      body: JSON.stringify({
        employee_no: f.employee_no.trim(),
        name: f.name.trim(),
        email: f.email.trim() || null,
        subsidiary_id: f.subsidiary_id || null,
        dept_id: f.dept_id || null,
        role: f.role,
        clearance_level: f.clearance_level,
        password: f.password,
      }),
    })
    ElMessage.success(`员工 ${f.name} 已创建（登录账号：${f.employee_no}）`)
    createOpen.value = false
    createForm.value = { employee_no: '', name: '', email: '', subsidiary_id: '', dept_id: '', role: 'user', clearance_level: 'internal', password: '' }
    load()
  } catch (e: any) {
    ElMessage.error(e.message || '创建失败')
  } finally {
    creating.value = false
  }
}

// —— 编辑用户 ——
const editOpen = ref(false)
const editing = ref(false)
const editForm = ref({
  id: '',
  name: '',
  email: '',
  subsidiary_id: '',
  dept_id: '',
  role: '',
  clearance_level: '',
})

function openEdit(u: any) {
  editForm.value = {
    id: u.id,
    name: u.name,
    email: u.email || '',
    subsidiary_id: u.subsidiary_id || '',
    dept_id: u.dept_id || '',
    role: u.role,
    clearance_level: u.clearance_level,
  }
  editOpen.value = true
}

async function saveEdit() {
  const f = editForm.value
  if (!f.name.trim()) {
    ElMessage.warning('姓名不能为空')
    return
  }
  editing.value = true
  try {
    const res = await api<any>(`/api/v1/admin/users/${f.id}`, {
      method: 'PATCH',
      body: JSON.stringify({
        name: f.name.trim(),
        email: f.email.trim() || null,
        subsidiary_id: f.subsidiary_id || null,
        dept_id: f.dept_id || null,
        role: f.role,
        clearance_level: f.clearance_level,
      }),
    })
    ElMessage.success(res.sensitive_changed ? '已更新，该用户旧登录态已即时吊销' : '已更新')
    editOpen.value = false
    load()
  } catch (e: any) {
    ElMessage.error(e.message || '保存失败')
  } finally {
    editing.value = false
  }
}

// —— 重置密码 ——
const resetOpen = ref(false)
const resetting = ref(false)
const resetTarget = ref<any>(null)
const resetPwd = ref('')

function openReset(u: any) {
  resetTarget.value = u
  resetPwd.value = ''
  resetOpen.value = true
}

async function doReset() {
  if (!resetPwd.value) {
    ElMessage.warning('请输入新密码（至少 8 位且含字母与数字）')
    return
  }
  resetting.value = true
  try {
    await api(`/api/v1/admin/users/${resetTarget.value.id}/reset-password`, {
      method: 'POST',
      body: JSON.stringify({ new_password: resetPwd.value }),
    })
    ElMessage.success(`已重置 ${resetTarget.value.name} 的密码，其旧凭证已全部吊销`)
    resetOpen.value = false
    load()
  } catch (e: any) {
    ElMessage.error(e.message || '重置失败')
  } finally {
    resetting.value = false
  }
}

async function toggle(u: any) {
  if (u.id === auth.user?.id) {
    ElMessage.warning('不能停用当前登录账号')
    return
  }
  const action = u.is_active ? 'disable' : 'enable'
  try {
    await ElMessageBox.confirm(
      u.is_active
        ? `停用 ${u.name}（${u.employee_no}）后其登录将立即失效，确认？`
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
        <div class="page-sub">集团总部 → 子公司 → 部门三级隔离 · 停用即时失效登录态</div>
      </div>
      <div class="flex items-center gap-2">
        <div class="relative w-[220px]">
          <span class="absolute left-2.5 top-2.5 text-slate-400"><Icon name="search" :size="15" /></span>
          <input v-model="search" class="input !pl-8" placeholder="搜索姓名 / 账号 / 工号" />
        </div>
        <button class="btn" @click="load"><Icon name="refresh" :size="15" /> 刷新</button>
        <button v-if="isAdmin" class="btn btn-primary" @click="createOpen = true"><Icon name="plus" :size="15" /> 新增员工</button>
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
          <div class="text-right space-x-1" v-if="isAdmin">
            <button class="btn btn-sm" @click="openEdit(u)">编辑</button>
            <button class="btn btn-sm" @click="openReset(u)">重置密码</button>
            <button class="btn btn-sm" :class="u.is_active ? 'btn-danger' : 'btn-primary'" :disabled="u.id === auth.user?.id" @click="toggle(u)">
              {{ u.is_active ? '停用' : '启用' }}
            </button>
          </div>
          <div v-else class="text-right text-[10px] text-ink-3">只读视角</div>
        </div>
        <div v-if="!filtered.length" class="empty">暂无用户</div>
      </div>
    </div>

    <el-dialog v-model="createOpen" title="新增员工账号" width="560px">
      <div class="space-y-3">
        <div class="grid grid-cols-2 gap-3">
          <div>
            <label class="field-label">工号（登录账号）</label>
            <input v-model="createForm.employee_no" class="input" placeholder="如 HC-08601" />
          </div>
          <div>
            <label class="field-label">姓名</label>
            <input v-model="createForm.name" class="input" />
          </div>
        </div>
        <div>
          <label class="field-label">邮箱（选填，全局唯一）</label>
          <input v-model="createForm.email" class="input" placeholder="name@huachen.com" />
        </div>
        <div class="grid grid-cols-2 gap-3">
          <div>
            <label class="field-label">所属子公司</label>
            <select v-model="createForm.subsidiary_id" class="input" @change="createForm.dept_id = ''">
              <option value="">集团总部</option>
              <option v-for="o in subsidiaryOptions" :key="o.id" :value="o.id">{{ o.name }}</option>
            </select>
          </div>
          <div>
            <label class="field-label">部门（随公司联动）</label>
            <select v-model="createForm.dept_id" class="input">
              <option value="">未指定</option>
              <option v-for="o in deptOptions" :key="o.id" :value="o.id">{{ o.name }}</option>
            </select>
          </div>
        </div>
        <div class="grid grid-cols-2 gap-3">
          <div>
            <label class="field-label">角色</label>
            <select v-model="createForm.role" class="input">
              <option v-for="r in roleOptions" :key="r.value" :value="r.value">{{ r.label }}</option>
            </select>
          </div>
          <div>
            <label class="field-label">可访问密级</label>
            <select v-model="createForm.clearance_level" class="input">
              <option v-for="c in clearanceOptions" :key="c.value" :value="c.value">{{ c.value }}</option>
            </select>
          </div>
        </div>
        <div>
          <label class="field-label">初始密码（至少 8 位且含字母与数字）</label>
          <div class="flex items-center gap-2">
            <input v-model="createForm.password" class="input mono" placeholder="建议点击生成随机密码" />
            <button class="btn btn-sm whitespace-nowrap" @click="genPassword">生成随机密码</button>
          </div>
        </div>
      </div>
      <template #footer>
        <button class="btn" @click="createOpen = false">取消</button>
        <button class="btn btn-primary" :disabled="creating" @click="create">{{ creating ? '创建中…' : '创建账号' }}</button>
      </template>
    </el-dialog>

    <el-dialog v-model="editOpen" title="编辑员工信息" width="560px">
      <div class="space-y-3">
        <div>
          <label class="field-label">姓名</label>
          <input v-model="editForm.name" class="input" />
        </div>
        <div>
          <label class="field-label">邮箱</label>
          <input v-model="editForm.email" class="input" />
        </div>
        <div class="grid grid-cols-2 gap-3">
          <div>
            <label class="field-label">所属子公司</label>
            <select v-model="editForm.subsidiary_id" class="input" @change="editForm.dept_id = ''">
              <option value="">集团总部</option>
              <option v-for="o in subsidiaryOptions" :key="o.id" :value="o.id">{{ o.name }}</option>
            </select>
          </div>
          <div>
            <label class="field-label">部门</label>
            <select v-model="editForm.dept_id" class="input">
              <option value="">未指定</option>
              <option v-for="o in editDeptOptions" :key="o.id" :value="o.id">{{ o.name }}</option>
            </select>
          </div>
        </div>
        <div class="grid grid-cols-2 gap-3">
          <div>
            <label class="field-label">角色</label>
            <select v-model="editForm.role" class="input">
              <option v-for="r in roleOptions" :key="r.value" :value="r.value">{{ r.label }}</option>
            </select>
          </div>
          <div>
            <label class="field-label">可访问密级</label>
            <select v-model="editForm.clearance_level" class="input">
              <option v-for="c in clearanceOptions" :key="c.value" :value="c.value">{{ c.value }}</option>
            </select>
          </div>
        </div>
        <div class="rounded-lg bg-amber-50 border border-amber-200 p-2.5 text-[11px] text-amber-800 leading-5">
          修改所属公司 / 部门 / 角色 / 密级后，该用户当前登录态将立即失效，需重新登录。
        </div>
      </div>
      <template #footer>
        <button class="btn" @click="editOpen = false">取消</button>
        <button class="btn btn-primary" :disabled="editing" @click="saveEdit">{{ editing ? '保存中…' : '保存' }}</button>
      </template>
    </el-dialog>

    <el-dialog v-model="resetOpen" :title="`重置密码：${resetTarget?.name || ''}`" width="440px">
      <div class="space-y-3">
        <div class="text-[11.5px] text-ink-2">
          为 <span class="font-semibold">{{ resetTarget?.name }}（{{ resetTarget?.employee_no }}）</span> 设置新密码。
        </div>
        <div>
          <label class="field-label">新密码（至少 8 位且含字母与数字）</label>
          <input v-model="resetPwd" class="input mono" placeholder="重置后该用户所有旧凭证立即失效" />
        </div>
      </div>
      <template #footer>
        <button class="btn" @click="resetOpen = false">取消</button>
        <button class="btn btn-primary" :disabled="resetting" @click="doReset">{{ resetting ? '重置中…' : '确认重置' }}</button>
      </template>
    </el-dialog>
  </div>
</template>
