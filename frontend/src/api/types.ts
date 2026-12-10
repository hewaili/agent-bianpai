export interface UserInfo {
  id: string
  username: string
  name: string
  employee_no: string
  role: 'platform_admin' | 'dept_admin' | 'developer' | 'user' | 'auditor' | 'de_owner'
  subsidiary_id: string | null
  dept_id: string | null
  clearance_level: 'public' | 'internal' | 'confidential'
  is_hq_global_admin: boolean
  views: string[]
  subsidiary_name?: string
  dept_name?: string
}

export interface KnowledgeBase {
  id: string
  name: string
  description?: string
  classification: string
  subsidiary_id?: string | null
  dept_id?: string | null
  embedding_model?: string
}

export interface DocItem {
  id: string
  kb_id: string
  kb_name?: string
  title: string
  file_ext: string
  version: string
  status: string
  classification: string
  is_drawing: boolean
  drawing_metadata?: Record<string, any>
  allow_download: boolean
  created_at: string
}

export interface AgentItem {
  id: string
  name: string
  description?: string
  mode: 'workflow' | 'deep_agent'
  agent_mode?: 'autonomous' | 'chatflow'
  icon?: string
  system_prompt?: string | null
  model_id?: string
  kb_ids?: string[]
  opening_statement?: string | null
  bound_workflow_id?: string | null
  status: string
  owner_id: string
  subsidiary_id?: string | null
  dept_id?: string | null
  current_version_id?: string | null
  version: number
  dsl: any
  created_at: string
  updated_at?: string | null
}

export interface WorkflowItem {
  id: string
  name: string
  description?: string | null
  status: string
  owner_id: string
  dept_id?: string | null
  node_count: number
  edge_count: number
  dsl: any
  created_at?: string | null
  updated_at?: string | null
}

export interface WorkflowTestSet {
  id: string
  workflow_id: string
  name: string
  description?: string | null
  inputs_json: Record<string, any>
  expected_keywords: string[]
  created_by: string
  created_at?: string | null
  updated_at?: string | null
}

export interface AiDraft {
  name: string
  description: string
  system_prompt: string
  opening_statement: string
  icon: string
  suggested_questions?: string[]
  recommended_kb_ids?: string[]
  recommended_tool_ids?: string[]
  source?: string
  route?: string
  route_reason?: string
}

export interface DslNode {
  id: string
  type: string
  position: { x: number; y: number }
  config: Record<string, any>
}

export interface Dsl {
  dsl_version: string
  mode: string
  variables?: any[]
  nodes: DslNode[]
  edges: { source: string; target: string; sourceHandle?: string }[]
  [key: string]: any
}

export interface ToolItem {
  id: string
  name: string
  domain: string
  protocol: string
  schema_def: any
  endpoint_url?: string | null
  requires_internet: boolean
  data_scope_desc: string
  credential_status: string
  qps_limit: number
  daily_quota: number
}

export interface Citation {
  doc_id: string
  doc_title: string
  version: string
  location?: Record<string, any>
  score: number
  classification: string
}

export interface NotificationItem {
  id: string
  category: string
  ref_id: string
  title: string
  payload: Record<string, any>
  status: string
  created_at: string
}

export interface MarketItem {
  id: string
  item_type: string
  ref_id: string
  version: string
  title: string
  summary: string
  visibility: string
  review_level: string
  status: string
  sample_test_passed: boolean
  owner_id: string
  owner_name?: string
  created_at: string
}

export interface AuditItem {
  id: number
  trace_id: string
  action_type: string
  route_target?: string | null
  status: string
  masked_request?: any
  masked_response?: any
  prompt_tokens: number
  completion_tokens: number
  latency_ms: number
  created_at: string
}

export interface DeTriggerConfig {
  type: 'manual' | 'cron' | 'webhook'
  cron?: string
  input_payload?: Record<string, any>
  enabled?: boolean
  webhook_secret?: string
}

export interface DigitalEmployeeItem {
  id: string
  role_name: string
  agent_id: string
  agent_name: string
  trigger_config: DeTriggerConfig
  escalation_rules: any
}

export interface DeWebhookInfo {
  de_id: string
  url: string
  secret: string
  signature_hint: string
}

export interface DeTaskItem {
  id: string
  de_id: string
  status: string
  trigger_source: string
  langgraph_thread_id: string
  input_payload: any
  interrupt_payload: any
  human_decision: any
  output_result: any
  created_at: string
}
