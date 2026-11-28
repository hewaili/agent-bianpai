from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.deps import UserContext
from app.core.pii_masker import mask_obj
from app.core.response import AppError
from app.core.security import decrypt_secret, mask_secret
from app.db.models import Tool

# 内置企业系统模拟数据（带子公司/部门标签，用于演示双层鉴权隔离）
ERP_INVENTORY = [
    {"subsidiary": "10000000-0000-0000-0000-000000000002", "dept": None, "sku": "RV-320", "name": "RV-320 减速箱", "qty": 128},
    {"subsidiary": "10000000-0000-0000-0000-000000000002", "dept": None, "sku": "GB-118", "name": "GB-118 齿轮轴", "qty": 342},
    {"subsidiary": "10000000-0000-0000-0000-000000000003", "dept": None, "sku": "EV-210", "name": "EV-210 伺服电机", "qty": 56},
    {"subsidiary": "10000000-0000-0000-0000-000000000003", "dept": None, "sku": "PL-075", "name": "PL-075 行星架", "qty": 24},
]

CRM_CONTRACTS = [
    {"subsidiary": "10000000-0000-0000-0000-000000000002", "contract": "HT-2026-001", "customer": "华东重工", "amount": 1280000, "risk": "low"},
    {"subsidiary": "10000000-0000-0000-0000-000000000002", "contract": "HT-2026-014", "customer": "北方矿机", "amount": 4600000, "risk": "high"},
    {"subsidiary": "10000000-0000-0000-0000-000000000003", "contract": "HT-2026-032", "customer": "西域能源", "amount": 860000, "risk": "medium"},
    {"subsidiary": "10000000-0000-0000-0000-000000000003", "contract": "HT-2026-041", "customer": "南海装备", "amount": 2300000, "risk": "low"},
]


class ToolExecutor:
    """M4 工具双层鉴权：系统凭据由平台解密，业务过滤强制使用请求人实时权限。"""

    async def execute(
        self,
        db: AsyncSession,
        tool: Tool,
        user: UserContext,
        params: dict[str, Any],
    ) -> dict[str, Any]:
        if tool.requires_internet and settings.airgap_mode:
            raise AppError("气隙模式下禁止调用任何出网工具", code=403, status_code=403)

        credential_status = "无需凭据"
        if tool.encrypted_credentials:
            plain = decrypt_secret(tool.encrypted_credentials)  # 解密后仅注入认证头，不回传
            credential_status = mask_secret(plain)

        # 强制注入实时 UserContext 做业务数据过滤（禁止使用工具创建者身份）
        sub = str(user.subsidiary_id) if user.subsidiary_id else ""

        if tool.endpoint_url == "mock_erp_inventory":
            result = [r for r in ERP_INVENTORY if r["subsidiary"] == sub]
        elif tool.endpoint_url == "mock_crm_contract":
            result = [r for r in CRM_CONTRACTS if r["subsidiary"] == sub]
            if str(params.get("contract_no", "")).strip():
                result = [r for r in result if r["contract"] == params["contract_no"]]
        elif tool.endpoint_url == "mock_echo":
            result = {"echo": params, "scope": tool.data_scope_desc}
        else:
            result = {
                "note": "未配置真实内部系统端点，返回平台模拟结果集",
                "params": mask_obj(params),
            }

        return {
            "tool_id": str(tool.id),
            "tool_name": tool.name,
            "domain": tool.domain,
            "credential_status": credential_status,
            "injected_user_context": {
                "subsidiary_id": sub,
                "dept_id": str(user.dept_id) if user.dept_id else None,
                "clearance_level": user.clearance_level,
            },
            "row_count": len(result) if isinstance(result, list) else 1,
            "result": result,
        }


tool_executor = ToolExecutor()


def pick_mock_endpoint(tool_name: str) -> str:
    if "库存" in tool_name:
        return "mock_erp_inventory"
    if "合同" in tool_name:
        return "mock_crm_contract"
    return "mock_echo"


def uuid_or_none(value: str | None) -> uuid.UUID | None:
    try:
        return uuid.UUID(str(value)) if value else None
    except ValueError:
        return None
