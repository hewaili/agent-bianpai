import { nodeMeta } from '@/constants/nodes'

export type VarType = 'string' | 'number' | 'boolean' | 'object' | 'array' | 'file'

/** 变量取值：引用上游节点输出 / 手动固定值 */
export interface VariableValue {
  value_type: 'ref' | 'literal'
  ref_node_id?: string
  ref_field?: string
  value?: string
}

export interface OutputVar {
  name: string
  type: VarType
  children?: OutputVar[]
}

export interface VariableSource {
  id: string
  label: string
  icon: string
  color: string
  outputs: OutputVar[]
}

export const SYSTEM_VARS: OutputVar[] = [
  { name: 'user_name', type: 'string' },
  { name: 'employee_no', type: 'string' },
  { name: 'subsidiary_id', type: 'string' },
  { name: 'dept_id', type: 'string' },
  { name: 'clearance_level', type: 'string' },
]

export function typeLabel(type: VarType | string): string {
  const map: Record<string, string> = {
    string: 'String',
    number: 'Number',
    boolean: 'Boolean',
    object: 'Object',
    array: 'Array<Object>',
    file: 'File',
  }
  return map[type] || String(type)
}

function normalizeOutputs(raw: any, fallbackName: string, fallbackType: VarType): OutputVar[] {
  if (Array.isArray(raw) && raw.length) {
    return raw
      .filter((o: any) => o && o.name)
      .map((o: any) => ({ name: o.name, type: (o.type || 'string') as VarType }))
  }
  return [{ name: fallbackName, type: fallbackType }]
}

/** 节点对下游暴露的输出变量（供级联选择器展示） */
export function nodeOutputs(node: any): OutputVar[] {
  const type = node?.data?.nodeType
  const cfg = node?.data?.config || {}
  if (type === 'start') {
    return (cfg.inputs || [])
      .filter((i: any) => i?.name)
      .map((i: any) => ({
        name: i.name,
        type: (i.type || 'string') as VarType,
        ...(i.type === 'file'
          ? {
              children: [
                { name: 'text', type: 'string' as VarType },
                { name: 'name', type: 'string' as VarType },
                { name: 'file_id', type: 'string' as VarType },
              ],
            }
          : {}),
      }))
  }
  if (type === 'kb_retrieve') {
    return [
      {
        name: 'outputList',
        type: 'array',
        children: [
          { name: 'output', type: 'string' },
          { name: 'documentId', type: 'string' },
          { name: 'docTitle', type: 'string' },
          { name: 'score', type: 'number' },
          { name: 'version', type: 'string' },
        ],
      },
      { name: 'hit_status', type: 'string' },
    ]
  }
  if (type === 'input') {
    const declared = (cfg.inputs || [])
      .filter((i: any) => i?.name)
      .map((i: any) => ({ name: i.name, type: (i.type || 'string') as VarType }))
    return declared.length ? declared : normalizeOutputs(cfg.outputs, 'query', 'string')
  }
  if (type === 'output') return normalizeOutputs(cfg.outputs, 'content', 'string')
  if (type === 'llm') return normalizeOutputs(cfg.outputs, 'output', 'string')
  if (type === 'code_python') return normalizeOutputs(cfg.outputs, 'result', 'object')
  if (type === 'condition') return normalizeOutputs(cfg.outputs, 'branch', 'string')
  if (type === 'reply' || type === 'end') return normalizeOutputs(cfg.outputs, 'content', 'string')
  if (type === 'tool_call') return [{ name: 'result', type: 'object' }]
  return []
}

/** 沿 edges 反向 BFS，返回全部上游节点（近 → 远） */
export function upstreamNodes(nodeId: string | null, nodes: any[], edges: any[]): any[] {
  if (!nodeId) return []
  const byId = new Map(nodes.map((n) => [n.id, n]))
  const seen = new Set<string>()
  const ordered: string[] = []
  let frontier = edges.filter((e) => e.target === nodeId).map((e) => e.source)
  while (frontier.length) {
    const next: string[] = []
    for (const id of frontier) {
      if (!id || seen.has(id) || !byId.has(id)) continue
      seen.add(id)
      ordered.push(id)
      next.push(...edges.filter((e) => e.target === id).map((e) => e.source))
    }
    frontier = next
  }
  return ordered.map((id) => byId.get(id)).filter(Boolean) as any[]
}

export function sourceOf(node: any): VariableSource {
  const meta = nodeMeta(node?.data?.nodeType)
  return {
    id: node.id,
    label: node?.data?.label || meta.label,
    icon: meta.icon,
    color: meta.color,
    outputs: nodeOutputs(node),
  }
}

/** 精确 `{{node.field}}` 模板转为 ref，其余保留为 literal */
export function legacyToValue(template: string | undefined | null): VariableValue {
  const raw = template || ''
  const m = /^\s*\{\{\s*([\w.]+)\s*\}\}\s*$/.exec(raw)
  if (!m) return { value_type: 'literal', value: raw }
  const path = m[1]
  const idx = path.lastIndexOf('.')
  if (idx < 0) return { value_type: 'literal', value: raw }
  return { value_type: 'ref', ref_node_id: path.slice(0, idx), ref_field: path.slice(idx + 1) }
}

function guessType(v: any): VarType {
  if (Array.isArray(v)) return 'array'
  if (v && typeof v === 'object') return 'object'
  if (typeof v === 'number') return 'number'
  if (typeof v === 'boolean') return 'boolean'
  return 'string'
}

/** 兼容历史 DSL：补齐结构化输入/输出字段（原地修改） */
export function migrateNodeConfig(nodeType: string, cfg: any) {
  if (!cfg || typeof cfg !== 'object') return
  if (nodeType === 'kb_retrieve') {
    if (!cfg.query || typeof cfg.query !== 'object') cfg.query = legacyToValue(cfg.query_template)
  }
  if (nodeType === 'llm') {
    if (!Array.isArray(cfg.inputs)) cfg.inputs = []
    if (!Array.isArray(cfg.outputs)) cfg.outputs = [{ name: 'output', type: 'string' }]
    if (!cfg.model_id && cfg.model_tier) cfg.model_id = cfg.model_tier
    if (cfg.model_id === 'local_vllm') cfg.model_id = 'local'
    if (cfg.model_id === 'cloud_api') cfg.model_id = 'cloud'
  }
  if (nodeType === 'code_python') {
    if (cfg.inputs && typeof cfg.inputs === 'object' && !Array.isArray(cfg.inputs)) {
      cfg.inputs = Object.entries(cfg.inputs).map(([name, v]: [string, any]) => ({
        name,
        type: guessType(v),
        value:
          v && typeof v === 'object' && (v as any).value_type
            ? v
            : { value_type: 'literal', value: typeof v === 'string' ? v : JSON.stringify(v) },
      }))
    }
    if (!Array.isArray(cfg.inputs)) cfg.inputs = []
    if (!Array.isArray(cfg.outputs)) cfg.outputs = [{ name: 'result', type: 'object' }]
  }
  if (nodeType === 'condition') {
    cfg.branches = (cfg.branches || []).map((b: any) => {
      if (!b.left && typeof b.field === 'string' && b.field.includes('.')) {
        const idx = b.field.lastIndexOf('.')
        b.left = { value_type: 'ref', ref_node_id: b.field.slice(0, idx), ref_field: b.field.slice(idx + 1) }
      }
      return b
    })
    if (!Array.isArray(cfg.outputs)) cfg.outputs = [{ name: 'branch', type: 'string' }]
  }
  if (nodeType === 'reply' || nodeType === 'end') {
    if (!Array.isArray(cfg.inputs)) cfg.inputs = []
    if (!Array.isArray(cfg.outputs)) cfg.outputs = [{ name: 'content', type: 'string' }]
  }
  if (nodeType === 'input') {
    if (!Array.isArray(cfg.inputs)) cfg.inputs = []
    if (!Array.isArray(cfg.outputs)) cfg.outputs = []
  }
  if (nodeType === 'output') {
    if (!Array.isArray(cfg.outputs)) cfg.outputs = [{ name: 'content', type: 'string' }]
    if (cfg.role === undefined) cfg.role = 'status'
    if (cfg.append_newline === undefined) cfg.append_newline = true
  }
}

/** 引用胶囊展示文案：节点名 · 变量名 */
export function refCapsule(value: VariableValue | null | undefined, nodes: any[]): string {
  if (!value || value.value_type !== 'ref') return ''
  const nodeId = value.ref_node_id || ''
  if (nodeId === 'sys') return `系统变量 · ${value.ref_field || ''}`
  const node = nodes.find((n) => n.id === nodeId)
  const label = node ? sourceOf(node).label : nodeId
  return `${label} · ${value.ref_field || ''}`
}
