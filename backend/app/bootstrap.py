from __future__ import annotations

import uuid

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.llm.embeddings import embed_texts
from app.adapters.storage import sha256_bytes, storage
from app.core.config import settings
from app.core.database import Base, SessionLocal, engine
from app.core.security import encrypt_secret, hash_password
from app.db.models import (
    Agent,
    AgentVersion,
    DigitalEmployee,
    Document,
    DocumentChunk,
    InAppNotification,
    KnowledgeBase,
    MarketplaceItem,
    ModelPricing,
    Organization,
    Tool,
    User,
)
from app.modules.agent_engine.templates import deep_agent_dsl, workflow_dsl
from app.modules.dms_kb.chunking import split_document
from app.modules.dms_kb.text_index import segment_for_index

HQ_ID = uuid.UUID("10000000-0000-0000-0000-000000000001")
SUB_A = uuid.UUID("10000000-0000-0000-0000-000000000002")
SUB_B = uuid.UUID("10000000-0000-0000-0000-000000000003")
DEPT_A_RD = uuid.UUID("10000000-0000-0000-0000-000000000011")
DEPT_B_FIN = uuid.UUID("10000000-0000-0000-0000-000000000012")

ADMIN_ID = uuid.UUID("20000000-0000-0000-0000-000000000001")
DEV_A_ID = uuid.UUID("20000000-0000-0000-0000-000000000002")
FIN_B_ID = uuid.UUID("20000000-0000-0000-0000-000000000003")
AUDITOR_ID = uuid.UUID("20000000-0000-0000-0000-000000000004")
LEGAL_ID = uuid.UUID("20000000-0000-0000-0000-000000000005")

SEEDS = [
    {
        "id": ADMIN_ID,
        "username": "admin_hq",
        "password": "Admin@123",
        "employee_no": "HQ-0001",
        "name": "张总",
        "subsidiary_id": None,
        "dept_id": HQ_ID,
        "role": "platform_admin",
        "clearance_level": "confidential",
        "is_hq_global_admin": True,
    },
    {
        "id": DEV_A_ID,
        "username": "dev_suba",
        "password": "Dev@123",
        "employee_no": "SUBA-2048",
        "name": "李工",
        "subsidiary_id": SUB_A,
        "dept_id": DEPT_A_RD,
        "role": "developer",
        "clearance_level": "confidential",
        "is_hq_global_admin": False,
    },
    {
        "id": FIN_B_ID,
        "username": "fin_subb",
        "password": "Fin@123",
        "employee_no": "SUBB-3109",
        "name": "王财务",
        "subsidiary_id": SUB_B,
        "dept_id": DEPT_B_FIN,
        "role": "user",
        "clearance_level": "internal",
        "is_hq_global_admin": False,
    },
    {
        "id": AUDITOR_ID,
        "username": "auditor_hq",
        "password": "Audit@123",
        "employee_no": "HQ-0882",
        "name": "赵审计",
        "subsidiary_id": None,
        "dept_id": HQ_ID,
        "role": "auditor",
        "clearance_level": "internal",
        "is_hq_global_admin": False,
    },
    {
        "id": LEGAL_ID,
        "username": "legal_hq",
        "password": "Legal@123",
        "employee_no": "HQ-0102",
        "name": "陈法务",
        "subsidiary_id": None,
        "dept_id": HQ_ID,
        "role": "dept_admin",
        "clearance_level": "internal",
        "is_hq_global_admin": False,
    },
]

POLICY_TEXT = """# 差旅与住宿报销管理制度（v2.0）

## 第一章 总则
本制度适用于集团总部及 12 家控股子公司的全体员工。各单位应本着真实、必要、节约的原则安排差旅活动，并按规定履行出差审批手续。

## 第二章 住宿标准
一线城市（北京、上海、广州、深圳）住宿标准为每人每晚 600 元；省会城市为每人每晚 450 元；其他城市为每人每晚 350 元。
子公司参照集团标准执行，可在不超过集团上限的前提下结合当地物价制定实施细则，并报集团财务中心备案。

## 第三章 交通标准
高铁二等座、经济舱机票可据实报销；市内交通优先使用公共交通，特殊情况需说明原因。

## 第四章 报销流程
员工应在出差结束后 15 个工作日内提交报销单，并附发票与出差审批单。财务咨询电话 13800138000，邮箱 finance@lingshu.com。
超标准住宿需提前提交书面说明并经部门负责人与财务负责人双重审批。
"""

PROCESS_TEXT = """# RV-3200 精密减速箱装配工艺卡（机密）（机密）

图号：RV-3200-2026-A01；适用机型：RV-3200 系列；工艺阶段：总装。

## 一、装配扭矩要求
输入端锁紧螺母拧紧扭矩为 120 N·m，输出端法兰螺栓扭矩为 85 N·m。必须使用校准合格的扭矩扳手，扭矩误差不得超过 ±5%。
扭矩扳手每班次开工前须进行零点校验，校验记录随工票归档。

## 二、齿轮副侧隙
齿轮副侧隙控制在 0.08–0.12 mm 之间，采用压铅法测量，测点沿圆周均布不少于 3 处。

## 三、检验要求
空载运行 30 分钟，轴承温升不超过 45℃；噪声不超过 78 dB(A)。检验合格后方可进入涂装工序。
"""

DRAWING_STANDARD_TEXT = """# 设备图纸编码与图号管理规范

## 一、图号编码规则
图号采用「产品代号-四位流水号-版本」结构，例如 HX-2048-A1 表示华辰 HX 系列第 2048 号图纸的 A1 版本。
所有图纸必须在标题栏标注图号、适用机型与工艺阶段，并登记至图纸元数据台账。

## 二、图纸与工艺卡关联
| 图号 | 适用机型 | 工艺阶段 | 关联工艺卡 |
| --- | --- | --- | --- |
| HX-2048-A1 | HX-2048 | 总装 | 工艺卡 HX-2048-2026-A01 |
| RV-3200-2026-A01 | RV-3200 | 总装 | 减速箱装配工艺卡 |

## 三、密级与下载
机密图纸仅允许带水印在线预览，下载需发起审批并全程留痕。
"""


FINANCE_B_TEXT = """# 子公司B 费用报销补充规定

## 一、市内交通
员工市内交通费每月限额 800 元，超出部分需部门负责人审批。

## 二、客户招待
客户招待须提前申请，单次不超过 2000 元。客户编号 KH-2026-001 的相关差旅费用需单独核算并附明细。

## 三、审批时效
报销单提交后 5 个工作日内完成审批，逾期需说明原因。
"""


async def bootstrap() -> None:
    async with engine.begin() as conn:
        for ext in ("uuid-ossp", "vector", "pg_trgm"):
            await conn.execute(text(f'CREATE EXTENSION IF NOT EXISTS "{ext}"'))
        try:
            await conn.run_sync(Base.metadata.create_all)
        except Exception as exc:  # noqa: BLE001
            print(f"[bootstrap] create_all 跳过（已由初始化 SQL 建表）：{exc}")

    async with SessionLocal() as db:
        await _seed_orgs(db)
        await _seed_users(db)
        await _seed_pricing(db)
        await _seed_demo(db)
        await db.commit()


# 常用模型默认单价（元/千Token）：本地部署免费，云端为官方参考价
DEFAULT_PRICING = [
    ("qwen2.5:14b", "ollama", 0, 0),
    ("qwen3.5:4b", "ollama", 0, 0),
    ("deepseek-chat", "deepseek", 0.002, 0.008),
    ("qwen-plus", "qwen", 0.0008, 0.002),
    ("gpt-4o-mini", "openai", 0.00105, 0.0042),
]


async def _seed_pricing(db: AsyncSession) -> None:
    existing = {p.model_name for p in (await db.execute(select(ModelPricing))).scalars().all()}
    for name, provider, in_price, out_price in DEFAULT_PRICING:
        if name in existing:
            continue
        db.add(
            ModelPricing(
                model_name=name,
                provider=provider,
                input_price_per_1k=in_price,
                output_price_per_1k=out_price,
            )
        )
    await db.flush()


async def _seed_orgs(db: AsyncSession) -> None:
    orgs = [
        (HQ_ID, "华辰控股集团总部", "hq", None, None),
        (SUB_A, "子公司A（精密传动基地）", "subsidiary", HQ_ID, SUB_A),
        (SUB_B, "子公司B（智能装备基地）", "subsidiary", HQ_ID, SUB_B),
        (DEPT_A_RD, "子公司A-研发工艺部", "department", SUB_A, SUB_A),
        (DEPT_B_FIN, "子公司B-财务部", "department", SUB_B, SUB_B),
    ]
    existing = {o.id for o in (await db.execute(select(Organization))).scalars().all()}
    for oid, name, otype, parent, sub in orgs:
        if oid in existing:
            continue
        db.add(
            Organization(
                id=oid, name=name, org_type=otype, parent_id=parent, subsidiary_id=sub
            )
        )
    await db.flush()


async def _seed_users(db: AsyncSession) -> None:
    for item in SEEDS:
        user = (
            await db.execute(select(User).where(User.username == item["username"]))
        ).scalar_one_or_none()
        if not user:
            db.add(
                User(
                    id=item["id"],
                    username=item["username"],
                    password_hash=hash_password(item["password"]),
                    employee_no=item["employee_no"],
                    name=item["name"],
                    subsidiary_id=item["subsidiary_id"],
                    dept_id=item["dept_id"],
                    role=item["role"],
                    clearance_level=item["clearance_level"],
                    is_hq_global_admin=item["is_hq_global_admin"],
                )
            )
        else:
            # 仅修复初始化 SQL 中的占位哈希，不重置停用状态与 token_version
            if not user.password_hash or user.password_hash.startswith("$2b$12$REPLACE"):
                user.password_hash = hash_password(item["password"])
    await db.flush()


async def _get_or_create_kb(
    db: AsyncSession,
    *,
    name: str,
    description: str,
    subsidiary_id: uuid.UUID | None,
    dept_id: uuid.UUID | None,
    classification: str,
    owner_id: uuid.UUID,
) -> KnowledgeBase:
    kb = (
        await db.execute(
            select(KnowledgeBase).where(
                KnowledgeBase.name == name, KnowledgeBase.subsidiary_id == subsidiary_id
            )
        )
    ).scalar_one_or_none()
    if kb:
        return kb
    kb = KnowledgeBase(
        name=name,
        description=description,
        subsidiary_id=subsidiary_id,
        dept_id=dept_id,
        classification=classification,
        owner_id=owner_id,
        embedding_model=settings.local_embedding_model,
    )
    db.add(kb)
    await db.flush()
    return kb


async def _seed_doc(
    db: AsyncSession,
    kb: KnowledgeBase,
    *,
    title: str,
    ext: str,
    content: str,
    classification: str,
    is_drawing: bool = False,
    drawing_metadata: dict | None = None,
    uploader: uuid.UUID = ADMIN_ID,
) -> Document:
    existing = (
        await db.execute(
            select(Document).where(Document.kb_id == kb.id, Document.title == title)
        )
    ).scalar_one_or_none()
    if existing:
        return existing
    data = content.encode("utf-8")
    object_key = f"kb/{kb.id}/{uuid.uuid4().hex}.{ext}"
    storage.save(object_key, data)
    doc = Document(
        kb_id=kb.id,
        title=title,
        file_ext=ext,
        object_key=object_key,
        file_hash=sha256_bytes(data),
        status="active",
        classification=classification,
        subsidiary_id=kb.subsidiary_id,
        dept_id=kb.dept_id,
        is_drawing=is_drawing,
        drawing_metadata=drawing_metadata or {},
        allow_download=classification != "confidential",
        uploaded_by=uploader,
    )
    db.add(doc)
    await db.flush()
    chunks = split_document(content)
    vectors = await embed_texts([c["content"] for c in chunks]) if chunks else []
    for i, ch in enumerate(chunks):
        db.add(
            DocumentChunk(
                doc_id=doc.id,
                kb_id=kb.id,
                chunk_index=i,
                content=ch["content"],
                content_tsv=func.to_tsvector("simple", segment_for_index(ch["content"])),
                location_meta=ch["location_meta"],
                embedding=vectors[i],
                subsidiary_id=kb.subsidiary_id,
                dept_id=kb.dept_id,
                classification=classification,
                doc_status="active",
            )
        )
    return doc


async def _seed_agent(
    db: AsyncSession,
    *,
    name: str,
    description: str,
    mode: str,
    dsl: dict,
    owner_id: uuid.UUID,
    subsidiary_id: uuid.UUID | None,
    dept_id: uuid.UUID | None,
    publish: bool = True,
    has_custom_code: bool = False,
    max_classification: str = "public",
) -> Agent:
    agent = (
        await db.execute(select(Agent).where(Agent.name == name))
    ).scalar_one_or_none()
    if agent:
        return agent
    agent = Agent(
        name=name,
        description=description,
        mode=mode,
        subsidiary_id=subsidiary_id,
        dept_id=dept_id,
        owner_id=owner_id,
        status="published" if publish else "draft",
    )
    db.add(agent)
    await db.flush()
    version = AgentVersion(
        agent_id=agent.id,
        version_no=1,
        dsl_json=dsl,
        mounted_kb_ids=_kb_ids(dsl),
        has_custom_code=has_custom_code,
        max_classification=max_classification,
        published_by=owner_id if publish else None,
    )
    db.add(version)
    await db.flush()
    agent.current_version_id = version.id
    return agent


def _kb_ids(dsl: dict) -> list[uuid.UUID]:
    ids: list[uuid.UUID] = []
    for node in dsl.get("nodes", []):
        for raw in node.get("config", {}).get("kb_ids", []) or []:
            ids.append(uuid.UUID(str(raw)))
    for raw in dsl.get("allowed_kb_ids", []) or []:
        ids.append(uuid.UUID(str(raw)))
    return ids


async def _seed_demo(db: AsyncSession) -> None:
    policy_kb = await _get_or_create_kb(
        db,
        name="集团制度库",
        description="集团总部统一发布的制度、流程与规范",
        subsidiary_id=None,
        dept_id=None,
        classification="public",
        owner_id=ADMIN_ID,
    )
    process_kb = await _get_or_create_kb(
        db,
        name="子公司A·精密传动工艺库",
        description="精密减速箱工艺卡与图纸元数据（机密，仅子公司A研发工艺部）",
        subsidiary_id=SUB_A,
        dept_id=DEPT_A_RD,
        classification="confidential",
        owner_id=DEV_A_ID,
    )
    finance_kb = await _get_or_create_kb(
        db,
        name="子公司B·财务制度库",
        description="子公司B费用报销与财务管理补充规定",
        subsidiary_id=SUB_B,
        dept_id=DEPT_B_FIN,
        classification="internal",
        owner_id=FIN_B_ID,
    )

    await _seed_doc(
        db, policy_kb, title="差旅与住宿报销管理制度", ext="md",
        content=POLICY_TEXT, classification="public",
    )
    await _seed_doc(
        db, policy_kb, title="设备图纸编码与图号管理规范", ext="md",
        content=DRAWING_STANDARD_TEXT, classification="public",
    )
    await _seed_doc(
        db, process_kb, title="RV-3200 精密减速箱装配工艺卡", ext="md",
        content=PROCESS_TEXT, classification="confidential", is_drawing=True,
        drawing_metadata={
            "drawing_no": "RV-3200-2026-A01",
            "model": "RV-3200",
            "phase": "总装",
            "applicable_machine": "RV-3200 系列",
            "process_card": "RV-3200-2026-A01",
        },
        uploader=DEV_A_ID,
    )
    await _seed_doc(
        db, finance_kb, title="子公司B 费用报销补充规定", ext="md",
        content=FINANCE_B_TEXT, classification="internal", uploader=FIN_B_ID,
    )

    erp_tool = (
        await db.execute(select(Tool).where(Tool.name == "ERP 库存查询工具"))
    ).scalar_one_or_none()
    if not erp_tool:
        erp_tool = Tool(
            name="ERP 库存查询工具",
            domain="erp",
            protocol="python_func",
            schema_def={"type": "object", "properties": {"sku": {"type": "string"}}},
            endpoint_url="mock_erp_inventory",
            requires_internet=False,
            data_scope_desc="按请求人所属子公司强制过滤库存数据，禁止跨子公司读取",
            encrypted_credentials=encrypt_secret("erp-prod-api-key-lingshu-2026"),
            owner_id=ADMIN_ID,
        )
        db.add(erp_tool)
        await db.flush()
    crm_tool = (
        await db.execute(select(Tool).where(Tool.name == "CRM 合同查询工具"))
    ).scalar_one_or_none()
    if not crm_tool:
        crm_tool = Tool(
            name="CRM 合同查询工具",
            domain="crm",
            protocol="python_func",
            schema_def={"type": "object", "properties": {"contract_no": {"type": "string"}}},
            endpoint_url="mock_crm_contract",
            requires_internet=False,
            data_scope_desc="按请求人所属子公司强制过滤合同数据",
            encrypted_credentials=encrypt_secret("crm-prod-api-key-lingshu-2026"),
            owner_id=ADMIN_ID,
        )
        db.add(crm_tool)
        await db.flush()

    policy_agent = await _seed_agent(
        db,
        name="制度问答助手",
        description="基于集团制度库的权限问答，带引用溯源与严格拒答",
        mode="workflow",
        dsl=workflow_dsl([str(policy_kb.id)], threshold=0.52),
        owner_id=DEV_A_ID,
        subsidiary_id=SUB_A,
        dept_id=DEPT_A_RD,
        max_classification="public",
    )
    process_agent = await _seed_agent(
        db,
        name="精密工艺问答（本地锁死）",
        description="子公司A机密工艺与图纸元数据问答，强制本地模型",
        mode="workflow",
        dsl=workflow_dsl(
            [str(process_kb.id)],
            threshold=0.5,
            system_prompt="你是精密传动工艺专家，只能依据机密工艺片段作答，禁止外推，并标注图号与工序。",
        ),
        owner_id=DEV_A_ID,
        subsidiary_id=SUB_A,
        dept_id=DEPT_A_RD,
        max_classification="confidential",
    )
    contract_agent = await _seed_agent(
        db,
        name="合同初审助手",
        description="合同条款初审与风险点识别（支持人工断点接管）",
        mode="deep_agent",
        dsl=deep_agent_dsl([str(policy_kb.id)], [str(crm_tool.id)]),
        owner_id=ADMIN_ID,
        subsidiary_id=SUB_A,
        dept_id=DEPT_A_RD,
    )

    de = (
        await db.execute(
            select(DigitalEmployee).where(DigitalEmployee.role_name == "合同初审数字员工")
        )
    ).scalar_one_or_none()
    if not de:
        db.add(
            DigitalEmployee(
                role_name="合同初审数字员工",
                agent_id=contract_agent.id,
                trigger_config={"type": "manual", "cron": ""},
                escalation_rules={"high_risk": "human_approval", "notify": "in_app"},
                owner_id=ADMIN_ID,
            )
        )

    market_policy = (
        await db.execute(
            select(MarketplaceItem).where(MarketplaceItem.title == "制度问答助手")
        )
    ).scalar_one_or_none()
    if not market_policy:
        db.add(
            MarketplaceItem(
                item_type="app",
                ref_id=policy_agent.id,
                title="制度问答助手",
                summary="按子公司与密级过滤的制度问答，自带引用溯源与知识缺口闭环。",
                visibility="subsidiary",
                review_level="single_dept",
                status="published",
                sample_test_passed=True,
                owner_id=DEV_A_ID,
            )
        )
    market_process = (
        await db.execute(
            select(MarketplaceItem).where(MarketplaceItem.title == "精密工艺问答（本地锁死）")
        )
    ).scalar_one_or_none()
    if not market_process:
        pending = MarketplaceItem(
            item_type="app",
            ref_id=process_agent.id,
            title="精密工艺问答（本地锁死）",
            summary="机密工艺知识包问答，强制本地推理，支持水印预览与禁下载。",
            visibility="group",
            review_level="three_tier",
            status="pending_review",
            sample_test_passed=True,
            owner_id=DEV_A_ID,
        )
        db.add(pending)
        await db.flush()
        admin = await db.get(User, ADMIN_ID)
        if admin:
            db.add(
                InAppNotification(
                    recipient_id=admin.id,
                    category="market_review",
                    ref_id=pending.id,
                    title=f"市场上架审批：{pending.title}（three_tier）",
                    payload={"item_id": str(pending.id), "review_level": "three_tier"},
                )
            )
    await db.flush()
