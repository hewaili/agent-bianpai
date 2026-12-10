from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path

import pytest
import pytest_asyncio

from tests.e2e_acceptance.helpers import cleanup_e2e_artifacts

CASE_TITLES: dict[str, str] = {
    "U-02": "制度问答命中切片、版本号与定位元数据",
    "U-03": "机密文档水印预览 + 未审批下载 403",
    "U-04": "子公司B越权检索空结果且不泄露 + 知识缺口",
    "U-05": "废止文档严格拒答 + 知识缺口",
    "U-06": "出云前 PII 脱敏（云端 Mock 与审计双校验）",
    "U-07": "工具双层鉴权与子公司数据隔离",
    "U-08": "数字员工高风险挂起 + PostgresSaver 断点续跑",
    "D-01": "9 节点 Workflow DSL 命中/拒答双分支",
    "D-02": "无网沙箱拦截联网与读文件，主服务正常",
    "D-03": "DeepAgent 在 max_steps 内完成多步规划",
    "D-04": "未通过示例试跑的上架申请被拒绝",
    "A-01": "停用账号后旧 JWT 立即 401",
    "A-02": "Fail-Closed 503 + 云端零调用 + 审计落库",
    "A-03": "市场 single_dept / three_tier 自动分级",
    "A-04": "AIRGAP 云端封禁 + .zls 篡改验签拒绝",
    "A-05": "审计日志脱敏完整性（无 PII / 工具秘钥）",
    "A-06": "审计员所有写接口统一 403",
    "A-07": "AI 创建智能体返回合法 AgentDraftSchema",
    "A-08": "AI 创建跨子公司不推荐他人机密知识库",
    "A-09": "AI 工作流图安检拦截环路与越权知识库",
    "A-10": "AI 生成工作流可编译并通过试运行",
}

_CASE_RE = re.compile(r"test_(u\d{2}|d\d{2}|a\d{2})_", re.IGNORECASE)
_CASE_ORDER = list(CASE_TITLES)
_RESULTS: dict[str, tuple[str, float, str]] = {}


def _case_id(match: re.Match[str]) -> str:
    raw = match.group(1).upper()
    return f"{raw[0]}-{raw[1:]}"


@pytest_asyncio.fixture(autouse=True)
async def _cleanup_e2e():
    yield
    await cleanup_e2e_artifacts()


def pytest_runtest_logreport(report):  # noqa: ANN001
    """在用例执行时收集结果，避免终端汇总阶段 stats 已不可用。"""
    nodeid = report.nodeid.replace("\\", "/")
    if "e2e_acceptance/" not in nodeid:
        return
    match = _CASE_RE.search(report.nodeid)
    if not match:
        return
    case_id = _case_id(match)
    note = ""
    if report.failed:
        note = (report.longreprtext or "").strip().splitlines()[-1][:160]
    if report.when == "call":
        status = "PASS" if report.passed else ("SKIP" if report.skipped else "FAIL")
        _RESULTS[case_id] = (status, round(float(report.duration or 0), 3), note)
    elif report.when == "setup" and (report.failed or report.skipped):
        status = "ERROR" if report.failed else "SKIP"
        _RESULTS.setdefault(case_id, (status, 0.0, note))


def _collect_rows(terminalreporter) -> dict[str, tuple[str, float, str]]:  # noqa: ANN001
    return dict(_RESULTS)


def pytest_terminal_summary(terminalreporter, exitstatus, config):  # noqa: ANN001
    if getattr(config.option, "collectonly", False):
        return
    rows = _collect_rows(terminalreporter)
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    terminalreporter.write_sep("=", "智域灵枢 v3.1 自动化验收清单")
    terminalreporter.write_line(f"{'编号':<7}{'状态':<8}{'耗时(s)':<10}验收项")
    for case_id in _CASE_ORDER:
        status, duration, _note = rows.get(case_id, ("NOT RUN", 0.0, ""))
        terminalreporter.write_line(
            f"{case_id:<7}{status:<8}{duration:<10.3f}{CASE_TITLES[case_id]}"
        )
    passed = sum(1 for v in rows.values() if v[0] == "PASS")
    failed = sum(1 for v in rows.values() if v[0] in ("FAIL", "ERROR"))
    terminalreporter.write_line(f"合计：PASS {passed} / FAIL {failed} / 用例总数 {len(_CASE_ORDER)}")

    lines = [
        "# 智域灵枢 v3.1 自动化验收报告",
        "",
        f"- 执行时间：{now}",
        "- 执行命令：`pytest backend/tests/e2e_acceptance/ -v`",
        "- 运行形态：FastAPI ASGITransport + 真实 PostgreSQL 16（pgvector / tsvector / pg_trgm）",
        "- 数据隔离：种子账号与演示文档复用；临时对象统一以 `E2E-` 前缀创建并在用例后清理",
        "",
        f"**汇总：PASS {passed} / FAIL {failed} / 共 {len(_CASE_ORDER)} 项**",
        "",
        "| 编号 | 验收项 | 状态 | 耗时(s) | 备注 |",
        "| --- | --- | --- | --- | --- |",
    ]
    for case_id in _CASE_ORDER:
        status, duration, note = rows.get(case_id, ("NOT RUN", 0.0, ""))
        note = (note or "").replace("|", "\\|").replace("\n", " ")[:180]
        lines.append(
            f"| {case_id} | {CASE_TITLES[case_id]} | {status} | {duration:.3f} | {note} |"
        )
    report_path = Path(__file__).with_name("ACCEPTANCE_REPORT.md")
    report_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    terminalreporter.write_line(f"验收报告已写入：{report_path}")
