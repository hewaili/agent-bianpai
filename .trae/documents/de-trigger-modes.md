# 数字员工三种触发方式：手动派单 + 定时(Cron) + Webhook 事件

## Context

数字员工目前只有**手动派单**一种触发方式（`POST /api/v1/de/tasks`）。需要打通另外两种：
- **定时触发**：APScheduler 解析 Cron 表达式，按周期自动跑（如每天早上数据巡检）
- **事件触发**：带 HMAC-SHA256 签名校验的 Webhook，外部系统（如新合同上传）自动拉起任务

底层 `dispatch_task(db, de, payload, trigger_source, operator_id)`（service.py L151）已统一收口，三种方式只需复用；`trigger_config` 为 JSONB（models.py L283-293），**无需数据库迁移**。

## 实施方案

### 1. 后端依赖与调度器（新文件）

- [pyproject.toml](e:/项目/lingshu-hub-trae-starter/backend/pyproject.toml)：新增 `apscheduler>=3.10,<4`（3.x 的 `AsyncIOScheduler`，稳定版）
- 新建 `backend/app/modules/digital_employee/scheduler.py`：
  - 模块级 `AsyncIOScheduler` 单例（`job_defaults={"misfire_grace_time": 60, "coalesce": True}`）
  - `start_scheduler()` / `shutdown_scheduler()`：供 main.py lifespan 启停
  - `sync_scheduled_jobs()`：查询所有 `trigger_config->type == 'cron'` 且 `enabled != False` 的 DE，用 `scheduler.add_job(..., replace_existing=True)` 同步注册；job_id = `f"de-cron-{de.id}"`；DE 删除/改配置时移除
  - job 回调 `_run_scheduled(de_id)`：新开 `SessionLocal`，取 DE，以 `de.owner_id` 作为 operator、`trigger_config.input_payload`（可预设，默认 `{}`）作为输入，调 `dispatch_task(trigger_source="schedule")`；写审计（`user=None`，audit.py 已支持）
  - `validate_cron(expr)`：用 `CronTrigger.from_crontab(expr)` 校验表达式，非法抛 `AppError`

### 2. Webhook 事件触发（扩展 router.py）

- 新增 `POST /api/v1/de/webhook/{de_id}`（**免 JWT**，外部系统调用）：
  - 读取原始 body，校验 Header `X-Signature: sha256=<hex>`，即 `hmac.new(secret, raw_body, sha256).hexdigest()`；secret 取 `de.trigger_config["webhook_secret"]`
  - 验签失败：返回 401 + 写审计 `de_webhook_rejected`（含来源 IP）
  - 验签通过：以请求 JSON body 作为 `input_payload`，`de.owner_id` 作为 operator，调 `dispatch_task(trigger_source="webhook")`
- 新增 `GET /api/v1/de/{de_id}/webhook-info`（需 JWT，owner 或 platform_admin/dept_admin）：返回完整调用地址 + secret（便于前端展示复制）
- DE 创建时若 `trigger_config.type == "webhook"`：用 `secrets.token_hex(32)` 生成 secret 存入 trigger_config

### 3. 现有 API 扩展（router.py）

- `DECreate.trigger_config` 增加校验：`type ∈ {manual, cron, webhook}`；`cron` 类型必须带合法 `cron` 表达式（调 `validate_cron`）；`input_payload` 为可选预设 dict
- 创建/删除 DE 后调用 `sync_scheduled_jobs()` 增量同步调度器
- `trigger_source` 枚举扩展为 `manual / schedule / webhook`

### 4. 启动挂载（main.py）

- lifespan startup：`bootstrap()` 后调 `await start_scheduler()`（内部先 sync 一次已有 cron 任务）
- lifespan shutdown：`shutdown_scheduler()`

### 5. 前端（DigitalEmployeeView.vue + types.ts）

- [types.ts](e:/项目/lingshu-hub-trae-starter/frontend/src/api/types.ts) L183-190：`DigitalEmployeeItem.trigger_config` 结构化（`type / cron / input_payload / enabled`）
- [DigitalEmployeeView.vue](e:/项目/lingshu-hub-trae-starter/frontend/src/views/studio/DigitalEmployeeView.vue)：
  - 创建表单加「触发方式」el-select（手动 / 定时 / Webhook 事件）
  - 定时：Cron 表达式输入框 + 3 个常用模板快捷按钮（`0 8 * * *` 每天 8 点等）+ 预设巡检 payload 文本框
  - Webhook：创建成功后弹窗展示调用地址与密钥（一键复制）；岗位列表增加「查看 Webhook」入口
  - 岗位列表触发方式列显示 tag（手动=蓝 / 定时=绿 / Webhook=橙）

### 6. 测试（新建 backend/tests/test_de_triggers.py）

沿用 conftest 的 `client`/`auth` fixture 与 Mock 适配器模式：

1. **cron 校验**：非法表达式（`99 * * *`）创建返回 400；合法表达式创建成功且 `trigger_source` 链路可用
2. **定时触发**：直接调用 `_run_scheduled(de_id)`（不真等 cron）→ 产生 `DETask(trigger_source="schedule")` 且审计落库
3. **Webhook 验签**：无签名 401 / 错误签名 401 / 正确 HMAC 签名 200 且任务 `trigger_source="webhook"`；拒绝事件写审计
4. **调度器同步**：`sync_scheduled_jobs` 后 `scheduler.get_jobs()` 数量与 cron 类型 DE 一致；删除 DE 后 job 移除
5. **回归**：手动派单 + 高风险挂起 + resume 续跑不破坏

### 7. 验收（项目铁律）

- `uv run pytest tests/test_de_triggers.py -v` 全过
- `uv run pytest tests/e2e_acceptance/ -v` 全量 21 项回归通过
- 更新 `backend/tests/e2e_acceptance/ACCEPTANCE_REPORT.md`（可考虑追加 U-09 定时/Webhook 触发验收项）
- `npm run build` 前端构建通过

## 关键文件清单

| 文件 | 动作 |
|---|---|
| backend/app/modules/digital_employee/scheduler.py | 新建（调度器） |
| backend/app/modules/digital_employee/router.py | 修改（webhook 路由 + trigger_config 校验 + webhook-info） |
| backend/app/main.py | 修改（lifespan 挂调度器） |
| backend/pyproject.toml | 修改（+apscheduler） |
| frontend/src/views/studio/DigitalEmployeeView.vue | 修改（触发方式 UI） |
| frontend/src/api/types.ts | 修改（类型） |
| backend/tests/test_de_triggers.py | 新建（验收测试） |

## 验证方式

1. 后端单测：`cd backend && uv run pytest tests/test_de_triggers.py -v`
2. 全量回归：`uv run pytest tests/e2e_acceptance/ -v` → 21+ passed，更新验收报告
3. 手动端到端：启动后端后用 curl 模拟外部系统带签名调 Webhook → 站内待办/任务列表出现 `trigger_source="webhook"` 的任务
