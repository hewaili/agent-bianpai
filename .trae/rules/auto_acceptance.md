---
alwaysApply: true
description: 每次修改后端或安全相关代码后自动运行端到端验收测试并更新验收报告
---

# 完工自动验收铁律（Auto-Acceptance Gate）

每次完成编码任务并准备向用户汇报前，只要本次改动涉及 `backend/`、`sandbox-runner/` 或数据库迁移脚本，**必须**在终端自动执行以下动作，严禁跳过或口头假设“应该通过”：

1. **自动跑端到端与安全红线套件**：
   - 在项目根目录或 `backend/` 下运行：`pytest backend/tests/e2e_acceptance/ -v`
   - 如果本次仅修改了单个模块且测试耗时较长，可先跑对应模块的单元测试，但最终汇报前必须确保全量 `e2e_acceptance` 套件跑通。
2. **失败禁止汇报完成（Self-Heal Loop）**：
   - 若出现任何 `FAILED` 或 `ERROR`，**必须自行根据报错日志修复代码或排查测试环境并重跑**，直到全部用例通过（最多自修复 3 轮；若因外部服务如本地 Ollama/Docker 未启动导致无法执行，必须如实说明原因，严禁伪造通过）。
3. **强制同步验收报告**：
   - 测试全部通过后，确认 `backend/tests/e2e_acceptance/ACCEPTANCE_REPORT.md` 已更新为本次最新时间戳与各编号（`U-02`～`A-06`）的 PASS 状态。
4. **最终回复格式要求**：
   - 回复用户时，必须附上本次实测命令、通过率（如 `17 passed`）以及变更影响的验收项状态摘要。