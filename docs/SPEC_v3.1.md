# 智域灵枢（LingShu）· 企业私域智能体中枢平台

**企业级需求与 AI 开发技术规格书（v3.1 · 独立平台解耦版）**

## 文档信息

| 项目 | 内容 |
| --- | --- |
| 项目名称 | 智域灵枢（LingShu）· 企业私域智能体中枢平台 |
| 项目代号 | ZLS / LingShu Hub |
| 目标行业与规模 | 高端装备制造集团（3 个生产基地、12 家控股子公司；员工约 8,600 人，职能与研发约 2,300 人） |
| 组织模式 | 集团总部 + 子公司两级管理，制度与流程总部统一，业务执行分散 |
| 核心拍板人 | 业务负责人（一期核心目标：统一管好全公司知识库与图纸资料，实现分权限便捷查询） |
| 文档版本 | v3.1（默认独立 Web 账号体系与站内审批，钉钉/飞书/企微/LDAP 抽象为可插拔适配器） |
| 技术路线 | Python 100% 从零自研（模块化单体架构，基于 FastAPI + LangChain + LangGraph + DeepAgents） |
| 编制日期 | 2026-11-22 |

### 修订记录（v2.0 → v3.0 核心变更）

| 编号 | 变更维度 | v2.0 原状 | v3.0 拍板口径（本次补齐与修订） |
| --- | --- | --- | --- |
| C-01 | 身份与办公入口 | 企业微信强绑定 | 改为**默认独立 Web 账号体系（账号密码+JWT）与站内待办审批中心**；将钉钉/飞书/企微/LDAP 统一抽象为可插拔 `Identity & Notify` 适配器；停用/离职权限**实时生效** |
| C-02 | 文档与图纸主库 | 仅做源系统同步索引 | 平台自身作为**统一轻量 DMS**，直接存储原文件、管理目录/版本/废止与图纸元数据；图纸首期仅查元数据与工艺文本，不解析 CAD 矢量公差 |
| C-03 | 多租户与权限 | 笼统要求“权限继承” | **12 家子公司绝对隔离**，总部管理员全局可见；权限粒度落死为 `子公司 + 部门 + 密级（公开/内部/机密）`，无权统一返回“未找到” |
| C-04 | 路由与容灾冲突 | GW-02 自动降级与 GW-05 不出域冲突 | 确立 **Fail-Closed 安全优先原则**：挂内部/机密库或命中敏感词/图纸编号正则强制锁死本地模型；本地 GPU 故障时直接报错，**严禁自动降级切往云端 API** |
| C-05 | 涉密区物理隔离 | 仅一句话带过 | 明确走**摆渡机/审批介质**，新增加密离线数据包（`.zls` + SHA-256）导入导出模块，启动开关 `AIRGAP_MODE=true` 物理封死外网路由 |
| C-06 | 编排与规划模式 | 仅静态画布，未提代码安全 | 允许**自定义 Python 代码节点**（须无网沙箱隔离）；支持**固定画布（LangGraph Workflow）+ 复杂多步自主规划（DeepAgent）**双模式 |
| C-07 | 跨部门工具鉴权 | 未定义代理越权边界 | 锁定**双层隔离**：系统连接凭据平台 AES-256 托管，业务数据查询强制注入当前提问员工实时权限上下文 |
| C-08 | 人机交接恢复 | 仅概念描述 | 基于 **LangGraph `PostgresSaver` Checkpointer + `interrupt()`**，默认推**站内待办审批中心**（可选同步至外部 IM/邮件），审批人点“批准/修改”后从断点自动续跑 |
| C-09 | 市场审批与防泄密 | 一刀切三级评审；缺预览防泄密 | 实施**分级审批**（低风险部门直批，跨部门/带工具/带代码节点/涉密走三级）；原文在线预览强制叠加**姓名+工号+时间水印**，机密默认禁下载 |
| C-10 | 防幻觉与出云脱敏 | 未明确无命中兜底与出云脱敏 | 无命中或仅命中废止版本**严格拒答**并自动写入**知识缺口清单**派单给归口人；非敏提问发往云端 API 前强制过一层 **PII 自动脱敏** |

---

# 第一部分 业务背景、边界与核心用例

## 1. 业务背景与一期核心目标

集团下辖 3 个生产基地与 12 家控股子公司，制度文件、工艺卡片、设备图纸散落在不同部门与个人终端中，面临查找慢、口径冲突、员工自发使用外部大模型导致图纸外泄等风险。

**核心定位**：在企业私域边界内，建设一套能力对标 Coze、体量聚焦企业刚需的智能体中枢平台，让企业 AI 变成“有权限、有溯源、有审计、可复用”的生产力底座。

**一期第一优先级目标**：**先把全公司知识库与资料/图纸统一管起来**，实现集团与 12 家子公司按权限精准查询、带原文水印溯源、防幻觉拒答与知识缺口闭环；在此基础上支撑可视化编排、DeepAgent 复杂规划、数字员工人工断点续跑与内部应用市场复用。

## 2. 建设边界（做与不做）

**必须建设**：
- 统一轻量 DMS 与权限知识库（目录管理、多版本、废止标记、图纸元数据、向量+关键词混合检索、原文水印预览）。
- AI 网关与双路由（自购 GPU 本地推理 + 受控国内云端专属 API、Fail-Closed 策略、PII 脱敏、成本计量、全链路审计）。
- 智能体双执行引擎（LangGraph 确定性画布编排含安全代码节点 + DeepAgent 多步自主规划）。
- 数字员工（任务队列、定时/事件触发、站内待办审批中心断点续跑、可选外部通知推送、工作台账）。
- 内部应用与工具市场（应用/工具/知识包/模板四类、自动校验、分级审批、一键订阅）。
- 涉密区物理隔离部署模式与摆渡机离线加密包导入导出。

**明确不做**：
- 不做对外公开 SaaS 市场、第三方开发者入驻与真实资金结算。
- 不做底层大模型训练/微调平台。
- 首期不做 CAD 矢量图纸（`.dwg`/`.step`）的几何线条与公差自动解析，图纸类仅支持属性元数据检索 + 配套工艺文本/表格检索 + 带水印在线预览/审批下载。
- 不做移动端原生 App（移动端通过独立响应式 Web H5 承载，企业部署时可按需嵌入钉钉/飞书/企微工作台）。
- 不要求等保三级测评与信创国产化芯片/数据库适配（满足等保二级安全基线即可）。

## 3. 核心业务用例（验收主链路）

### UC-01 制度与知识问答（含权限隔离与知识缺口闭环）
1. 员工登录「智域灵枢」独立 Web 门户（默认账号密码/JWT，可选接钉钉/飞书/企微/LDAP SSO），系统加载其 `subsidiary_id`、`dept_id` 与密级权限。
2. 提问“出差住宿标准是多少，子公司是否适用”。
3. 检索层按 `子公司隔离 + 部门 + 密级` 执行 Pre-filter 混合检索（pgvector + 全文检索），屏蔽其他子公司内部文件。
4. 命中有效条款后，结合路由规则选择模型生成回答，附带文档名、版本号、页码/段落定位；点击引用可在带**姓名+工号+时间戳水印**的预览器中核对原文。
5. 若检索无命中或仅命中“已废止”旧版，系统**严格拒答**（禁止模型自由发挥），明确提示无相关有效制度或版本已废止，并自动写入 `knowledge_gaps` 知识缺口清单，通知归口部门负责人补充。

### UC-02 工艺与图纸检索（本地锁死路由 + 机密防泄密）
1. 子公司 A 工艺工程师询问“XX 型号减速箱装配扭矩要求及对应图纸编号”。
2. 网关检测到会话挂载了“机密”级工艺知识库（或提问命中图纸编号正则），**强制锁死本地 GPU 模型**，禁止出网。
3. 检索仅返回子公司 A 有权查看的工艺文本片段与图纸元数据；若子公司 B 员工提问同一问题，系统统一返回“未找到相关资料”（不暴露文档存在性）。
4. 涉及“机密”级原件或图纸，默认仅允许带水印在线预览，**禁止直接下载**；点击“申请下载”后触发审批流，审批通过后签发一次性短时下载链接并记入审计日志。

### UC-03 数字员工：合同初审与断点人工接管
1. 外部系统（或平台手动/定时任务）派发合同初审任务给“合同初审数字员工”，底层启动 LangGraph 有状态图并持久化至 PostgreSQL Checkpointer。
2. 数字员工检索标准条款库并输出风险点清单；当判定风险等级为“高”时，节点触发 `interrupt()` 挂起执行，任务状态变为 `waiting_human`。
3. 平台写入**站内待办审批中心**（附上下文摘要与风险清单，并可通过可插拔通知适配器同步推至钉钉/飞书/企微/邮件）通知法务负责人。
4. 法务在站内待办中心（或外部通知卡片）点击“批准”或“修改意见后放行”，后端调用 LangGraph `Command(resume=...)` 从断点自动唤醒，继续生成终审意见并回写业务系统与工作台账。

### UC-04 内部市场分级上架与跨部门防越权订阅
1. 财务部开发者编排“报销合规检查”智能体（挂载 ERP 查账工具），提交上架申请并填写适用范围、依赖清单与示例问答。
2. 平台自动校验元数据、依赖闭合、安全扫描，并执行示例试跑（试跑不通过禁止提交）。
3. 审批路由器判定其包含内部工具且申请跨部门可见，自动走**完整三级评审**（信息化中心 → 安全合规 → 业务归口）；若仅为本部门纯提示词模板，则由部门管理员**一级直批**。
4. 销售部一键订阅该应用后，其员工调用内部 ERP 工具时，底层使用平台加密托管的 ERP 连接凭据，但强制注入**销售部当前员工的实时身份与密级权限**做数据过滤，杜绝越权读取财务数据。

---

# 第二部分 锁定技术栈与模块化单体架构

> 本章为 AI 编码的唯一技术真相源。严禁在编码过程中擅自替换框架、拆分为多微服务或引入未声明的中间件。

## 4. 锁定技术栈清单

| 层级 | 选型（锁死版本） | 选型理由与职责 |
| --- | --- | --- |
| 后端语言与框架 | Python 3.12 + FastAPI 0.115+ + Pydantic v2 | 异步高性能、原生态契合 LangChain 生态、自动生成 OpenAPI |
| AI 编排与智能体 | LangChain 0.3+、LangGraph 0.2+（含 `langgraph-checkpoint-postgres`）、DeepAgents | LangGraph 统一承接画布 DAG 编译与数字员工断点续跑；DeepAgents 承接复杂多步自主规划 |
| 数据库与向量检索 | PostgreSQL 16 + `pgvector` + `pg_trgm`（或中文全文分词扩展） | 单库同时承载业务关系表、向量索引、全文检索与 LangGraph Checkpoint，天然支持事务级权限 Pre-filter |
| ORM 与迁移 | SQLAlchemy 2.0（Async `asyncpg`）+ Alembic | 强类型异步数据访问与可追溯表结构迁移 |
| 缓存与异步队列 | Redis 7 + Arq（或 Celery） | 权限快照缓存与实时失效、限流计数、异步文档解析与数字员工定时/事件任务 |
| 对象存储 | MinIO（S3 兼容协议） | 存储上传的原文档、图纸原件与涉密区离线摆渡包 |
| 本地模型推理 | vLLM（生产，OpenAI 兼容接口）/ Ollama 或内置 Mock（开发） | 承载私有化大模型与本地 Embedding/Rerank 模型 |
| 代码执行沙箱 | 独立无网 Python 受限执行容器（Docker `network_mode=none`，只读文件系统，CPU/内存/超时限额） | 安全隔离智能体自定义 Python 代码节点，严禁在主 FastAPI 进程执行 `exec()` |
| 前端技术栈 | Vue 3（`<script setup>`）+ TypeScript + Vite + Tailwind CSS + Element Plus + Vue Flow（`@vue-flow/core`）+ Pinia + Vue Router 4 | 生态成熟、上手快，Vue Flow 天然匹配可视化节点编排，Vue Router 4 原生支撑多端路由守卫 |
| 容器化编排 | Docker + Docker Compose | 开发与私有化部署一键拉起（PostgreSQL、Redis、MinIO、Backend、Sandbox、Frontend） |

## 5. 模块化单体目录结构

采用**模块化单体（Modular Monolith）**，各业务模块通过清晰的 Service 接口交互，严禁跨模块直接读写对方私有表。

```text
lingshu-hub/
├── docker-compose.yml
├── .env.example
├── backend/
│   ├── pyproject.toml
│   ├── alembic/
│   └── app/
│       ├── main.py                      # FastAPI 入口、生命周期、全局异常处理
│       ├── core/
│       │   ├── config.py                # 配置项（含 AIRGAP_MODE、MOCK_MODE 开关）
│       │   ├── security.py              # JWT、AES-256 凭据加解密、权限上下文 UserContext
│       │   ├── pii_masker.py            # 出云与日志 PII 正则脱敏器
│       │   └── database.py              # AsyncSession 与 pgvector 注册
│       ├── adapters/                    # 外部系统统一抽象层（默认本地独立运行，企业插件可插拔）
│       │   ├── identity_notify/         # BaseIdentityAdapter & BaseNotifyAdapter（默认 local_default + 可选 dingtalk/feishu/wecom/ldap）
│       │   ├── llm/                     # 本地 vLLM / 云端 API / MockLLM
│       │   ├── enterprise_tools/        # ERP / CRM 外部系统工具适配器
│       │   └── storage/                 # MinIO S3 适配器
│       └── modules/
│           ├── auth_org/                # M1：组织、子公司、部门、用户、角色、本地认证与可插拔身份同步
│           ├── dms_kb/                  # M2：轻量 DMS、知识库、文档解析切分、权限检索、水印预览、知识缺口
│           ├── ai_gateway/              # M3：双路由策略（Fail-Closed）、Token 计量、成本核算
│           ├── tools_sandbox/           # M4：工具注册、凭据托管、双层鉴权封装、无网代码沙箱、限流熔断
│           ├── agent_engine/            # M5：LangGraph DSL 编译器、DeepAgent 执行器、调试追踪、版本管理
│           ├── digital_employee/        # M6：岗位建模、任务队列、站内待办审批中心、LangGraph Interrupt/Resume
│           ├── marketplace/             # M7：上架申请、自动校验试跑、分级审批、订阅授权、评价下架
│           ├── airgap/                  # M8：涉密区离线加密包（.zls）导出导入与 SHA-256 校验
│           └── audit_ops/               # M9：全链路脱敏审计日志、平台运营与成本看板
├── sandbox-runner/                      # 独立无网 Python 代码节点执行微服务（Docker 隔离）
│   ├── Dockerfile
│   └── runner.py
└── frontend/
    ├── package.json
    └── src/
        ├── api/                         # 强类型 API 客户端与 SSE 流式解析
        ├── stores/                      # Pinia 状态（含当前用户与测试账号快速切换器）
        ├── components/                  # 通用组件（含动态水印预览器 WatermarkViewer.vue）
        └── views/
            ├── workspace/               # 员工对话工作台（引用溯源、拒答反馈）
            ├── knowledge/               # 轻量 DMS 与知识库管理（目录、版本、图纸元数据、知识缺口）
            ├── studio/                  # 智能体工作室（Vue Flow 画布 + DeepAgent 配置 + 调试面板）
            ├── tools/                   # 工具链管理与测试台
            ├── digital-employees/       # 数字员工岗位、任务监控与人工审批台
            ├── marketplace/             # 内部应用与工具市场（首页、详情、审批队列、我的订阅）
            └── admin/                   # AI 网关路由、成本账单、涉密离线包、审计日志
```

---

# 第三部分 修订后的核心功能规格（M1–M9）

> 优先级说明：P0 = 一期必做（含 7 天核心闭环）；P1 = 一期增强；P2 = 后续扩展。

## M1 组织、独立账号体系与可插拔身份中心

| 编号 | 功能点 | 业务与工程规则 | 优先级 |
| --- | --- | --- | --- |
| ORG-01 | 三级组织隔离 | 支持 `集团总部 → 子公司（12 家）→ 部门` 三级结构；子公司间数据默认物理/逻辑绝对隔离，总部管理员可配置全局可见 | P0 |
| ORG-02 | 六类平台角色 | 平台管理员、部门管理员、开发者、普通使用者、审计员（全站日志只读）、数字员工负责人 | P0 |
| ORG-03 | 独立认证与可插拔身份同步 | 默认提供独立 Web 登录（bcrypt 密码 + JWT）与后台组织/人员维护页；管理员停用/离职/调岗员工时**立即自增 `token_version`、清空 Redis 权限缓存并吊销旧 JWT**；通过 `BaseIdentityAdapter` 可插拔接入钉钉/飞书/企微 Webhook 或 LDAP/OIDC | P0 |
| ORG-04 | 多视角前端分权（用户端/管理端分离） | 同一套 Vue 3 前端按角色动态拆分视角：**员工端**（仅问答、只读文档库、市场订阅、我的待办）、**开发工作室**（画布/DeepAgent/知识维护/工具测试台）、**管理后台**（网关/审批/摆渡/审计）、**合规审计端**（全站只读，写按钮物理隐藏） | P0 |

## M2 统一轻量 DMS 与知识库管理

| 编号 | 功能点 | 业务与工程规则 | 优先级 |
| --- | --- | --- | --- |
| KB-01 | 轻量 DMS 目录与版本 | 支持按子公司/部门建文件夹目录树；上传 `docx/pdf/pptx/xlsx/md` 及图纸附件（单文件 ≤ 200MB）；支持文档版本号自增、历史版本归档、一键标为“已废止” | P0 |
| KB-02 | 图纸元数据管理 | 图纸文件存储原件至 MinIO，表单登记图号、零件型号、工艺阶段、适用机型、密级、关联工艺卡；首期仅索引元数据与配套工艺文本，不解析 CAD 矢量几何 | P0 |
| KB-03 | 解析切分与混合检索 | 保留标题层级与 Markdown 表格；支持向量检索（pgvector）+ 关键词全文检索（BM25/tsvector）+ 重排；索引重建不阻塞线上查询 | P0 |
| KB-04 | 强权限前置过滤 | 每个文档切片必须冗余写入 `subsidiary_id`、`dept_id`、`classification`（`public/internal/confidential`）；SQL 查询阶段强制 Pre-filter；**无权时一律返回空结果并提示“未找到”，严禁提示“无权限”** | P0 |
| KB-05 | 引用溯源与水印防泄密 | 答案必须返回引用切片、文档名、版本号与页码/段落定位；点击原文打开在线预览器，强制叠加**“员工姓名 + 工号 + 当前时间戳”**平铺水印；`confidential` 密级默认禁用下载按钮，下载需走二次审批 | P0 |
| KB-06 | 严禁幻觉与知识缺口闭环 | 当检索召回分数低于阈值、无命中、或仅命中 `deprecated` 已废止版本时，**严格拒答**（不调用 LLM 自由发散），自动生成 `knowledge_gaps` 记录并指派给对应知识库负责人 | P0 |

## M3 AI 网关与安全路由

| 编号 | 功能点 | 业务与工程规则 | 优先级 |
| --- | --- | --- | --- |
| GW-01 | 统一模型接入 | 统一封装 OpenAI 兼容协议，支持本地 GPU 推理（vLLM）与受控国内云端专属 API | P0 |
| GW-02 | 强制本地路由硬规则 | 满足以下任一条件**强制路由至本地模型**：(1) 挂载了 `internal` 或 `confidential` 知识库；(2) 输入/上下文命中企业敏感词库或图纸编号正则；(3) `AIRGAP_MODE=true` | P0 |
| GW-03 | Fail-Closed 容灾底线 | 本地 GPU 节点宕机或超时时，敏感任务仅允许在备用本地节点间切换；若无可用本地节点，**直接返回服务不可用错误，绝对禁止降级切往云端 API** | P0 |
| GW-04 | 出云前自动 PII 脱敏 | 路由至云端 API 的非敏请求，发送前必须经过 `pii_masker` 对手机号、身份证号、银行卡、内部客户编号自动替换为占位符 | P0 |
| GW-05 | Token 计量与成本归集 | 每次 LLM 调用记录 `subsidiary_id`、`dept_id`、`agent_id`、`model_name`、`prompt_tokens`、`completion_tokens` 与估算成本，支持按部门月度导出 | P1 |

## M4 工具链与无网代码沙箱

| 编号 | 功能点 | 业务与工程规则 | 优先级 |
| --- | --- | --- | --- |
| TL-01 | 工具注册与测试台 | 支持 OpenAPI 导入、自定义函数、MCP 服务注册；必填所属域、数据范围、是否出网；提供独立测试台试跑并保存用例 | P0 |
| TL-02 | 凭据加密与双层鉴权 | 外部系统凭据（API Key/OAuth Secret）使用 AES-256 加密存库，绝不下发前端；工具执行时自动注入 `UserContext`（当前员工子公司/部门/密级）做业务数据过滤，防止跨部门订阅产生代理越权 | P0 |
| TL-03 | 无网代码沙箱 | 智能体自定义 Python 代码节点通过内部 HTTP 调用独立 `sandbox-runner` 容器执行；容器禁用网络、只读根文件系统、限制单次超时 ≤ 10s 与内存 ≤ 256MB | P0 |
| TL-04 | 限流熔断与出网白名单 | 按调用方与工具设置 QPS/日配额，连续失败 N 次触发熔断告警；未声明出网的工具在代理层直接拦截 | P1 |

## M5 智能体编排与 DeepAgent 双模式引擎

| 编号 | 功能点 | 业务与工程规则 | 优先级 |
| --- | --- | --- | --- |
| AG-01 | 双模式创建与版本管理 | 支持创建 `workflow`（固定画布编排）与 `deep_agent`（多步自主规划）两类智能体；草稿/发布双态，版本号自增，支持回滚 | P0 |
| AG-02 | 可视化画布与编译器 | 支持 9 类节点（开始、LLM、知识检索、工具调用、自定义 Python 代码、条件分支、变量赋值、回复、结束）；后端将标准 JSON DSL 动态编译为 **LangGraph `StateGraph`** 执行 | P0 |
| AG-03 | DeepAgent 自主规划模式 | 基于 DeepAgents / LangGraph 规划子图，允许智能体对复杂任务（如投标方案草稿、跨库综合分析）自主拆解子任务、循环检索与调用工具，强制绑定最大步数上限（如 `max_steps=10`）与网关路由约束 | P0 |
| AG-04 | 实时调试追踪面板 | 支持 SSE 流式对话，右侧实时展示每个节点的耗时、输入输出、检索命中片段、路由模型（本地/云端）与 Token 消耗 | P0 |

## M6 数字员工与人工断点续跑

| 编号 | 功能点 | 业务与工程规则 | 优先级 |
| --- | --- | --- | --- |
| DE-01 | 岗位建模与任务派发 | 绑定智能体、职责、高风险升级条件与负责人；支持人工指派、Cron 定时与 Webhook 事件触发 | P1 |
| DE-02 | 断点挂起与站内审批续跑 | 基于 **LangGraph `PostgresSaver` Checkpointer** 持久化执行状态；命中高风险动作（对外发送、合同高风险、图纸下载）调用 `interrupt()` 挂起并生成**站内待办审批记录**（可选通过 `BaseNotifyAdapter` 同步推送至钉钉/飞书/企微/邮件）；负责人在站内待办中心点击“批准/修改意见”后，触发 `Command(resume=...)` 从断点自动续跑 | P0 |
| DE-03 | 工作台账与绩效 | 统计受理量、完成率、人工接管率、平均耗时与单位成本，支持按岗位导出 | P1 |

## M7 内部应用与工具市场

| 编号 | 功能点 | 业务与工程规则 | 优先级 |
| --- | --- | --- | --- |
| MK-01 | 四类上架物与自动校验 | 支持应用、工具、知识包、模板上架；提交前强制自动校验元数据完整性、依赖闭合、安全扫描及示例试跑通过 | P0 |
| MK-02 | 分级审批路由 | **一级直批（部门管理员）**：仅本部门可见、纯提示词模板或无内部工具/无代码节点/仅公开知识；**三级串行评审（信息化 → 安全合规 → 业务归口）**：跨部门可见、挂载内部工具、含自定义代码节点、或涉及内部/机密知识库 | P0 |
| MK-03 | 一键订阅与治理 | 市场分类检索、详情页（权限/依赖/版本/评分）、一键订阅至个人或部门空间；支持版本升级提示、5 星评价及 15 天提前公告下架机制 | P1 |

## M8 涉密区物理隔离与离线摆渡

| 编号 | 功能点 | 业务与工程规则 | 优先级 |
| --- | --- | --- | --- |
| AGP-01 | 气隙模式启动锁 | 配置 `AIRGAP_MODE=true` 启动时，强制隐藏云端模型入口、禁用所有外网请求并锁定 100% 本地模型路由 | P0 |
| AGP-02 | 离线加密摆渡包 | 办公区支持将指定知识包（原文件+元数据）或智能体 DSL 导出为 AES-256 加密 `.zls` 压缩包并生成 SHA-256 校验码；涉密区导入时先校验签名与哈希，解密入库并自动触发本地向量重建，全程留审计记录 | P1 |

## M9 运营后台与全链路审计

| 编号 | 功能点 | 业务与工程规则 | 优先级 |
| --- | --- | --- | --- |
| OPS-01 | 脱敏全链路审计 | 记录登录、权限变更、文档查阅/下载申请、工具调用、模型路由、市场审批与离线导入；日志留存 ≥ 12 个月，入出参自动 PII 脱敏，审计员只读 | P0 |
| OPS-02 | 运营与成本看板 | 展示活跃用户、调用量、本地/云端路由占比、部门 Token 成本、知识缺口处理率与市场复用率 | P1 |

---

# 第四部分 核心数据库 DDL（PostgreSQL 16 + pgvector）

> 以下 SQL 为核心表结构的确定性定义，AI 开发时应通过 Alembic 迁移生成，不得随意更改权限与隔离字段命名。

```sql
CREATE EXTENSION IF NOT EXISTS "uuid-ossp";
CREATE EXTENSION IF NOT EXISTS "vector";

-- 枚举类型定义
CREATE TYPE classification_level AS ENUM ('public', 'internal', 'confidential');
CREATE TYPE org_type AS ENUM ('hq', 'subsidiary', 'department');
CREATE TYPE doc_status AS ENUM ('processing', 'active', 'deprecated', 'failed');
CREATE TYPE agent_mode AS ENUM ('workflow', 'deep_agent');
CREATE TYPE review_level AS ENUM ('single_dept', 'three_tier');

-- 1. 组织架构表（集团-子公司-部门三级，默认本地维护，可选映射外部IM组织ID）
CREATE TABLE organizations (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    identity_provider VARCHAR(32) NOT NULL DEFAULT 'local', -- local/dingtalk/feishu/wecom/ldap
    external_org_id VARCHAR(128) UNIQUE,
    name VARCHAR(128) NOT NULL,
    org_type org_type NOT NULL,
    parent_id UUID REFERENCES organizations(id),
    subsidiary_id UUID REFERENCES organizations(id), -- 所属子公司ID，总部节点可为空
    monthly_token_budget BIGINT DEFAULT 0,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 2. 用户表（默认独立账号密码登录，可选关联外部SSO身份源）
CREATE TABLE users (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    username VARCHAR(64) UNIQUE NOT NULL,           -- 独立登录账号
    password_hash VARCHAR(255),                     -- bcrypt哈希（外部SSO用户可为空）
    identity_provider VARCHAR(32) NOT NULL DEFAULT 'local', -- local/dingtalk/feishu/wecom/ldap
    external_user_id VARCHAR(128) UNIQUE,           -- 可选外部SSO唯一ID
    employee_no VARCHAR(64) UNIQUE NOT NULL,        -- 工号，用于水印渲染
    name VARCHAR(64) NOT NULL,                      -- 姓名，用于水印渲染
    subsidiary_id UUID REFERENCES organizations(id),
    dept_id UUID REFERENCES organizations(id),
    role VARCHAR(32) NOT NULL,                      -- platform_admin/dept_admin/developer/user/auditor/de_owner
    clearance_level classification_level NOT NULL DEFAULT 'internal',
    is_hq_global_admin BOOLEAN NOT NULL DEFAULT FALSE, -- 总部全局管理员标识
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    token_version INT NOT NULL DEFAULT 1,           -- 离职/调岗时自增，立即失效旧JWT
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 3. 知识库与轻量DMS目录表
CREATE TABLE knowledge_bases (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    name VARCHAR(128) NOT NULL,
    description TEXT,
    subsidiary_id UUID REFERENCES organizations(id), -- NULL表示集团级
    dept_id UUID REFERENCES organizations(id),
    classification classification_level NOT NULL DEFAULT 'internal',
    owner_id UUID NOT NULL REFERENCES users(id),
    embedding_model VARCHAR(128) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 4. 文档与图纸主表（轻量DMS版本与废止管理）
CREATE TABLE documents (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    kb_id UUID NOT NULL REFERENCES knowledge_bases(id) ON DELETE CASCADE,
    folder_path VARCHAR(512) NOT NULL DEFAULT '/',
    title VARCHAR(256) NOT NULL,
    file_ext VARCHAR(32) NOT NULL,
    object_key VARCHAR(512) NOT NULL,               -- MinIO 对象路径
    file_hash VARCHAR(64) NOT NULL,                 -- SHA-256
    version VARCHAR(32) NOT NULL DEFAULT 'v1.0',
    status doc_status NOT NULL DEFAULT 'processing',
    classification classification_level NOT NULL,
    subsidiary_id UUID REFERENCES organizations(id),
    dept_id UUID REFERENCES organizations(id),
    is_drawing BOOLEAN NOT NULL DEFAULT FALSE,      -- 是否为工程图纸
    drawing_metadata JSONB DEFAULT '{}'::JSONB,     -- 图号、型号、工艺阶段等元数据
    allow_download BOOLEAN NOT NULL DEFAULT TRUE,   -- confidential默认FALSE
    uploaded_by UUID NOT NULL REFERENCES users(id),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 5. 文档切片与向量表（强制冗余权限字段支持单SQL Pre-filter）
CREATE TABLE document_chunks (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    doc_id UUID NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    kb_id UUID NOT NULL REFERENCES knowledge_bases(id) ON DELETE CASCADE,
    chunk_index INT NOT NULL,
    content TEXT NOT NULL,
    location_meta JSONB NOT NULL DEFAULT '{}'::JSONB, -- {"page": 3, "section": "4.2", "clause": "第12条"}
    embedding VECTOR(1024),                         -- 维数按所选本地Embedding模型配置
    subsidiary_id UUID,                             -- 冗余隔离字段
    dept_id UUID,                                   -- 冗余隔离字段
    classification classification_level NOT NULL,   -- 冗余密级字段
    doc_status doc_status NOT NULL DEFAULT 'active',-- 冗余状态，废止时同步更新
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX idx_chunks_acl ON document_chunks (subsidiary_id, dept_id, classification, doc_status);
CREATE INDEX idx_chunks_embedding ON document_chunks USING hnsw (embedding vector_cosine_ops);

-- 6. 知识缺口工单表（严格拒答时自动写入）
CREATE TABLE knowledge_gaps (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    kb_id UUID REFERENCES knowledge_bases(id),
    query_text TEXT NOT NULL,
    reason VARCHAR(32) NOT NULL,                    -- no_hit / deprecated_only / user_downvote
    asked_by UUID NOT NULL REFERENCES users(id),
    assignee_id UUID REFERENCES users(id),          -- 归口知识库负责人
    status VARCHAR(32) NOT NULL DEFAULT 'open',     -- open / resolved / ignored
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 7. 工具注册表（凭据加密托管）
CREATE TABLE tools (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    name VARCHAR(128) NOT NULL,
    domain VARCHAR(64) NOT NULL,                    -- hr/finance/erp/plm/crm/general
    protocol VARCHAR(32) NOT NULL,                  -- openapi / python_func / mcp
    schema_def JSONB NOT NULL,                      -- 入参出参 JSON Schema
    endpoint_url VARCHAR(512),
    requires_internet BOOLEAN NOT NULL DEFAULT FALSE,
    data_scope_desc TEXT NOT NULL,
    encrypted_credentials TEXT,                     -- AES-256-GCM 密文，严禁明文返回
    qps_limit INT NOT NULL DEFAULT 10,
    daily_quota INT NOT NULL DEFAULT 5000,
    owner_id UUID NOT NULL REFERENCES users(id),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 8. 智能体主表与版本快照表
CREATE TABLE agents (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    name VARCHAR(128) NOT NULL,
    description TEXT,
    mode agent_mode NOT NULL DEFAULT 'workflow',
    subsidiary_id UUID REFERENCES organizations(id),
    dept_id UUID REFERENCES organizations(id),
    owner_id UUID NOT NULL REFERENCES users(id),
    current_version_id UUID,
    status VARCHAR(32) NOT NULL DEFAULT 'draft',    -- draft / published / offline
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (dept_id, name)
);

CREATE TABLE agent_versions (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    agent_id UUID NOT NULL REFERENCES agents(id) ON DELETE CASCADE,
    version_no INT NOT NULL,
    dsl_json JSONB NOT NULL,                        -- 第五部分标准编排DSL或DeepAgent配置
    mounted_kb_ids UUID[] DEFAULT '{}',
    mounted_tool_ids UUID[] DEFAULT '{}',
    has_custom_code BOOLEAN NOT NULL DEFAULT FALSE, -- 是否含Python代码节点（影响市场审批级别）
    max_classification classification_level NOT NULL DEFAULT 'public',
    published_by UUID REFERENCES users(id),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (agent_id, version_no)
);

-- 9. 数字员工岗位与有状态任务表（关联LangGraph thread_id）
CREATE TABLE digital_employees (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    role_name VARCHAR(128) NOT NULL,
    agent_id UUID NOT NULL REFERENCES agents(id),
    trigger_config JSONB NOT NULL DEFAULT '{}'::JSONB, -- manual / cron / webhook
    escalation_rules JSONB NOT NULL DEFAULT '{}'::JSONB,
    owner_id UUID NOT NULL REFERENCES users(id),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE de_tasks (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    de_id UUID NOT NULL REFERENCES digital_employees(id),
    langgraph_thread_id VARCHAR(128) UNIQUE NOT NULL, -- 对应 LangGraph PostgresSaver thread_id
    trigger_source VARCHAR(32) NOT NULL,
    status VARCHAR(32) NOT NULL DEFAULT 'pending',  -- pending/running/waiting_human/completed/rejected/failed
    input_payload JSONB NOT NULL,
    interrupt_payload JSONB,                        -- 挂起时写入站内待办审批中心（及可选外部通知）的上下文
    human_decision JSONB,                           -- 审批人批准/修改意见
    output_result JSONB,
    human_takeover BOOLEAN NOT NULL DEFAULT FALSE,
    reviewer_id UUID REFERENCES users(id),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 10. 内部市场、分级评审与订阅表
CREATE TABLE marketplace_items (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    item_type VARCHAR(32) NOT NULL,                 -- app / tool / kb_pack / template
    ref_id UUID NOT NULL,
    version VARCHAR(32) NOT NULL,
    title VARCHAR(128) NOT NULL,
    summary TEXT NOT NULL,
    visibility VARCHAR(32) NOT NULL DEFAULT 'dept', -- dept / subsidiary / group
    review_level review_level NOT NULL,             -- single_dept / three_tier
    status VARCHAR(32) NOT NULL DEFAULT 'draft',    -- draft/pending_review/published/rejected/retired
    sample_test_passed BOOLEAN NOT NULL DEFAULT FALSE,
    owner_id UUID NOT NULL REFERENCES users(id),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE marketplace_reviews (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    item_id UUID NOT NULL REFERENCES marketplace_items(id) ON DELETE CASCADE,
    stage VARCHAR(32) NOT NULL,                     -- dept_admin / it_tech / security / business
    reviewer_id UUID REFERENCES users(id),
    decision VARCHAR(32) NOT NULL,                  -- approved / rejected
    comment TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE subscriptions (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    item_id UUID NOT NULL REFERENCES marketplace_items(id),
    subscriber_type VARCHAR(16) NOT NULL,           -- user / dept
    subscriber_id UUID NOT NULL,
    pinned_version VARCHAR(32) NOT NULL,
    status VARCHAR(16) NOT NULL DEFAULT 'active',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 11. 全链路脱敏审计与涉密离线包记录表
CREATE TABLE audit_logs (
    id BIGSERIAL PRIMARY KEY,
    trace_id VARCHAR(64) NOT NULL,
    user_id UUID REFERENCES users(id),
    subsidiary_id UUID,
    dept_id UUID,
    action_type VARCHAR(64) NOT NULL,               -- llm_call/kb_query/doc_preview/tool_call/market_review/airgap_import
    target_id VARCHAR(128),
    route_target VARCHAR(32),                       -- local_vllm / cloud_api / blocked_fail_closed
    masked_request JSONB,                           -- 强制PII脱敏后入库
    masked_response JSONB,
    prompt_tokens INT DEFAULT 0,
    completion_tokens INT DEFAULT 0,
    latency_ms INT DEFAULT 0,
    status VARCHAR(32) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX idx_audit_time_org ON audit_logs (created_at DESC, subsidiary_id, dept_id);

-- 12. 站内待办审批与通知表（独立平台内置审批闭环）
CREATE TABLE in_app_notifications (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    recipient_id UUID NOT NULL REFERENCES users(id),
    category VARCHAR(32) NOT NULL,                  -- de_approval / download_approval / market_review / gap_assigned
    ref_id UUID NOT NULL,
    title VARCHAR(256) NOT NULL,
    payload JSONB NOT NULL DEFAULT '{}'::JSONB,
    status VARCHAR(32) NOT NULL DEFAULT 'unread',   -- unread / read / handled
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX idx_notify_recipient ON in_app_notifications (recipient_id, status, created_at DESC);

CREATE TABLE airgap_packages (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    direction VARCHAR(16) NOT NULL,                 -- export / import
    package_name VARCHAR(256) NOT NULL,
    sha256_checksum VARCHAR(64) NOT NULL,
    manifest JSONB NOT NULL,
    operator_id UUID NOT NULL REFERENCES users(id),
    status VARCHAR(32) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
```

---

# 第五部分 智能体编排 JSON DSL 协议规范

> 前端 Vue Flow 画布导出的 JSON 必须严格遵循以下协议；后端 `agent_engine` 将该 JSON 动态编译为 LangGraph `StateGraph` 执行。

## 6. 核心约定

1. **变量插槽语法**：统一使用 `{{node_id.field_path}}`（如 `{{start.query}}`、`{{kb_1.chunks}}`、`{{code_1.result.risk_level}}`），系统内置只读上下文变量为 `{{sys.user_name}}`、`{{sys.subsidiary_id}}`、`{{sys.dept_id}}`。
2. **节点类型集合（9 类）**：`start`、`kb_retrieve`、`tool_call`、`code_python`、`llm`、`condition`、`assign`、`reply`、`end`。
3. **强制门控**：当 `kb_retrieve` 节点开启 `strict_no_hallucination: true` 且命中为空或仅命中废止版本时，自动输出 `hit_status = "miss"`，供下游 `condition` 节点走拒答与知识缺口入库分支。

## 7. 完整编排 DSL 示例（含检索、条件分支、代码沙箱与回复）

```json
{
  "dsl_version": "3.0",
  "mode": "workflow",
  "variables": [
    { "name": "risk_level", "type": "string", "default": "low" }
  ],
  "nodes": [
    {
      "id": "start",
      "type": "start",
      "position": { "x": 80, "y": 200 },
      "config": {
        "inputs": [
          { "name": "query", "type": "string", "required": true }
        ]
      }
    },
    {
      "id": "kb_1",
      "type": "kb_retrieve",
      "position": { "x": 320, "y": 200 },
      "config": {
        "kb_ids": ["uuid-kb-policy-001"],
        "top_k": 5,
        "score_threshold": 0.65,
        "strict_no_hallucination": true,
        "query_template": "{{start.query}}"
      }
    },
    {
      "id": "cond_1",
      "type": "condition",
      "position": { "x": 580, "y": 200 },
      "config": {
        "branches": [
          {
            "branch_id": "has_valid_hit",
            "expression": "kb_1.hit_status == 'valid'"
          },
          {
            "branch_id": "no_hit_or_deprecated",
            "expression": "default"
          }
        ]
      }
    },
    {
      "id": "code_1",
      "type": "code_python",
      "position": { "x": 840, "y": 100 },
      "config": {
        "timeout_sec": 5,
        "inputs": { "chunks": "{{kb_1.chunks}}" },
        "code": "def main(inputs):\n    titles = [c['doc_title'] for c in inputs['chunks']]\n    return {'doc_count': len(set(titles))}"
      }
    },
    {
      "id": "llm_1",
      "type": "llm",
      "position": { "x": 1100, "y": 100 },
      "config": {
        "model_tier": "auto_route",
        "temperature": 0.2,
        "system_prompt": "你是企业制度问答助手，仅依据检索片段作答并在每条结论后标注来源文档名与条款号。",
        "user_prompt": "问题：{{start.query}}\n检索片段：{{kb_1.chunks}}"
      }
    },
    {
      "id": "reply_hit",
      "type": "reply",
      "position": { "x": 1360, "y": 100 },
      "config": {
        "content_template": "{{llm_1.text}}",
        "attach_citations_from": "kb_1"
      }
    },
    {
      "id": "reply_miss",
      "type": "reply",
      "position": { "x": 840, "y": 320 },
      "config": {
        "content_template": "未在您有权查阅的有效知识库中找到相关条款，已自动登记至知识缺口清单并通知归口部门补充。",
        "record_knowledge_gap": true
      }
    },
    {
      "id": "end",
      "type": "end",
      "position": { "x": 1600, "y": 200 },
      "config": {}
    }
  ],
  "edges": [
    { "source": "start", "target": "kb_1" },
    { "source": "kb_1", "target": "cond_1" },
    { "source": "cond_1", "sourceHandle": "has_valid_hit", "target": "code_1" },
    { "source": "cond_1", "sourceHandle": "no_hit_or_deprecated", "target": "reply_miss" },
    { "source": "code_1", "target": "llm_1" },
    { "source": "llm_1", "target": "reply_hit" },
    { "source": "reply_hit", "target": "end" },
    { "source": "reply_miss", "target": "end" }
  ]
}
```

## 8. DeepAgent 自主规划模式配置规范

当 `mode == "deep_agent"` 时，`dsl_json` 使用声明式规划配置，由后端装配为 DeepAgents 规划循环（同样受 AI 网关 Fail-Closed 路由与权限上下文约束）：

```json
{
  "dsl_version": "3.0",
  "mode": "deep_agent",
  "planner_model_tier": "auto_route",
  "max_steps": 10,
  "enable_human_approval_on_high_risk": true,
  "system_instruction": "针对装备制造售前方案或跨部门综合调研任务，先拆解子任务清单，逐项调用授权知识库与内部工具收集依据，最后汇总带引用溯源的结构化文档。",
  "allowed_kb_ids": ["uuid-kb-policy-001", "uuid-kb-tech-002"],
  "allowed_tool_ids": ["uuid-tool-erp-stock", "uuid-tool-crm-contract"]
}
```

---

# 第六部分 权限与安全硬约束（AI 编码红线）

AI 在编写每一行代码时，必须严格遵守以下 6 条不可妥协的安全底线，且必须编写对应的自动化集成测试验证：

1. **数据库级权限前置过滤（零越权底线）**：
   - 所有检索 SQL 必须强制拼接以下逻辑（除非 `user.is_hq_global_admin == True`）：
     - `classification = 'public'`，或
     - `(subsidiary_id = user.subsidiary_id AND classification <= user.clearance_level AND (dept_id IS NULL OR dept_id = user.dept_id))`
   - 严禁先查全库再在 Python 内存里过滤，也严禁在无权时返回 `403 Forbidden` 泄露文档存在性——检索接口统一返回空列表并提示“未找到”。
2. **Fail-Closed 双路由铁律**：
   - 只要命中：`AIRGAP_MODE == True`、挂载库最高密级 `>= internal`、或文本命中敏感词/图纸编号正则（如 `r"[A-Z]{2,4}-\d{4,6}-[A-Z0-9]+"`），网关必须锁死本地模型。
   - 若本地推理接口超时或连接失败，必须抛出 `LocalModelUnavailableError` 并写入 `blocked_fail_closed` 审计日志，**绝不可 fallback 到云端 API**。
3. **无网沙箱隔离自定义代码**：
   - `code_python` 节点只能发送至独立 `sandbox-runner` 服务执行；主服务代码中禁止出现 `eval()`、`exec()`、`subprocess` 执行用户输入代码。
4. **工具双层鉴权防代理越权**：
   - 任何跨部门订阅的应用调用内部工具时，后端 `ToolExecutor` 必须解密系统凭据放入认证头，同时将当前请求人的 `UserContext`（`subsidiary_id`, `dept_id`, `clearance_level`）强注入查询参数或过滤条件，不允许使用工具创建者的身份绕过隔离。
5. **原文水印与机密禁下载**：
   - 预览接口返回受控预览流，前端 `WatermarkViewer` 使用防 DOM 删除监听（MutationObserver）渲染 `姓名 + 工号 + 时间戳` 全屏斜向水印；对 `classification == 'confidential'` 且未获审批的文档，后端下载接口必须直接拦截返回 `403`。
6. **出云 PII 自动脱敏与审计脱敏**：
   - 所有发往云端 API 的非敏请求和写入 `audit_logs` 的字段，必须统一经过 `pii_masker.mask_text()`，自动替换中国大陆手机号、18 位身份证号、邮箱及内部客户编码。

---

# 第七部分 外部系统与本地模型 Mock 适配器设计

平台默认采用**零外部 IM 依赖的独立运行架构**（内置本地账号体系 + 站内待办审批中心）；同时为企业级扩展与本地开发测试，将身份源、消息通知、本地推理与业务系统全部抽象为可插拔适配器（由 `.env` 中 `IDENTITY_PROVIDER=local|dingtalk|feishu|wecom|ldap` 与 `USE_MOCK_ADAPTERS=true|false` 控制）。

## 9. 适配器接口与 Mock 行为规范

| 适配器 | 抽象基类（`backend/app/adapters/`） | Mock 实现行为（开发与演示一键跑通） |
| --- | --- | --- |
| **身份与组织适配器** | `BaseIdentityAdapter`：`authenticate()`、`sync_org()`、`handle_org_event()` | **默认 `LocalIdentityAdapter`**：内置账号密码/JWT 登录 + 预置 4 类种子账号（总部全局管理员、子公司A机密研发、子公司B内部财务、审计员）+ 后台停用/离职实时触发 `token_version` 自增失效。<br>**可选企业插件**：`DingTalkIdentityAdapter`、`FeishuIdentityAdapter`、`WeComIdentityAdapter`、`LdapOidcAdapter`（按需启用，不侵入业务代码）。 |
| **审批与通知适配器** | `BaseNotifyAdapter`：`send_approval_notice()`、`handle_action_callback()` | **默认 `InAppNotifyAdapter`**：写入 `in_app_notifications` 站内待办审批中心，审批人在站内点批准/修改直接回调唤醒 LangGraph 断点。<br>**可选企业插件**：`DingTalkCardNotifyAdapter`、`FeishuCardNotifyAdapter`、`EmailNotifyAdapter`。 |
| **本地推理适配器** | `BaseLocalLLMAdapter`：`chat_completion()`、`embed_texts()` | 默认支持连接本地 Ollama / vLLM 或兼容测试端点；提供开关 `MOCK_LOCAL_GPU_DOWN=true` 模拟本地 GPU 宕机，用于自动化测试验证 **Fail-Closed 绝不切云端**。 |
| **企业业务工具适配器** | `BaseEnterpriseToolAdapter`：`query_erp_inventory()`、`get_crm_contract()`、`write_crm_review()` | 内置带有 `subsidiary_id` 标签的模拟 ERP 库存与 CRM 合同 JSON 数据集；执行时强制校验注入的 `UserContext`，演示跨部门订阅时的权限隔离效果。 |
| **涉密离线摆渡适配器** | `BaseAirgapTransferAdapter`：`export_encrypted_bundle()`、`import_encrypted_bundle()` | 使用本地共享卷 `./mock_ferry_media/` 模拟摆渡机介质，完整执行 AES-256 加密打包、SHA-256 校验与异地导入重建索引流程。 |

---

# 第八部分 7 天 AI 编程垂直切片交付计划

> 切忌将整份文档一次性丢给 AI 生成代码。请严格按以下 5 个垂直切片（Vertical Slices）逐日推进，每个切片结束必须跑通对应自动化测试后再进入下一切片。

| 切片与周期 | 目标模块 | 核心交付内容 | 自动化验收标准 |
| --- | --- | --- | --- |
| **Slice 0**<br>第 1 天 | 底座与 M1 | Docker Compose 一键启动（PG+pgvector、Redis、MinIO、FastAPI、Vue 3）；建表 Alembic 迁移；独立账号密码/JWT 登录（`LocalIdentityAdapter`）与 4 角色种子账号；前端用户端/管理端分权菜单；`UserContext` 与停用/离职实时失效机制 | 后台停用子公司 A 员工账号（或触发身份变更事件）后，旧 Token 在 1 秒内请求接口返回 `401` |
| **Slice 1**<br>第 2–3 天 | M2 + M3 | 轻量 DMS 目录/上传/版本/废止/图纸元数据；文档切分与 pgvector 混合检索；强权限 Pre-filter；水印预览器与机密禁下载；AI 网关双路由（Fail-Closed）与 PII 脱敏；严格拒答+知识缺口入库 | **UC-01 & UC-02 跑通**：同题不同子公司账号验证“无权返回未找到”；开启 `MOCK_LOCAL_GPU_DOWN=true` 验证敏感提问报错且云端零调用 |
| **Slice 2**<br>第 4–5 天 | M4 + M5 | 工具注册、AES-256 凭据托管、双层鉴权封装；无网 `sandbox-runner` 容器；Vue Flow 9 节点画布 + LangGraph DSL 动态编译器 + DeepAgent 自主规划模式 + 右侧 SSE 调试追踪面板 | 拖拽画布保存发布并单步调试；自定义代码节点尝试联网或读 `/etc/passwd` 被沙箱拦截 |
| **Slice 3**<br>第 6 天 | M6 + M7 | 数字员工岗位与任务队列；LangGraph `PostgresSaver` + `interrupt()` 挂起 + 站内待办审批中心点击唤醒续跑（预留外部通知插件接口）；内部市场自动校验、分级审批（单级/三级）与跨部门防越权订阅 | **UC-03 & UC-04 跑通**：合同高风险挂起后重启后端服务，点击批准仍能从断点完整续跑 |
| **Slice 4**<br>第 7 天 | M8 + M9 | `AIRGAP_MODE=true` 气隙模式验证；`.zls` 加密离线摆渡包导出/导入；脱敏审计日志查询与成本/知识缺口运营看板；端到端回归测试 | 导出知识包并校验 SHA-256 导入成功；审计日志中手机号/身份证全量掩码，审计员账号无法修改任何配置 |
