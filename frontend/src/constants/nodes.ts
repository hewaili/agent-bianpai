export interface NodeMeta {
  type: string
  label: string
  icon: string
  color: string
  desc: string
}

export const NODE_TYPES: NodeMeta[] = [
  { type: 'start', label: '开始', icon: 'play', color: '#059669', desc: '定义输入变量' },
  { type: 'kb_retrieve', label: '知识检索', icon: 'book', color: '#2563eb', desc: '权限前置混合检索' },
  { type: 'tool_call', label: '工具调用', icon: 'tools', color: '#7c3aed', desc: '双层鉴权工具' },
  { type: 'code_python', label: 'Python 代码', icon: 'code', color: '#db2777', desc: '无网沙箱执行' },
  { type: 'llm', label: '大模型', icon: 'spark', color: '#4f46e5', desc: 'Fail-Closed 路由' },
  { type: 'condition', label: '条件分支', icon: 'branch', color: '#d97706', desc: '字段条件分流' },
  { type: 'assign', label: '变量赋值', icon: 'variable', color: '#0d9488', desc: '写入运行时变量' },
  { type: 'input', label: '输入', icon: 'download', color: '#0284c7', desc: '读取会话输入变量' },
  { type: 'output', label: '输出', icon: 'chat', color: '#d97706', desc: '向对话推送消息' },
  { type: 'reply', label: '回复', icon: 'reply', color: '#059669', desc: '模板与引用溯源' },
  { type: 'end', label: '结束', icon: 'flag', color: '#475569', desc: '流程结束' },
]

/** 工作流画布底部「+ 添加节点」菜单 */
export const FLOW_NODE_TYPES: NodeMeta[] = NODE_TYPES.filter((n) =>
  ['start', 'input', 'llm', 'kb_retrieve', 'condition', 'code_python', 'output', 'reply', 'end'].includes(n.type),
)

export const CONDITION_OPERATORS = ['==', '!=', '>', '>=', '<', '<='] as const

export interface Branch {
  branch_id: string
  field?: string
  operator?: string
  value?: string
  expression: string
}

export function branchExpression(branch: Branch): string {
  if (!branch || branch.branch_id === 'default' || !branch.field || !branch.operator) {
    return 'default'
  }
  const raw = String(branch.value ?? '').trim()
  const numeric = raw !== '' && !Number.isNaN(Number(raw))
  const quoted = numeric || raw === 'true' || raw === 'false' || raw === 'null' ? raw : `'${raw}'`
  return `${branch.field} ${branch.operator} ${quoted}`
}

export function syncBranchExpression(branch: Branch) {
  branch.expression = branchExpression(branch)
}

export function nodeMeta(type: string): NodeMeta {
  return NODE_TYPES.find((n) => n.type === type) || NODE_TYPES[0]
}

export function defaultConfig(type: string): Record<string, any> {
  switch (type) {
    case 'start':
      return { inputs: [{ name: 'query', type: 'string', required: true }] }
    case 'kb_retrieve':
      return {
        kb_ids: [],
        top_k: 5,
        score_threshold: 0.55,
        strict_no_hallucination: true,
        query: { value_type: 'ref', ref_node_id: 'start', ref_field: 'query' },
        query_template: '{{start.query}}',
      }
    case 'tool_call':
      return { tool_id: '', params: {} }
    case 'code_python':
      return {
        timeout_sec: 5,
        inputs: [],
        outputs: [{ name: 'result', type: 'object' }],
        code: 'def main(inputs):\n    return {"ok": True}',
      }
    case 'llm':
      return {
        model_id: 'auto_route',
        temperature: 0.2,
        inputs: [{ name: 'input', type: 'string', value: { value_type: 'literal', value: '' } }],
        outputs: [{ name: 'output', type: 'string' }],
        system_prompt: '你是企业知识问答助手，仅依据检索片段作答并标注来源。',
        user_prompt: '{{input}}',
      }
    case 'condition':
      return {
        branches: [
          {
            branch_id: 'valid',
            left: { value_type: 'ref', ref_node_id: 'kb_1', ref_field: 'hit_status' },
            field: 'kb_1.hit_status',
            operator: '==',
            value: 'valid',
            expression: "kb_1.hit_status == 'valid'",
          },
          { branch_id: 'default', expression: 'default' },
        ],
        outputs: [{ name: 'branch', type: 'string' }],
      }
    case 'assign':
      return { assignments: {} }
    case 'input':
      return {
        inputs: [
          {
            name: 'query',
            type: 'string',
            value: { value_type: 'ref', ref_node_id: 'start', ref_field: 'query' },
          },
        ],
        outputs: [{ name: 'query', type: 'string' }],
      }
    case 'output':
      return {
        message_template: '正在查询，请稍候…',
        role: 'status',
        append_newline: true,
        is_final: false,
        outputs: [{ name: 'content', type: 'string' }],
      }
    case 'reply':
      return {
        inputs: [],
        outputs: [{ name: 'content', type: 'string' }],
        content_template: '{{llm_1.text}}',
        attach_citations_from: 'kb_1',
        attach_citations: true,
      }
    case 'end':
      return {
        inputs: [],
        outputs: [{ name: 'content', type: 'string' }],
        output_template: '{{reply_1.content}}',
        attach_citations: true,
      }
    default:
      return {}
  }
}
