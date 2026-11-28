-- =============================================================================
-- 智域灵枢（LingShu Hub）v3.1 · PostgreSQL 16 + pgvector 初始化建表脚本
-- 适用数据库：PostgreSQL 16+ (需安装 pgvector 扩展，如 pgvector/pgvector:pg16)
-- 特性：幂等可重复执行、支持三级组织隔离、单 SQL 权限 Pre-filter、独立账号与可插拔 SSO、
--       站内待办审批、LangGraph 断点关联、涉密区离线摆渡与脱敏审计
-- =============================================================================

BEGIN;

-- 1. 启用必要扩展
CREATE EXTENSION IF NOT EXISTS "uuid-ossp";
CREATE EXTENSION IF NOT EXISTS "vector";
CREATE EXTENSION IF NOT EXISTS "pg_trgm";

-- 2. 枚举类型（幂等创建）
DO $$ BEGIN
    CREATE TYPE classification_level AS ENUM ('public', 'internal', 'confidential');
EXCEPTION WHEN duplicate_object THEN NULL; END $$;

DO $$ BEGIN
    CREATE TYPE org_type AS ENUM ('hq', 'subsidiary', 'department');
EXCEPTION WHEN duplicate_object THEN NULL; END $$;

DO $$ BEGIN
    CREATE TYPE doc_status AS ENUM ('processing', 'active', 'deprecated', 'failed');
EXCEPTION WHEN duplicate_object THEN NULL; END $$;

DO $$ BEGIN
    CREATE TYPE agent_mode AS ENUM ('workflow', 'deep_agent');
EXCEPTION WHEN duplicate_object THEN NULL; END $$;

DO $$ BEGIN
    CREATE TYPE review_level AS ENUM ('single_dept', 'three_tier');
EXCEPTION WHEN duplicate_object THEN NULL; END $$;

-- 通用 updated_at 自动更新触发器函数
CREATE OR REPLACE FUNCTION set_updated_at()
RETURNS TRIGGER AS $$
BEGIN
    NEW.updated_at = NOW();
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

-- =============================================================================
-- M1：组织架构、独立账号体系与可插拔身份中心
-- =============================================================================

-- 1. 组织架构表（集团-子公司-部门三级）
CREATE TABLE IF NOT EXISTS organizations (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    identity_provider VARCHAR(32) NOT NULL DEFAULT 'local', -- local / dingtalk / feishu / wecom / ldap
    external_org_id VARCHAR(128) UNIQUE,                    -- 可选外部 IM 组织 ID
    name VARCHAR(128) NOT NULL,
    org_type org_type NOT NULL,
    parent_id UUID REFERENCES organizations(id),
    subsidiary_id UUID REFERENCES organizations(id),        -- 所属子公司 ID，总部节点为 NULL
    monthly_token_budget BIGINT NOT NULL DEFAULT 0,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_org_parent ON organizations (parent_id);
CREATE INDEX IF NOT EXISTS idx_org_subsidiary ON organizations (subsidiary_id);

DROP TRIGGER IF EXISTS trg_organizations_updated_at ON organizations;
CREATE TRIGGER trg_organizations_updated_at
    BEFORE UPDATE ON organizations FOR EACH ROW EXECUTE FUNCTION set_updated_at();

-- 2. 用户表（默认独立账号密码+JWT，可选关联外部 SSO）
CREATE TABLE IF NOT EXISTS users (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    username VARCHAR(64) UNIQUE NOT NULL,                   -- 独立登录账号
    password_hash VARCHAR(255),                             -- bcrypt 哈希（外部 SSO 可为空）
    identity_provider VARCHAR(32) NOT NULL DEFAULT 'local', -- local / dingtalk / feishu / wecom / ldap
    external_user_id VARCHAR(128) UNIQUE,                   -- 可选外部 SSO 唯一 ID
    employee_no VARCHAR(64) UNIQUE NOT NULL,                -- 工号（用于在线预览水印）
    name VARCHAR(64) NOT NULL,                              -- 姓名（用于在线预览水印）
    subsidiary_id UUID REFERENCES organizations(id),
    dept_id UUID REFERENCES organizations(id),
    role VARCHAR(32) NOT NULL DEFAULT 'user',               -- platform_admin/dept_admin/developer/user/auditor/de_owner
    clearance_level classification_level NOT NULL DEFAULT 'internal',
    is_hq_global_admin BOOLEAN NOT NULL DEFAULT FALSE,      -- 总部全局管理员标识
    is_active BOOLEAN NOT NULL DEFAULT TRUE,                -- 停用/离职置 FALSE
    token_version INT NOT NULL DEFAULT 1,                   -- 停用/调岗时自增，立即吊销旧 JWT
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_users_org ON users (subsidiary_id, dept_id, role);

DROP TRIGGER IF EXISTS trg_users_updated_at ON users;
CREATE TRIGGER trg_users_updated_at
    BEFORE UPDATE ON users FOR EACH ROW EXECUTE FUNCTION set_updated_at();

-- =============================================================================
-- M2：统一轻量 DMS 与权限知识库
-- =============================================================================

-- 3. 知识库主表
CREATE TABLE IF NOT EXISTS knowledge_bases (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    name VARCHAR(128) NOT NULL,
    description TEXT,
    subsidiary_id UUID REFERENCES organizations(id),        -- NULL 表示集团级
    dept_id UUID REFERENCES organizations(id),
    classification classification_level NOT NULL DEFAULT 'internal',
    owner_id UUID NOT NULL REFERENCES users(id),
    embedding_model VARCHAR(128) NOT NULL DEFAULT 'bge-m3',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_kb_org_class ON knowledge_bases (subsidiary_id, dept_id, classification);

DROP TRIGGER IF EXISTS trg_kb_updated_at ON knowledge_bases;
CREATE TRIGGER trg_kb_updated_at
    BEFORE UPDATE ON knowledge_bases FOR EACH ROW EXECUTE FUNCTION set_updated_at();

-- 4. 文档与图纸主表（轻量 DMS：目录、版本、废止与图纸元数据）
CREATE TABLE IF NOT EXISTS documents (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    kb_id UUID NOT NULL REFERENCES knowledge_bases(id) ON DELETE CASCADE,
    folder_path VARCHAR(512) NOT NULL DEFAULT '/',
    title VARCHAR(256) NOT NULL,
    file_ext VARCHAR(32) NOT NULL,
    object_key VARCHAR(512) NOT NULL,                       -- MinIO 对象路径
    file_hash VARCHAR(64) NOT NULL,                         -- SHA-256
    version VARCHAR(32) NOT NULL DEFAULT 'v1.0',
    status doc_status NOT NULL DEFAULT 'processing',
    classification classification_level NOT NULL,
    subsidiary_id UUID REFERENCES organizations(id),
    dept_id UUID REFERENCES organizations(id),
    is_drawing BOOLEAN NOT NULL DEFAULT FALSE,              -- 是否为工程图纸
    drawing_metadata JSONB NOT NULL DEFAULT '{}'::JSONB,    -- 图号、机型、工艺阶段等元数据
    allow_download BOOLEAN NOT NULL DEFAULT TRUE,           -- confidential 机密默认 FALSE
    uploaded_by UUID NOT NULL REFERENCES users(id),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_docs_kb_status ON documents (kb_id, status);
CREATE INDEX IF NOT EXISTS idx_docs_acl ON documents (subsidiary_id, dept_id, classification);
CREATE INDEX IF NOT EXISTS idx_docs_drawing_meta ON documents USING gin (drawing_metadata);

DROP TRIGGER IF EXISTS trg_docs_updated_at ON documents;
CREATE TRIGGER trg_docs_updated_at
    BEFORE UPDATE ON documents FOR EACH ROW EXECUTE FUNCTION set_updated_at();

-- 5. 文档切片与向量表（强制冗余权限字段，支持单 SQL Pre-filter 零越权检索）
-- 注意：VECTOR(1024) 对应 bge-m3 / bge-large-zh 等 1024 维模型，若换其他模型请同步调整维度
CREATE TABLE IF NOT EXISTS document_chunks (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    doc_id UUID NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    kb_id UUID NOT NULL REFERENCES knowledge_bases(id) ON DELETE CASCADE,
    chunk_index INT NOT NULL,
    content TEXT NOT NULL,
    content_tsv TSVECTOR,                                   -- 全文检索：jieba 预分词 + to_tsvector('simple')
    location_meta JSONB NOT NULL DEFAULT '{}'::JSONB,       -- {"page": 3, "section": "4.2", "clause": "第12条"}
    embedding VECTOR(1024),
    subsidiary_id UUID,                                     -- 冗余隔离字段
    dept_id UUID,                                           -- 冗余隔离字段
    classification classification_level NOT NULL,           -- 冗余密级字段
    doc_status doc_status NOT NULL DEFAULT 'active',        -- 冗余状态，废止时同步更新
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_chunks_acl ON document_chunks (subsidiary_id, dept_id, classification, doc_status);
CREATE INDEX IF NOT EXISTS idx_chunks_doc ON document_chunks (doc_id);
CREATE INDEX IF NOT EXISTS idx_chunks_content_trgm ON document_chunks USING gin (content gin_trgm_ops);
CREATE INDEX IF NOT EXISTS idx_chunks_tsv ON document_chunks USING gin (content_tsv);
CREATE INDEX IF NOT EXISTS idx_chunks_embedding ON document_chunks USING hnsw (embedding vector_cosine_ops);

-- 6. 知识缺口工单表（防幻觉严格拒答时自动写入）
CREATE TABLE IF NOT EXISTS knowledge_gaps (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    kb_id UUID REFERENCES knowledge_bases(id) ON DELETE SET NULL,
    query_text TEXT NOT NULL,
    reason VARCHAR(32) NOT NULL,                            -- no_hit / deprecated_only / user_downvote
    asked_by UUID NOT NULL REFERENCES users(id),
    assignee_id UUID REFERENCES users(id),                  -- 归口知识库负责人
    status VARCHAR(32) NOT NULL DEFAULT 'open',             -- open / resolved / ignored
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_gaps_status_assignee ON knowledge_gaps (status, assignee_id);

DROP TRIGGER IF EXISTS trg_gaps_updated_at ON knowledge_gaps;
CREATE TRIGGER trg_gaps_updated_at
    BEFORE UPDATE ON knowledge_gaps FOR EACH ROW EXECUTE FUNCTION set_updated_at();

-- =============================================================================
-- M4 & M5：工具链、无网沙箱、智能体编排与 DeepAgent
-- =============================================================================

-- 7. 工具注册表（凭据 AES-256-GCM 加密托管）
CREATE TABLE IF NOT EXISTS tools (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    name VARCHAR(128) NOT NULL,
    domain VARCHAR(64) NOT NULL,                            -- hr / finance / erp / plm / crm / general
    protocol VARCHAR(32) NOT NULL,                          -- openapi / python_func / mcp
    schema_def JSONB NOT NULL,                              -- 入参出参 JSON Schema
    endpoint_url VARCHAR(512),
    requires_internet BOOLEAN NOT NULL DEFAULT FALSE,
    data_scope_desc TEXT NOT NULL,
    encrypted_credentials TEXT,                             -- AES-256-GCM 密文，严禁返给前端
    qps_limit INT NOT NULL DEFAULT 10,
    daily_quota INT NOT NULL DEFAULT 5000,
    owner_id UUID NOT NULL REFERENCES users(id),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

DROP TRIGGER IF EXISTS trg_tools_updated_at ON tools;
CREATE TRIGGER trg_tools_updated_at
    BEFORE UPDATE ON tools FOR EACH ROW EXECUTE FUNCTION set_updated_at();

-- 7.1 工作流独立表（Studio 画布，可被多个智能体复用导入）
CREATE TABLE IF NOT EXISTS workflows (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    name VARCHAR(128) NOT NULL,
    description TEXT,
    dsl_json JSONB NOT NULL DEFAULT '{}'::JSONB,
    status VARCHAR(32) NOT NULL DEFAULT 'draft',            -- draft / published
    owner_id UUID NOT NULL REFERENCES users(id),
    dept_id UUID REFERENCES organizations(id),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

DROP TRIGGER IF EXISTS trg_workflows_updated_at ON workflows;
CREATE TRIGGER trg_workflows_updated_at
    BEFORE UPDATE ON workflows FOR EACH ROW EXECUTE FUNCTION set_updated_at();

-- 7.2 工作流测试集（开始节点变量预设 + 预期关键词，随工作流级联删除）
CREATE TABLE IF NOT EXISTS workflow_test_sets (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    workflow_id UUID NOT NULL REFERENCES workflows(id) ON DELETE CASCADE,
    name VARCHAR(100) NOT NULL,
    description TEXT,
    inputs_json JSONB NOT NULL DEFAULT '{}'::JSONB,
    expected_keywords JSONB NOT NULL DEFAULT '[]'::JSONB,
    created_by UUID NOT NULL REFERENCES users(id),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

DROP TRIGGER IF EXISTS trg_wf_test_sets_updated_at ON workflow_test_sets;
CREATE TRIGGER trg_wf_test_sets_updated_at
    BEFORE UPDATE ON workflow_test_sets FOR EACH ROW EXECUTE FUNCTION set_updated_at();

-- 8. 智能体主表
CREATE TABLE IF NOT EXISTS agents (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    name VARCHAR(128) NOT NULL,
    description TEXT,
    mode agent_mode NOT NULL DEFAULT 'workflow',            -- workflow / deep_agent
    agent_mode VARCHAR(32) NOT NULL DEFAULT 'autonomous',   -- autonomous 自主规划 / chatflow 对话流
    system_prompt TEXT,                                     -- 人设与回复逻辑
    model_id VARCHAR(64) NOT NULL DEFAULT 'auto_route',
    kb_ids JSONB NOT NULL DEFAULT '[]'::JSONB,
    opening_statement TEXT,                                 -- 开场白
    icon VARCHAR(32) NOT NULL DEFAULT 'bot',
    bound_workflow_id UUID REFERENCES workflows(id) ON DELETE SET NULL,
    subsidiary_id UUID REFERENCES organizations(id),
    dept_id UUID REFERENCES organizations(id),
    owner_id UUID NOT NULL REFERENCES users(id),
    current_version_id UUID,
    status VARCHAR(32) NOT NULL DEFAULT 'draft',            -- draft / published / offline
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (dept_id, name)
);

DROP TRIGGER IF EXISTS trg_agents_updated_at ON agents;
CREATE TRIGGER trg_agents_updated_at
    BEFORE UPDATE ON agents FOR EACH ROW EXECUTE FUNCTION set_updated_at();

-- 9. 智能体版本快照表（存 v3.1 标准编排 JSON DSL 或 DeepAgent 配置）
CREATE TABLE IF NOT EXISTS agent_versions (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    agent_id UUID NOT NULL REFERENCES agents(id) ON DELETE CASCADE,
    version_no INT NOT NULL,
    dsl_json JSONB NOT NULL,
    mounted_kb_ids UUID[] NOT NULL DEFAULT '{}',
    mounted_tool_ids UUID[] NOT NULL DEFAULT '{}',
    has_custom_code BOOLEAN NOT NULL DEFAULT FALSE,         -- 含 Python 代码节点则强制三级评审
    max_classification classification_level NOT NULL DEFAULT 'public',
    published_by UUID REFERENCES users(id),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (agent_id, version_no)
);

-- =============================================================================
-- M6：数字员工、有状态任务与站内待办审批中心
-- =============================================================================

-- 10. 数字员工岗位表
CREATE TABLE IF NOT EXISTS digital_employees (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    role_name VARCHAR(128) NOT NULL,
    agent_id UUID NOT NULL REFERENCES agents(id),
    trigger_config JSONB NOT NULL DEFAULT '{}'::JSONB,      -- manual / cron / webhook
    escalation_rules JSONB NOT NULL DEFAULT '{}'::JSONB,
    owner_id UUID NOT NULL REFERENCES users(id),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

DROP TRIGGER IF EXISTS trg_de_updated_at ON digital_employees;
CREATE TRIGGER trg_de_updated_at
    BEFORE UPDATE ON digital_employees FOR EACH ROW EXECUTE FUNCTION set_updated_at();

-- 11. 数字员工有状态任务表（关联 LangGraph PostgresSaver thread_id）
CREATE TABLE IF NOT EXISTS de_tasks (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    de_id UUID NOT NULL REFERENCES digital_employees(id),
    langgraph_thread_id VARCHAR(128) UNIQUE NOT NULL,       -- 对应 LangGraph Checkpointer thread_id
    trigger_source VARCHAR(32) NOT NULL,
    status VARCHAR(32) NOT NULL DEFAULT 'pending',          -- pending/running/waiting_human/completed/rejected/failed
    input_payload JSONB NOT NULL,
    interrupt_payload JSONB,                                -- 挂起时推送给站内待办中心的上下文
    human_decision JSONB,                                   -- 审批人批准/修改意见
    output_result JSONB,
    human_takeover BOOLEAN NOT NULL DEFAULT FALSE,
    reviewer_id UUID REFERENCES users(id),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_de_tasks_status ON de_tasks (status, updated_at DESC);

DROP TRIGGER IF EXISTS trg_de_tasks_updated_at ON de_tasks;
CREATE TRIGGER trg_de_tasks_updated_at
    BEFORE UPDATE ON de_tasks FOR EACH ROW EXECUTE FUNCTION set_updated_at();

-- 12. 站内待办审批与通知表（独立平台内置审批闭环，脱离外部 IM 即可运行）
CREATE TABLE IF NOT EXISTS in_app_notifications (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    recipient_id UUID NOT NULL REFERENCES users(id),
    category VARCHAR(32) NOT NULL,                          -- de_approval / download_approval / market_review / gap_assigned
    ref_id UUID NOT NULL,
    title VARCHAR(256) NOT NULL,
    payload JSONB NOT NULL DEFAULT '{}'::JSONB,
    status VARCHAR(32) NOT NULL DEFAULT 'unread',           -- unread / read / handled
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_notify_recipient ON in_app_notifications (recipient_id, status, created_at DESC);

DROP TRIGGER IF EXISTS trg_notify_updated_at ON in_app_notifications;
CREATE TRIGGER trg_notify_updated_at
    BEFORE UPDATE ON in_app_notifications FOR EACH ROW EXECUTE FUNCTION set_updated_at();

-- =============================================================================
-- M7：内部应用与工具市场（分级审批与订阅）
-- =============================================================================

-- 13. 市场上架物主表
CREATE TABLE IF NOT EXISTS marketplace_items (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    item_type VARCHAR(32) NOT NULL,                         -- app / tool / kb_pack / template
    ref_id UUID NOT NULL,
    version VARCHAR(32) NOT NULL DEFAULT '1.0.0',
    title VARCHAR(128) NOT NULL,
    summary TEXT NOT NULL,
    visibility VARCHAR(32) NOT NULL DEFAULT 'dept',         -- dept / subsidiary / group
    review_level review_level NOT NULL,                     -- single_dept / three_tier
    status VARCHAR(32) NOT NULL DEFAULT 'draft',            -- draft/pending_review/published/rejected/retired
    sample_test_passed BOOLEAN NOT NULL DEFAULT FALSE,
    owner_id UUID NOT NULL REFERENCES users(id),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_market_status_type ON marketplace_items (status, item_type);

DROP TRIGGER IF EXISTS trg_market_updated_at ON marketplace_items;
CREATE TRIGGER trg_market_updated_at
    BEFORE UPDATE ON marketplace_items FOR EACH ROW EXECUTE FUNCTION set_updated_at();

-- 14. 分级评审记录表
CREATE TABLE IF NOT EXISTS marketplace_reviews (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    item_id UUID NOT NULL REFERENCES marketplace_items(id) ON DELETE CASCADE,
    stage VARCHAR(32) NOT NULL,                             -- dept_admin / it_tech / security / business
    reviewer_id UUID REFERENCES users(id),
    decision VARCHAR(32) NOT NULL,                          -- approved / rejected
    comment TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 15. 订阅关系表
CREATE TABLE IF NOT EXISTS subscriptions (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    item_id UUID NOT NULL REFERENCES marketplace_items(id) ON DELETE CASCADE,
    subscriber_type VARCHAR(16) NOT NULL,                   -- user / dept
    subscriber_id UUID NOT NULL,
    pinned_version VARCHAR(32) NOT NULL,
    status VARCHAR(16) NOT NULL DEFAULT 'active',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (item_id, subscriber_type, subscriber_id)
);

-- =============================================================================
-- M8 & M9：涉密离线摆渡包与全链路脱敏审计日志
-- =============================================================================

-- 16. 涉密区离线加密摆渡包记录表
CREATE TABLE IF NOT EXISTS airgap_packages (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    direction VARCHAR(16) NOT NULL,                         -- export / import
    package_name VARCHAR(256) NOT NULL,
    sha256_checksum VARCHAR(64) NOT NULL,
    manifest JSONB NOT NULL DEFAULT '{}'::JSONB,
    operator_id UUID NOT NULL REFERENCES users(id),
    status VARCHAR(32) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 17. 全链路脱敏审计日志表（留存 >= 12 个月，审计员只读）
CREATE TABLE IF NOT EXISTS audit_logs (
    id BIGSERIAL PRIMARY KEY,
    trace_id VARCHAR(64) NOT NULL,
    user_id UUID REFERENCES users(id),
    subsidiary_id UUID,
    dept_id UUID,
    action_type VARCHAR(64) NOT NULL,                       -- llm_call/kb_query/doc_preview/doc_download/tool_call/market_review/airgap_import
    target_id VARCHAR(128),
    route_target VARCHAR(32),                               -- local_vllm / cloud_api / blocked_fail_closed / blocked_sandbox
    masked_request JSONB,                                   -- 强制 PII 脱敏后入库
    masked_response JSONB,
    prompt_tokens INT NOT NULL DEFAULT 0,
    completion_tokens INT NOT NULL DEFAULT 0,
    latency_ms INT NOT NULL DEFAULT 0,
    status VARCHAR(32) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_audit_time_org ON audit_logs (created_at DESC, subsidiary_id, dept_id);
CREATE INDEX IF NOT EXISTS idx_audit_action ON audit_logs (action_type, route_target);

-- =============================================================================
-- 开发期种子数据（三级组织 + 4 类测试角色账号，幂等写入）
-- 种子账号默认明文测试密码请在后端启动脚本用 bcrypt 生成替换，此处仅占位
-- =============================================================================

INSERT INTO organizations (id, name, org_type, parent_id, subsidiary_id, monthly_token_budget) VALUES
    ('10000000-0000-0000-0000-000000000001', '华辰控股集团总部', 'hq', NULL, NULL, 50000000),
    ('10000000-0000-0000-0000-000000000002', '子公司A（精密传动基地）', 'subsidiary', '10000000-0000-0000-0000-000000000001', '10000000-0000-0000-0000-000000000002', 20000000),
    ('10000000-0000-0000-0000-000000000003', '子公司B（智能装备基地）', 'subsidiary', '10000000-0000-0000-0000-000000000001', '10000000-0000-0000-0000-000000000003', 20000000),
    ('10000000-0000-0000-0000-000000000011', '子公司A-研发工艺部', 'department', '10000000-0000-0000-0000-000000000002', '10000000-0000-0000-0000-000000000002', 10000000),
    ('10000000-0000-0000-0000-000000000012', '子公司B-财务部', 'department', '10000000-0000-0000-0000-000000000003', '10000000-0000-0000-0000-000000000003', 8000000)
ON CONFLICT (id) DO NOTHING;

INSERT INTO users (id, username, password_hash, employee_no, name, subsidiary_id, dept_id, role, clearance_level, is_hq_global_admin) VALUES
    ('20000000-0000-0000-0000-000000000001', 'admin_hq', '$2b$12$REPLACE_WITH_BCRYPT_HASH_IN_SEED_SCRIPT', 'HQ-0001', '张总', NULL, '10000000-0000-0000-0000-000000000001', 'platform_admin', 'confidential', TRUE),
    ('20000000-0000-0000-0000-000000000002', 'dev_suba', '$2b$12$REPLACE_WITH_BCRYPT_HASH_IN_SEED_SCRIPT', 'SUBA-2048', '李工', '10000000-0000-0000-0000-000000000002', '10000000-0000-0000-0000-000000000011', 'developer', 'confidential', FALSE),
    ('20000000-0000-0000-0000-000000000003', 'fin_subb', '$2b$12$REPLACE_WITH_BCRYPT_HASH_IN_SEED_SCRIPT', 'SUBB-3109', '王财务', '10000000-0000-0000-0000-000000000003', '10000000-0000-0000-0000-000000000012', 'user', 'internal', FALSE),
    ('20000000-0000-0000-0000-000000000004', 'auditor_hq', '$2b$12$REPLACE_WITH_BCRYPT_HASH_IN_SEED_SCRIPT', 'HQ-0882', '赵审计', NULL, '10000000-0000-0000-0000-000000000001', 'auditor', 'internal', FALSE)
ON CONFLICT (username) DO NOTHING;

COMMIT;