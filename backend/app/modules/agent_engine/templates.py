from __future__ import annotations

from typing import Any

DEFAULT_SYSTEM_PROMPT = (
    "你是企业制度与工艺问答助手，仅依据检索片段作答，并在每条结论后标注来源文档与条款。"
)

REJECT_TEXT = "未在您有权查阅的有效知识库中找到相关条款，已自动登记至知识缺口清单并通知归口部门补充。"


def workflow_dsl(
    kb_ids: list[str] | None = None,
    *,
    threshold: float = 0.55,
    system_prompt: str = DEFAULT_SYSTEM_PROMPT,
    name: str = "知识问答编排",
) -> dict[str, Any]:
    return {
        "dsl_version": "3.0",
        "name": name,
        "mode": "workflow",
        "variables": [{"name": "hit_status", "type": "string", "default": "miss"}],
        "nodes": [
            {
                "id": "start",
                "type": "start",
                "position": {"x": 80, "y": 200},
                "config": {"inputs": [{"name": "query", "type": "string", "required": True}]},
            },
            {
                "id": "kb_1",
                "type": "kb_retrieve",
                "position": {"x": 340, "y": 200},
                "config": {
                    "kb_ids": kb_ids or [],
                    "top_k": 5,
                    "score_threshold": threshold,
                    "strict_no_hallucination": True,
                    "query_template": "{{start.query}}",
                },
            },
            {
                "id": "cond_1",
                "type": "condition",
                "position": {"x": 620, "y": 200},
                "config": {
                    "branches": [
                        {"branch_id": "valid", "expression": "kb_1.hit_status == 'valid'"},
                        {"branch_id": "default", "expression": "default"},
                    ]
                },
            },
            {
                "id": "llm_1",
                "type": "llm",
                "position": {"x": 900, "y": 120},
                "config": {
                    "model_tier": "auto_route",
                    "temperature": 0.2,
                    "system_prompt": system_prompt,
                    "user_prompt": "问题：{{start.query}}\n检索片段：{{kb_1.chunks}}",
                },
            },
            {
                "id": "reply_hit",
                "type": "reply",
                "position": {"x": 1180, "y": 120},
                "config": {"content_template": "{{llm_1.text}}", "attach_citations_from": "kb_1"},
            },
            {
                "id": "reply_miss",
                "type": "reply",
                "position": {"x": 900, "y": 320},
                "config": {
                    "content_template": REJECT_TEXT,
                    "record_knowledge_gap": True,
                },
            },
            {"id": "end", "type": "end", "position": {"x": 1460, "y": 200}, "config": {}},
        ],
        "edges": [
            {"source": "start", "target": "kb_1"},
            {"source": "kb_1", "target": "cond_1"},
            {"source": "cond_1", "sourceHandle": "valid", "target": "llm_1"},
            {"source": "cond_1", "sourceHandle": "default", "target": "reply_miss"},
            {"source": "llm_1", "target": "reply_hit"},
            {"source": "reply_hit", "target": "end"},
            {"source": "reply_miss", "target": "end"},
        ],
    }


def deep_agent_dsl(
    kb_ids: list[str] | None = None, tool_ids: list[str] | None = None
) -> dict[str, Any]:
    return {
        "dsl_version": "3.0",
        "mode": "deep_agent",
        "planner_model_tier": "auto_route",
        "max_steps": 10,
        "enable_human_approval_on_high_risk": True,
        "system_instruction": (
            "针对装备制造售前方案或跨部门综合调研任务，先拆解子任务清单，逐项调用授权知识库与内部工具收集依据，"
            "最后汇总带引用溯源的结构化文档。"
        ),
        "allowed_kb_ids": kb_ids or [],
        "allowed_tool_ids": tool_ids or [],
    }


def empty_workflow_dsl(name: str = "未命名工作流") -> dict[str, Any]:
    """新建工作流的空白画布：默认包含开始与结束两个节点。"""
    return {
        "dsl_version": "3.0",
        "name": name,
        "mode": "workflow",
        "variables": [{"name": "query", "type": "string", "default": ""}],
        "nodes": [
            {
                "id": "start",
                "type": "start",
                "position": {"x": 120, "y": 200},
                "config": {"inputs": [{"name": "query", "type": "string", "required": True}]},
            },
            {
                "id": "end",
                "type": "end",
                "position": {"x": 520, "y": 200},
                "config": {"output_template": "{{start.query}}", "attach_citations": False},
            },
        ],
        "edges": [{"source": "start", "target": "end"}],
    }


def autonomous_dsl(
    system_prompt: str | None = None, kb_ids: list[str] | None = None
) -> dict[str, Any]:
    """自主规划模式（DeepAgent 引擎）的基础 DSL。"""
    dsl = deep_agent_dsl(kb_ids=kb_ids)
    if system_prompt:
        dsl["system_instruction"] = system_prompt
    return dsl


DEFAULT_DSL = workflow_dsl()
