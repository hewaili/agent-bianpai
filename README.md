# 智域灵枢 LingShu Hub v3.1

企业私域智能体中枢平台（类 Coze 的编排能力 + 企业级权限 / 溯源 / 审计底座）。
按 `CLAUDE.md` 与 `docs/SPEC_v3.1.md` 实现，采用 **模块化单体 + 前后端分离 + 四端分权**。

## 已实现能力（可运行）

| 模块 | 能力 |
| --- | --- |
| M1 组织与认证 | 独立账号密码 + JWT；5 个种子账号；停用即时自增 `token_version` 吊销旧 JWT；审计员写接口统一 403 |
| M2 轻量 DMS | 知识库 / 上传解析 / Markdown 表格保留切片 / 版本废止 / 图纸元数据 / **原始内容向量 + jieba 全文双路索引** / pgvector+pg_trgm 混合召回 / RRF 融合 / 本地精排 / **SQL 级权限前置过滤** / 水印预览 / 机密禁下载 / 知识缺口 |
| M3 AI 网关 | Fail-Closed 双路由（气隙 / 内部以上密级 / 敏感词与图纸号正则锁本地）；本地不可用 **503 且零云端调用**；出云 PII 脱敏与审计 |
| M4 工具与沙箱 | 工具注册 / 凭据 AES-256-GCM 托管 / **双层鉴权强制注入 UserContext** / 独立无网 `sandbox-runner`（AST + 受限 builtins + 超时） |
| M5 编排引擎 | 9 类节点 DSL → **LangGraph StateGraph 动态编译**；SSE 事件（node_start / token / citation / trace / error / done）；DeepAgent 规划循环；版本与发布 |
| M6 数字员工 | **LangGraph PostgresSaver 断点持久化** + `interrupt()` 挂起 + 站内待办审批 + `Command(resume=...)` 跨实例续跑 |
| M7 内部市场 | 自动校验 / `single_dept` 与 `three_tier` 分级路由 / 三级串行审批 / 一键订阅 |
| M8 涉密摆渡 | AES-256 加密 `.zls` 导出 / SHA-256 验签导入 / 篡改拒绝 / 审计留痕 |
| M9 审计运营 | 全链路脱敏审计日志（手机号 / 身份证 / 邮箱 / 客户编号）、路由与 Token 统计、后台总览 |

前端按角色动态拆分四端（同一套 Vue 3 应用、独立路由树与布局）：

- **员工端** `/portal/*`：智能问答工作台、知识库与文档（只读水印预览）、站内待办、能力市场
- **开发工作室** `/studio/*`：Workflow 画布（Vue Flow）、DeepAgent 配置、工具测试台、数字员工
- **集团管理后台** `/admin/*`：运营总览、市场审批、组织账号、涉密摆渡、全链路审计
- **合规审计端** `/audit/*`：全站只读审计日志（写按钮物理隐藏，后端非 GET 统一 403）

## 技术栈

- 后端：Python 3.12 + FastAPI + Pydantic v2 + SQLAlchemy 2.0(asyncpg) + Alembic
- AI：LangGraph（StateGraph、PostgresSaver、interrupt/Command）+ LangChain Core
- 数据：PostgreSQL 16 + pgvector + Redis 7 + MinIO（开发默认本地对象存储适配器）
- 前端：Vue 3 `<script setup>` + TypeScript + Vite + Tailwind CSS + Element Plus + Vue Flow + Pinia + Vue Router 4
- 包管理：后端 **uv**；前端 npm；中间件 Docker Compose

## 目录结构

```text
lingshu-hub-trae-starter/
├── CLAUDE.md / docs/SPEC_v3.1.md        # 规范与原型（原型图/ui.html）
├── lingshu-hub-docker/                  # 全部容器与模型资产
│   ├── docker-compose.yml               # PG / BGE Embedding / 无网沙箱（Redis/MinIO 可选 profile）
│   ├── embedding-service/               # BGE-large-zh-v1.5 向量服务（uv + Dockerfile）
│   └── embedding/bge-large-zh-v1.5/     # 本地模型文件
├── db/lingshu_hub_v3.1_init.sql         # 17 张表 + 种子组织账号
├── backend/                             # uv 项目
│   ├── run.py                           # Windows 启动器（Selector 事件循环，psycopg 需要）
│   ├── alembic/                         # 迁移（0001_initial）
│   ├── app/{core,adapters,modules}/     # M1–M9 模块化单体
│   └── tests/                           # Slice 0–4 验收测试
├── sandbox-runner/                      # 独立无网 Python 执行器（Dockerfile + runner.py）
└── frontend/                            # Vue 3 四端应用
```

## 快速启动（三步）

端口已避让本机常见占用：PostgreSQL `5432`、BGE `8090`、沙箱 `8100`、后端 `8000`、前端 `5173`；Redis `6380`、MinIO `9010/9011` 为可选 profile。

```powershell
# 1) 依赖：PostgreSQL + 本地 BGE 向量 + 无网沙箱（仓库根目录，首次会构建镜像）
docker compose up -d
# 可选：docker compose --profile minio up -d minio
# 可选：docker compose --profile optional up -d redis

# 2) 后端（uv）
cd backend
uv sync
uv run alembic upgrade head                        # 0002：content_tsv + GIN 索引
uv run python -m app.scripts.reindex_embeddings     # 首次或切换 Embedding 模型后执行一次
uv run python run.py                                # 非 Windows 也可 uv run uvicorn app.main:app --port 8000

# 3) 前端（npm）
cd ..\frontend
npm install
npm run dev
```

说明：

- 根目录 `docker-compose.yml` 通过 `include` 引入 `lingshu-hub-docker/docker-compose.yml`，所以无需手动 `cd`。
- `docker compose up -d` 默认只拉起 `postgres / embedding / sandbox / sandbox-gateway`，不会拉 Redis 与 MinIO。
- 沙箱容器使用 `internal: true` 的独立网络，无外网出口；由 `sandbox-gateway`（socat）把宿主机 `8100` 转发进去，同时启用只读根文件系统、256MB 内存上限、`cap_drop: ALL`。
- 如果 8090/8100 已被旧的本地进程占用，先停掉旧进程再执行 compose；`docker compose ps` 可查看依赖健康状态。
- 停止依赖：`docker compose down`（数据卷保留，不会删库）。

> BGE 服务不可用时后端会自动熔断并回退哈希向量（30 秒重试），不会阻塞上传与检索；`/health` 的 `embedding` 字段可查看当前实际 provider。

## 模型配置（当前默认全部本地）

| 能力 | 模型 | 运行方式 | 关键配置 |
| --- | --- | --- | --- |
| 文本向量化 | `bge-large-zh-v1.5` | Docker `lingshu-embedding:8090` | `EMBEDDING_BASE_URL`、`LOCAL_EMBEDDING_MODEL` |
| 精排 | `bge-reranker-v2-m3` | Docker `lingshu-reranker:8091` | `RERANKER_BASE_URL`、`RERANK_SCORE_THRESHOLD=0.65` |
| 对话生成 | Ollama `qwen3.5:4b` | 本机 Ollama `11434` | `USE_MOCK_ADAPTERS=false`、`LOCAL_LLM_BASE_URL=http://127.0.0.1:11434/v1` |

- 模型文件分别放在 `lingshu-hub-docker/embedding/bge-large-zh-v1.5` 与 `.../bge-reranker-v2-m3`，compose 只读挂载，不会修改原文件。
- `qwen3.x` 默认开启思考模式，会只输出 `reasoning`、`content` 为空；`.env` 已设 `LOCAL_LLM_REASONING_EFFORT=none`，必要参数由 [client.py](file:///e:/项目/lingshu-hub-trae-starter/backend/app/adapters/llm/client.py) 注入 `reasoning_effort`。
- 安全路由不变：涉密/内部以上/敏感词或图纸号 → 本地 Ollama；普通公开问题 → “云端”路由。当前 `CLOUD_LLM_BASE_URL` 也指向本机 Ollama 便于本地演示，接入真实云端时替换地址、Key 与模型即可。
- 本地 Ollama 不可用时仍 Fail-Closed 返回 `503`，不会自动降级。
- 精排容器复用 embedding 镜像环境；若没有重排模型，可 `docker compose stop reranker` 并清空 `RERANKER_BASE_URL`，后端自动回退 Mock。

打开 `http://127.0.0.1:5173`，在登录页点击演示角色一键进入。

### 演示账号

| 账号 | 密码 | 角色 | 说明 |
| --- | --- | --- | --- |
| `admin_hq` | `Admin@123` | 平台管理员 | 总部全局可见，三端切换 |
| `dev_suba` | `Dev@123` | 业务开发者 | 子公司A 研发工艺部，机密级 |
| `fin_subb` | `Fin@123` | 普通员工 | 子公司B 财务部，内部级（用于验证跨子公司零越权） |
| `auditor_hq` | `Audit@123` | 审计员 | 全站只读，写接口 403 |
| `legal_hq` | `Legal@123` | 部门管理员 | 法务审批人，接收数字员工断点待办 |

> 种子账号仅当 `USE_MOCK_ADAPTERS=true` 时开放一键切换。数据库初始化后由后端启动脚本写入 bcrypt 哈希。

## 验收测试

```powershell
cd backend
uv run pytest -q
# 18 passed
```

覆盖：停用账号旧 JWT 立即 401、审计员写接口 403、子公司B 检索子公司A 机密返回“未找到”且非 403、`MOCK_LOCAL_GPU_DOWN` 下 503 且云端调用为 0、PII 出云与审计脱敏、DSL 命中/拒答双分支、代码节点联网被沙箱拦截、工具按子公司隔离、合同高风险 interrupt + PostgresSaver 续跑、三级审批上架、`.zls` 篡改验签拒绝、审计日志无明文手机号/身份证。

## 关键实现说明

- **权限前置**：检索 SQL 强制拼接 `public OR (subsidiary_id = :sub AND classification <= :clearance AND (dept_id IS NULL OR dept_id = :dept))`，无权统一空结果，不返回 403。
- **M2 双路索引（严禁混用）**：向量支路把**原始切片 content** 送入本地 BGE（OpenAI `/v1/embeddings`，1024 维）写 `embedding`；全文支路用 `jieba.cut_for_search` 分词后写 `to_tsvector('simple', ...)` 到 `content_tsv`（图号去连接符保证单一词元）。
- **M2 混合检索**：向量 HNSW Top-20 + 全文 `to_tsquery`/`pg_trgm` Top-20 → RRF（k=60）去重 → 本地 bge-reranker-v2-m3（缺省 Mock 精排）Top-5；最高分 `< 0.65` 或无有效命中/仅命中废止版本时严格拒答并写 `knowledge_gaps`。入口：`POST /api/v1/kb/search`。
- **M2 切片**：`MarkdownHeaderTextSplitter` 保留标题层级，Markdown 表格整块保护；超长正文使用 `RecursiveCharacterTextSplitter(500/80, length_function=len)`，未使用 tiktoken。
- **Fail-Closed**：聊天入口先做路由预检，敏感请求命中本地且 `MOCK_LOCAL_GPU_DOWN=true` 时直接 HTTP 503 并写 `blocked_fail_closed` 审计，云端调用计数为 0。
- **无网沙箱**：主 FastAPI 进程不出现 `eval/exec/subprocess`；代码节点统一 HTTP 调用 `sandbox-runner`，AST 禁止导入 `os/socket/subprocess/...`，受限 builtins，超时 ≤10s。
- **断点续跑**：数字员工在同步线程内使用 `PostgresSaver`（Windows 下 psycopg 不兼容 Proactor 事件循环，`run.py` 已切换 Selector），每次派发/续跑重建 Graph 实例，仍按 `thread_id` 恢复。
- **向量检索**：文档切片使用 `lingshu-hub-docker/embedding-service` 的 BGE-large-zh-v1.5（1024 维、归一化、查询侧带 BGE 检索指令前缀）；服务不可用时自动熔断回退哈希向量，保证离线可演示。
- **LLM Mock**：未配置真实模型端点时，本地/云端走可控 Mock 流式输出；配置 `.env` 中 `LOCAL_LLM_BASE_URL` / `CLOUD_LLM_BASE_URL` 即可切真实 OpenAI 兼容服务。

## 生产注意

- 替换 `JWT_SECRET_KEY`、`CREDENTIAL_AES_KEY`，关闭 `USE_MOCK_ADAPTERS`。
- `sandbox-runner` 生产用 Docker `network_mode: none`、只读根文件系统、内存 ≤256MB（见 `sandbox-runner/Dockerfile`）。
- 对象存储切换 MinIO；AI 网关接入 vLLM / 受控云端专属 API。
- 审计日志按 ≥12 个月留存策略归档。
