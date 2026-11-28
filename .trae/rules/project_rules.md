---
alwaysApply: true
description: 智域灵枢 v3.1 模块化单体架构约束、Vue 3 + FastAPI 技术栈、6条安全红线与分切片验收纪律
---

# CLAUDE.md — 智域灵枢（LingShu Hub v3.1）AI 开发总控规范

> **用法说明**：将本文件放于项目根目录 `CLAUDE.md`，并将《智域灵枢 v3.1 企业级需求与 AI 开发技术规格书》放于 `docs/SPEC_v3.1.md`。AI 编程工具（Claude Code / Cursor / Windsurf / Codex）在编写任何代码前**必须先阅读本文件与 `docs/SPEC_v3.1.md`**，并严格按 Slice 顺序分阶段施工。

## 1. 项目定位与硬性架构约束

* **系统目标**：独立运行的企业私域智能体中枢平台（高端装备制造集团：集团总部 + 12 家子公司，8,600 人规模）。一期核心是**统一管理全公司知识库与图纸资料，实现跨子公司零越权查询、防幻觉拒答与水印溯源**，并支撑 Workflow/DeepAgent 双引擎、站内待办断点审批、内部市场分级评审与涉密区离线摆渡。

* **架构形态**：**模块化单体（Modular Monolith）**。严禁拆分为多微服务，严禁跨模块直接查询其他模块的私有表，模块间交互必须通过 Service 接口。

* **锁定技术栈（禁止擅自替换）**：

  * **后端**：Python 3.12 + FastAPI 0.115+ + Pydantic v2 + SQLAlchemy 2.0 (`asyncpg`) + Alembic

  * **AI 内核**：LangChain 0.3+ + LangGraph 0.2+（含 `langgraph-checkpoint-postgres`）+ DeepAgents

  * **数据与存储**：PostgreSQL 16（开启 `uuid-ossp`、`vector` 扩展）+ Redis 7 + MinIO（S3 兼容）

  * **沙箱**：独立无网 Python 容器 `sandbox-runner`（Docker `network_mode: none`）

  * **前端**：Vue 3（Composition API `<script setup>`）+ TypeScript + Vite + Tailwind CSS + Element Plus + Vue Flow（`@vue-flow/core`）+ Pinia + Vue Router 4

  * **编排**：Docker Compose 一键拉起全套依赖

* **去外部 IM 强绑定**：默认采用**内置独立账号密码（bcrypt + JWT）+ 站内待办审批中心（`in_app_notifications`）**。钉钉/飞书/企微/LDAP 仅作为 `backend/app/adapters/identity_notify/` 下的可插拔适配器，严禁将钉钉逻辑硬编码进核心业务模块。

## 2. 强制目录边界

```
lingshu-hub/
├── CLAUDE.md
├── docs/SPEC_v3.1.md
├── docker-compose.yml
├── .env.example
├── backend/
│   ├── pyproject.toml
│   ├── alembic/
│   ├── tests/                       # 每个 Slice 必须配套 pytest 自动化测试
│   └── app/
│       ├── main.py
│       ├── core/                    # config.py, security.py, pii_masker.py, database.py
│       ├── adapters/                # identity_notify/, llm/, enterprise_tools/, storage/
│       └── modules/                 # auth_org, dms_kb, ai_gateway, tools_sandbox, agent_engine, digital_employee, marketplace, airgap, audit_ops
├── sandbox-runner/                  # 独立无网 Python 执行器（Dockerfile + runner.py）
└── frontend/
    └── src/                         # api/, router/, stores/ (Pinia), components/WatermarkViewer.vue, views/


```

## 3. 六条不可违背的安全编码红线（违背即视为严重 Bug）

1. **数据库级权限前置过滤（Zero Cross-Tenant Leak）**

   * 检索 `document_chunks` 时，必须在 SQL `WHERE` 子句中强制拼接权限条件（除非 `user.is_hq_global_admin == True`）：
     `classification = 'public' OR (subsidiary_id = :sub_id AND classification <= :clearance AND (dept_id IS NULL OR dept_id = :dept_id))`

   * **严禁**先查全表再在 Python 内存过滤；无权查阅或无命中时统一返回空列表并提示“未找到”，**严禁返回 `403`** 泄露文档存在性。

2. **AI 网关 Fail-Closed 安全优先**

   * 满足任一条件强制路由至本地模型：`AIRGAP_MODE == True`、挂载库最高密级 `>= internal`、或输入命中敏感词/图纸编号正则（`r"[A-Z]{2,4}-\d{4,6}-[A-Z0-9]+"`）。

   * 若本地推理超时或宕机（或 `MOCK_LOCAL_GPU_DOWN=true`），必须抛出 `LocalModelUnavailableError`、返回 `503` 并写入 `audit_logs(route_target='blocked_fail_closed')`，**绝对禁止自动降级切往云端 API**。

3. **无网沙箱隔离自定义代码节点**

   * 画布 `code_python` 节点只能通过内部 HTTP 发往 `sandbox-runner` 容器执行（`network_mode: none`、只读文件系统、内存 ≤ 256MB、超时 ≤ 10s）。

   * 主 FastAPI 进程中**严禁出现 `eval()`、`exec()` 或 `subprocess`** 执行用户提交的代码。

4. **工具双层鉴权防代理越权**

   * 外部系统凭据使用 AES-256-GCM 加密存 `tools.encrypted_credentials`，接口响应**严禁返回明文凭据**。

   * 跨部门订阅工具执行时，`ToolExecutor` 负责解密系统凭据放入认证头，同时强制注入当前请求人的实时 `UserContext`（`subsidiary_id`, `dept_id`, `clearance_level`）做业务数据过滤。

5. **原文水印预览与机密禁下载 + 出云 PII 脱敏**

   * 预览接口仅返受控预览流，前端 `WatermarkViewer` 渲染 `姓名 + 工号 + 时间戳` 斜向水印（含 MutationObserver 防删除）；对 `classification == 'confidential'` 且未获审批的下载请求，后端直接返回 `403`。

   * 所有发往云端 API 的非敏文本与写入 `audit_logs` 的入出参，必须统一经过 `pii_masker.mask_text()` 掩码手机号、18 位身份证号、邮箱与客户编号。

6. **防幻觉严格拒答与知识缺口闭环**

   * RAG 检索无命中、相似度低于 `score_threshold`、或仅命中 `doc_status == 'deprecated'` 时，**严禁调用 LLM 自由发挥**，直接返回标准拒答文案并自动插入 `knowledge_gaps` 记录。

## 4. 核心 API 与 SSE 契约规范

### 4.1 统一响应封装

所有非流式 REST 接口返回统一 JSON 结构：

```
{
  "code": 0,
  "message": "ok",
  "data": {},
  "trace_id": "tr_20261122_abcdef"
}


```

### 4.2 核心接口清单

| 模块 | 方法与路径 | 说明 | 
| ----- | ----- | ----- | 
| M1 认证 | `POST /api/v1/auth/login` | 独立账号密码登录，返回含 `token_version` 的 JWT | 
| M1 认证 | `POST /api/v1/auth/switch-mock` | 仅 `USE_MOCK_ADAPTERS=true` 开放：一键切换 4 类种子账号 | 
| M1 组织 | `POST /api/v1/admin/users/{user_id}/disable` | 停用/离职员工：自增 `token_version` + 清除 Redis 权限缓存（1秒内失效旧JWT） | 
| M2 DMS | `GET / POST /api/v1/kb/documents` | 列出当前用户有权查阅的文档/图纸；上传文档或登记图纸元数据并异步切分入 `pgvector` | 
| M2 DMS | `PATCH /api/v1/kb/documents/{doc_id}/status` | 标记文档为 `deprecated` 或恢复 `active`（同步更新切片冗余状态） | 
| M2 DMS | `GET /api/v1/kb/documents/{doc_id}/preview` | 受控预览内容流 + 水印指纹元数据，自动写审计日志 | 
| M2 DMS | `GET /api/v1/kb/documents/{doc_id}/download` | 机密未审批直接 `403`；非密或已审批签发短时下载链接 | 
| M2 缺口 | `GET / PATCH /api/v1/kb/gaps` | 查询/闭环防幻觉自动生成的知识缺口工单 | 
| M3/M5 对话 | `POST /api/v1/agents/{agent_id}/chat/stream` | SSE 流式对话，事件类型：`node_start`、`token`、`citation`、`trace`、`error`、`done` | 
| M4 工具 | `POST /api/v1/tools/{tool_id}/test` | 双层鉴权试调用，返回系统凭据脱敏状态 + 当前 `UserContext` 过滤结果 | 
| M5 工作室 | `GET / POST / PUT /api/v1/agents` | 创建/保存 Workflow DSL 或 DeepAgent 配置、发布版本快照 | 
| M6 待办 | `GET /api/v1/inbox` | 查询当前用户的站内待办审批（`in_app_notifications`） | 
| M6 断点 | `POST /api/v1/de/tasks` | 派发数字员工任务，触发 LangGraph `PostgresSaver` 执行 | 
| M6 断点 | `POST /api/v1/de/tasks/{task_id}/resume` | 站内审批批准/退回，调用 `Command(resume=...)` 从断点唤醒续跑 | 
| M7 市场 | `GET / POST /api/v1/market/items` | 浏览市场、一键订阅、提交上架申请（自动示例试跑 + 判定 `single_dept` / `three_tier`） | 
| M7 评审 | `POST /api/v1/market/reviews/{item_id}/decision` | 审批节点通过/驳回，终审通过后自动上架 | 
| M8 摆渡 | `POST /api/v1/airgap/export` & `/import` | AES-256 加密导出 `.zls` 包 / SHA-256 验签导入并重建本地索引 | 
| M9 审计 | `GET /api/v1/audit/logs` | 脱敏审计日志分页查询（审计员全站只读，禁止访问写接口） | 

## 5. 前端多视角分权规则（必须严格落实）

同一套 Vue 3 应用（通过 Vue Router 4 动态路由守卫）根据登录用户的 `role` 动态控制顶部视角切换与左侧菜单可见性：

* **`user`（普通员工）**：锁定**员工端**，仅展示「智能问答工作台」「站内待办中心」「知识库与 DMS（只读水印预览）」「内部能力市场（仅浏览与订阅）」；隐藏上传、废止、缺口、工作室、工具测试台、审批队列与审计。

* **`developer`（业务开发者）**：支持**员工端 ↔ 开发工作室**切换；开发工作室开放画布/DeepAgent、知识库上传与缺口处理、工具测试台、上架提交。

* **`platform_admin`（全局管理员）**：支持**员工端 ↔ 开发端 ↔ 集团管理后台**三端切换；管理后台开放网关路由、可插拔适配器配置、市场分级审批队列、涉密摆渡与审计日志。

* **`auditor`（审计员）**：支持**员工端 ↔ 合规审计端**切换；所有新增、修改、删除、审批、导出/导入写按钮物理隐藏，后端对所有非 `GET` 写接口统一拦截返回 `403`。

## 6. AI 施工纪律与分切片验收指令（每次只做一个 Slice）

**硬性工作流**：AI 每次只允许开发用户指定的 1 个 Slice，严禁跨 Slice 提前写未验证代码。每个 Slice 结束前必须执行对应的 `pytest` 并确保 100% 通过后，才能汇报完成。

| 切片 | 目标范围 | 必须编写的自动化验收测试与通过条件 | 
| ----- | ----- | ----- | 
| **Slice 0** | Docker Compose + Alembic 建表（全套 12 张表）+ `LocalIdentityAdapter`（4 种子账号 + JWT）+ 账号停用实时失效 + 前端多视角空壳 | `pytest backend/tests/test_slice0_auth.py`：停用子公司A账号后，旧 JWT 在 1 秒内请求接口返回 `401`；审计员调用写接口返回 `403` | 
| **Slice 1** | 轻量 DMS 上传/版本/废止/图纸元数据 + `pgvector` 混合检索 + SQL Pre-filter + 水印预览/机密禁下载 + AI 网关 Fail-Closed 与 PII 脱敏 + 防幻觉拒答与知识缺口 | `pytest backend/tests/test_slice1_rag_gateway.py`：子公司B搜子公司A机密工艺返回空且不报 403；`MOCK_LOCAL_GPU_DOWN=true` 提问敏感问题返回 `503` 且云端调用数为 0；非敏提问手机号出云前完成掩码 | 
| **Slice 2** | 工具链注册/AES-256 凭据/双层鉴权 + 无网 `sandbox-runner` + Vue Flow 画布 + LangGraph DSL 动态编译器 + DeepAgent 自主规划 + SSE 调试追踪 | `pytest backend/tests/test_slice2_engine_sandbox.py`：画布 DSL 编译并跑通命中/拒答双分支；`code_python` 尝试联网被无网沙箱拦截；工具试调用按不同子公司身份隔离返回数据 | 
| **Slice 3** | 数字员工岗位与 `PostgresSaver` Checkpointer + `interrupt()` 挂起写入站内待办 + `Command(resume)` 唤醒续跑 + 内部市场自动校验/分级审批/订阅 | `pytest backend/tests/test_slice3_de_market.py`：合同高风险挂起后模拟新建 Graph 实例，仍能通过 `thread_id` 从断点续跑完成；带工具/跨部门申请自动路由至 `three_tier` 审批 | 
| **Slice 4** | `AIRGAP_MODE=true` 气隙封禁 + `.zls` 加密摆渡包导出与 SHA-256 验签导入 + 脱敏审计日志与运营看板 + 全链路回归 | `pytest backend/tests/test_slice4_airgap_audit.py`：篡改 `.zls` 字节后验签导入被拒；审计日志中无明文手机号/身份证号 | 

## 7. 给开发者直接复制的逐日发令模板

当你打开 Cursor / Claude Code 时，不要说“把整个项目写出来”，请按顺序逐条发送：

* **第 1 天（Slice 0）**：`阅读根目录 CLAUDE.md 和 docs/SPEC_v3.1.md，现在只执行 Slice 0：生成 docker-compose.yml、FastAPI 与 Vue 3 工程骨架、Alembic 全部 12 张表迁移、LocalIdentityAdapter（含 4 角色种子数据与停用实时吊销 JWT）和前端分权导航壳子，并编写运行 test_slice0_auth.py 直到全部通过。`

* **第 2–3 天（Slice 1）**：`Slice 0 已通过。现在只执行 Slice 1：实现 M2 轻量 DMS 与 pgvector 权限前置过滤检索、动态水印预览与机密禁下载、M3 AI 网关 Fail-Closed 路由与 PII 脱敏、防幻觉拒答与知识缺口入库，运行 test_slice1_rag_gateway.py 全部通过后汇报。`

* **第 4–5 天（Slice 2）**：`Slice 1 已通过。现在只执行 Slice 2：实现 M4 工具链（AES-256 凭据托管 + 双层鉴权）与无网 sandbox-runner 容器、M5 LangGraph DSL 动态编译器与 DeepAgent 自主规划模式、以及前端 Vue Flow 画布与 SSE 调试面板，运行 test_slice2_engine_sandbox.py 全部通过。`

* **第 6 天（Slice 3）**：`Slice 2 已通过。现在只执行 Slice 3：实现 M6 数字员工 LangGraph PostgresSaver 断点挂起与站内待办审批中心唤醒续跑，以及 M7 内部市场自动校验、分级审批与订阅，运行 test_slice3_de_market.py 全部通过。`

* **第 7 天（Slice 4）**：`Slice 3 已通过。现在只执行 Slice 4：实现 M8 AIRGAP_MODE 气隙启动锁与 .zls 加密离线摆渡包导出/验签导入、M9 脱敏审计日志与运营看板，并运行全量 pytest 回归测试。`