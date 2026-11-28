# 智域灵枢 v3.1 自动化验收报告

- 执行时间：2026-11-28 15:19:52
- 执行命令：`pytest backend/tests/e2e_acceptance/ -v`
- 运行形态：FastAPI ASGITransport + 真实 PostgreSQL 16（pgvector / tsvector / pg_trgm）
- 数据隔离：种子账号与演示文档复用；临时对象统一以 `E2E-` 前缀创建并在用例后清理

**汇总：PASS 19 / FAIL 0 / 共 19 项**

| 编号 | 验收项 | 状态 | 耗时(s) | 备注 |
| --- | --- | --- | --- | --- |
| U-02 | 制度问答命中切片、版本号与定位元数据 | PASS | 5.774 |  |
| U-03 | 机密文档水印预览 + 未审批下载 403 | PASS | 0.216 |  |
| U-04 | 子公司B越权检索空结果且不泄露 + 知识缺口 | PASS | 10.894 |  |
| U-05 | 废止文档严格拒答 + 知识缺口 | PASS | 2.385 |  |
| U-06 | 出云前 PII 脱敏（云端 Mock 与审计双校验） | PASS | 3.426 |  |
| U-07 | 工具双层鉴权与子公司数据隔离 | PASS | 0.217 |  |
| U-08 | 数字员工高风险挂起 + PostgresSaver 断点续跑 | PASS | 1.068 |  |
| D-01 | 9 节点 Workflow DSL 命中/拒答双分支 | PASS | 7.746 |  |
| D-02 | 无网沙箱拦截联网与读文件，主服务正常 | PASS | 0.366 |  |
| D-03 | DeepAgent 在 max_steps 内完成多步规划 | PASS | 79.875 |  |
| D-04 | 未通过示例试跑的上架申请被拒绝 | PASS | 0.212 |  |
| A-01 | 停用账号后旧 JWT 立即 401 | PASS | 0.233 |  |
| A-02 | Fail-Closed 503 + 云端零调用 + 审计落库 | PASS | 0.297 |  |
| A-03 | 市场 single_dept / three_tier 自动分级 | PASS | 0.309 |  |
| A-04 | AIRGAP 云端封禁 + .zls 篡改验签拒绝 | PASS | 13.861 |  |
| A-05 | 审计日志脱敏完整性（无 PII / 工具秘钥） | PASS | 0.250 |  |
| A-06 | 审计员所有写接口统一 403 | PASS | 0.420 |  |
| A-07 | AI 创建智能体返回合法 AgentDraftSchema | PASS | 2.956 |  |
| A-08 | AI 创建跨子公司不推荐他人机密知识库 | PASS | 2.313 |  |
