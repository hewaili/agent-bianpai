const pptxgen = require("pptxgenjs");

const pres = new pptxgen();
pres.layout = "LAYOUT_16x9";
pres.author = "LingShu Team";
pres.title = "智域灵枢 · 企业私域智能体中枢平台项目汇报";

// ============================================================
// SLIDE DIMENSIONS
// ============================================================
const SLIDE_W = 10;
const SLIDE_H = 5.625;
const MARGIN = 0.5;
const CONTENT_X = MARGIN;
const CONTENT_Y = MARGIN;
const CONTENT_W = SLIDE_W - 2 * MARGIN;
const CONTENT_H = SLIDE_H - 2 * MARGIN;

// ============================================================
// PALETTE  Teal Trust
// ============================================================
const DARK = "0B3C42";
const DARK2 = "0E4A52";
const PRIMARY = "028090";
const SECONDARY = "00A896";
const ACCENT = "02C39A";
const LIGHT_BG = "F4FAF9";
const CARD = "FFFFFF";
const TEXT = "1F2937";
const MUTED = "5B7378";
const RED = "B54234";
const RED_BG = "FBF1EF";
const AMBER = "B45309";
const GREEN = "0B7A5E";

const TITLE_FONT = "SimSun";
const BODY_FONT = "Microsoft YaHei";

const SHADOW = { type: "outer", blur: 4, offset: 2, color: "000000", opacity: 0.18 };

// ============================================================
// CONTAINER SYSTEM
// ============================================================
function createVirtualNode(type, data, parentX = 0, parentY = 0) {
  const opts = data.opts || {};
  const node = {
    type, data,
    absX: parentX + (opts.x || 0),
    absY: parentY + (opts.y || 0),
    w: opts.w || 0, h: opts.h || 0,
    children: []
  };
  node.addShape = function (shapeType, o = {}) {
    const child = createVirtualNode("shape", { shapeType, opts: o }, node.absX, node.absY);
    node.children.push(child);
    return child;
  };
  node.addText = function (text, o = {}) {
    const child = createVirtualNode("text", { text, opts: { fit: "shrink", ...o } }, node.absX, node.absY);
    node.children.push(child);
    return child;
  };
  node.addImage = function (o = {}) {
    const child = createVirtualNode("image", { opts: o }, node.absX, node.absY);
    node.children.push(child);
    return child;
  };
  node.addTable = function (tableData, o = {}) {
    const child = createVirtualNode("table", { tableData, opts: o }, node.absX, node.absY);
    node.children.push(child);
    return child;
  };
  return node;
}

function flattenNode(node, realSlide) {
  const absOpts = { ...node.data.opts, x: node.absX, y: node.absY };
  if (node.type === "shape") realSlide.addShape(node.data.shapeType, absOpts);
  else if (node.type === "text") realSlide.addText(node.data.text, absOpts);
  else if (node.type === "image") realSlide.addImage(absOpts);
  else if (node.type === "table") realSlide.addTable(node.data.tableData, absOpts);
  node.children.forEach((c) => flattenNode(c, realSlide));
}

const originalAddSlide = pres.addSlide.bind(pres);
pres.addSlide = function (options) {
  const realSlide = originalAddSlide(options);
  const virtualSlide = {
    children: [],
    _realSlide: realSlide,
    set background(val) { realSlide.background = val; },
    get background() { return realSlide.background; },
    addShape(shapeType, o = {}) {
      const n = createVirtualNode("shape", { shapeType, opts: o }, 0, 0);
      this.children.push(n);
      return n;
    },
    addText(text, o = {}) {
      const n = createVirtualNode("text", { text, opts: { fit: "shrink", ...o } }, 0, 0);
      this.children.push(n);
      return n;
    },
    addImage(o = {}) {
      const n = createVirtualNode("image", { opts: o }, 0, 0);
      this.children.push(n);
      return n;
    },
    addTable(tableData, o = {}) {
      const n = createVirtualNode("table", { tableData, opts: o }, 0, 0);
      this.children.push(n);
      return n;
    },
    addChart(chartType, data, o = {}) {
      realSlide.addChart(chartType, data, o);
    },
    render() {
      this.children.forEach((c) => flattenNode(c, realSlide));
    }
  };
  return virtualSlide;
};

// ============================================================
// HELPERS
// ============================================================
let pageNo = 0;

function newSlide(dark = false) {
  const s = pres.addSlide();
  s.background = { color: dark ? DARK : LIGHT_BG };
  return s;
}

function titleBar(s, title, subtitle, fontSize = 26) {
  pageNo += 1;
  s.addShape(pres.shapes.RECTANGLE, {
    x: CONTENT_X, y: 0.42, w: 0.09, h: 0.52, fill: { color: ACCENT }
  });
  s.addText(title, {
    x: CONTENT_X + 0.22, y: 0.32, w: 7.5, h: 0.72,
    fontSize, fontFace: TITLE_FONT, bold: true, color: TEXT,
    charSpacing: 1.5, valign: "middle", margin: 0
  });
  if (subtitle) {
    s.addText(subtitle, {
      x: CONTENT_X + 0.24, y: 0.98, w: 8.2, h: 0.34,
      fontSize: 11.5, fontFace: BODY_FONT, color: MUTED, valign: "top", margin: 0
    });
  }
  s.addShape(pres.shapes.ROUNDED_RECTANGLE, {
    x: SLIDE_W - 1.0, y: 0.42, w: 0.52, h: 0.34,
    fill: { color: PRIMARY }, rectRadius: 0.08
  });
  s.addText(String(pageNo).padStart(2, "0"), {
    x: SLIDE_W - 1.0, y: 0.42, w: 0.52, h: 0.34,
    fontSize: 11, fontFace: BODY_FONT, bold: true, color: "FFFFFF",
    align: "center", valign: "middle", margin: 0
  });
}

function card(s, x, y, w, h, fill = CARD, borderColor = "D8E8E5") {
  return s.addShape(pres.shapes.RECTANGLE, {
    x, y, w, h, fill: { color: fill },
    line: { color: borderColor, width: 0.75 }, shadow: SHADOW
  });
}

function iconCircle(s, x, y, d, ch, bgColor, fontSize = 15) {
  const c = s.addShape(pres.shapes.OVAL, { x, y, w: d, h: d, fill: { color: bgColor } });
  c.addText(ch, {
    x: 0, y: 0, w: d, h: d, fontSize, fontFace: BODY_FONT, bold: true,
    color: "FFFFFF", align: "center", valign: "middle", margin: 0
  });
  return c;
}

function tag(s, x, y, w, label, color) {
  const t = s.addShape(pres.shapes.ROUNDED_RECTANGLE, {
    x, y, w, h: 0.28, fill: { color }, rectRadius: 0.12
  });
  t.addText(label, {
    x: 0, y: 0, w, h: 0.28, fontSize: 9.5, fontFace: BODY_FONT, bold: true,
    color: "FFFFFF", align: "center", valign: "middle", margin: 0
  });
  return t;
}

// ============================================================
// SLIDE 1  COVER
// ============================================================
{
  const s = newSlide(true);
  s.addShape(pres.shapes.OVAL, { x: 8.05, y: 0.22, w: 1.55, h: 1.55, fill: { color: DARK2 } });
  s.addShape(pres.shapes.OVAL, { x: 8.62, y: 0.78, w: 0.62, h: 0.62, fill: { color: PRIMARY, transparency: 45 } });
  s.addShape(pres.shapes.OVAL, { x: 0.28, y: 4.6, w: 0.88, h: 0.88, fill: { color: DARK2 } });
  s.addShape(pres.shapes.OVAL, { x: 0.75, y: 5.02, w: 0.36, h: 0.36, fill: { color: ACCENT, transparency: 55 } });

  s.addShape(pres.shapes.RECTANGLE, { x: 0.9, y: 1.62, w: 0.12, h: 1.1, fill: { color: ACCENT } });
  s.addText("智域灵枢 LingShu Hub v3.1", {
    x: 1.2, y: 1.5, w: 8.2, h: 1.0, fontSize: 40, fontFace: TITLE_FONT, bold: true,
    color: "FFFFFF", charSpacing: 2.5, margin: 0, valign: "middle"
  });
  s.addText("企业私域智能体中枢平台 · 项目汇报", {
    x: 1.22, y: 2.62, w: 8, h: 0.5, fontSize: 19, fontFace: TITLE_FONT,
    color: "9ED9CE", charSpacing: 1, margin: 0
  });

  const stats = [
    ["8,600", "服务人员规模"],
    ["12 + 1", "子公司 + 集团总部"],
    ["21 / 21", "安全验收全部通过"]
  ];
  stats.forEach(([v, l], i) => {
    const x = 1.2 + i * 2.6;
    const c = s.addShape(pres.shapes.RECTANGLE, {
      x, y: 3.5, w: 2.3, h: 1.05, fill: { color: DARK2 },
      line: { color: PRIMARY, width: 0.75 }
    });
    c.addText(v, {
      x: 0, y: 0.12, w: 2.3, h: 0.5, fontSize: 22, fontFace: TITLE_FONT, bold: true,
      color: ACCENT, align: "center", margin: 0
    });
    c.addText(l, {
      x: 0, y: 0.62, w: 2.3, h: 0.32, fontSize: 10.5, fontFace: BODY_FONT,
      color: "C7E5DF", align: "center", margin: 0
    });
  });

  s.addText("高端装备制造集团 · 私域部署 · 2026 年 12 月", {
    x: 1.22, y: 4.95, w: 7, h: 0.35, fontSize: 11, fontFace: BODY_FONT,
    color: "7FA8A4", margin: 0
  });
  s.render();
}

// ============================================================
// SLIDE 2  TOC
// ============================================================
{
  const s = newSlide();
  titleBar(s, "汇报目录");
  const items = [
    ["01", "项目背景", "业务痛点与建设目标"],
    ["02", "总体架构", "模块化单体与技术栈"],
    ["03", "功能全景", "四端视角 · 九大模块"],
    ["04", "安全与验收", "六条红线 · 21 项验收"],
    ["05", "新增亮点", "AI 一键生成 · 成本管控"]
  ];
  items.forEach(([num, t, d], i) => {
    const y = 1.28 + i * 0.82;
    const c = card(s, CONTENT_X, y, CONTENT_W, 0.68);
    c.addShape(pres.shapes.RECTANGLE, { x: 0, y: 0, w: 0.08, h: 0.68, fill: { color: i % 2 === 0 ? PRIMARY : SECONDARY } });
    c.addText(num, {
      x: 0.3, y: 0, w: 0.8, h: 0.68, fontSize: 24, fontFace: TITLE_FONT, bold: true,
      color: PRIMARY, valign: "middle", margin: 0
    });
    c.addText(t, {
      x: 1.2, y: 0, w: 2.6, h: 0.68, fontSize: 17, fontFace: BODY_FONT, bold: true,
      color: TEXT, valign: "middle", margin: 0
    });
    c.addText(d, {
      x: 4.0, y: 0, w: 4.8, h: 0.68, fontSize: 12, fontFace: BODY_FONT,
      color: MUTED, valign: "middle", align: "right", margin: 0
    });
  });
  s.render();
}

// ============================================================
// SLIDE 3  背景
// ============================================================
{
  const s = newSlide();
  titleBar(s, "项目背景：五大业务痛点", "为什么需要私域智能体中枢 —— 知识分散、涉密不出云、子公司隔离、AI 不可信、无外部 IM");
  const pains = [
    ["散", "知识资产分散", "制度、工艺、图纸散落各部门，经验难沉淀，查一份规程靠打电话"],
    ["密", "数据不敢上云", "装备图纸与工艺参数涉核心机密，要求涉密不出云、出云必脱敏"],
    ["墙", "子公司权限墙", "12 家子公司严禁越权查阅，权限必须在数据库层强制隔离"],
    ["幻", "AI 不可信", "通用大模型一本正经胡说，业务要求查不到就明确拒答"],
    ["网", "内网无 IM", "内网环境不能依赖钉钉/飞书，需独立账号与站内审批待办"]
  ];
  const positions = [
    [CONTENT_X, 1.5], [CONTENT_X + 3.05, 1.5], [CONTENT_X + 6.1, 1.5],
    [CONTENT_X + 1.5, 3.42], [CONTENT_X + 4.55, 3.42]
  ];
  pains.forEach(([ch, t, d], i) => {
    const [x, y] = positions[i];
    const c = card(s, x, y, 2.9, 1.76);
    iconCircle(c, 0.22, 0.22, 0.5, ch, i % 2 === 0 ? PRIMARY : SECONDARY, 16);
    c.addText(t, {
      x: 0.86, y: 0.24, w: 1.9, h: 0.46, fontSize: 14, fontFace: BODY_FONT, bold: true,
      color: TEXT, valign: "middle", margin: 0
    });
    c.addText(d, {
      x: 0.24, y: 0.82, w: 2.44, h: 0.86, fontSize: 10.5, fontFace: BODY_FONT,
      color: MUTED, valign: "top", margin: 0, fit: "none"
    });
  });
  s.render();
}

// ============================================================
// SLIDE 4  架构
// ============================================================
{
  const s = newSlide();
  titleBar(s, "总体架构：模块化单体", "模块间只走 Service 接口、严禁互查私有表 —— 兼顾交付效率与未来演进");

  const LX = CONTENT_X, LW = 6.0;
  const layers = [
    ["前端层", "Vue 3 · TypeScript · Element Plus · Vue Flow 画布 · Pinia", PRIMARY],
    ["接入层", "FastAPI · JWT 鉴权 · 统一响应封装 · SSE 流式", SECONDARY],
    ["业务模块层", "认证组织 / 知识DMS / AI网关 / 工具沙箱 / 智能体引擎 / 数字员工 / 市场 / 摆渡 / 审计", DARK],
    ["数据层", "PostgreSQL 16 (pgvector) · Redis · MinIO 对象存储", PRIMARY]
  ];
  layers.forEach(([name, desc, color], i) => {
    const y = 1.42 + i * 0.98;
    const c = s.addShape(pres.shapes.RECTANGLE, {
      x: LX, y, w: LW, h: 0.8, fill: { color }, shadow: SHADOW
    });
    c.addText(name, {
      x: 0.18, y: 0, w: 1.15, h: 0.8, fontSize: 13.5, fontFace: BODY_FONT, bold: true,
      color: "FFFFFF", valign: "middle", margin: 0
    });
    c.addText(desc, {
      x: 1.45, y: 0, w: LW - 1.6, h: 0.8, fontSize: 10.5, fontFace: BODY_FONT,
      color: "E3F6F1", valign: "middle", margin: 0, fit: "none"
    });
    if (i < layers.length - 1) {
      s.addShape(pres.shapes.LINE, {
        x: LX + LW / 2, y: y + 0.8, w: 0, h: 0.18,
        line: { color: "8AA8A5", width: 1.5, endArrowType: "triangle" }
      });
    }
  });

  const RX = CONTENT_X + 6.3, RW = CONTENT_W - 6.3;
  const right = card(s, RX, 1.42, RW, 2.32);
  right.addText("关键设计", {
    x: 0.2, y: 0.14, w: 2, h: 0.34, fontSize: 13, fontFace: BODY_FONT, bold: true,
    color: PRIMARY, margin: 0
  });
  right.addText([
    { text: "AI 内核：LangGraph + DeepAgents", options: { bullet: true, breakLine: true, bold: true } },
    { text: "PostgresSaver 断点持久化，审批后续跑", options: { bullet: true, breakLine: true, indentLevel: 1 } },
    { text: "沙箱：无网 Docker 容器", options: { bullet: true, breakLine: true, bold: true } },
    { text: "network_mode: none · 只读 FS · ≤256MB · ≤10s", options: { bullet: true, breakLine: true, indentLevel: 1 } },
    { text: "去 IM 强绑定：可插拔身份适配器", options: { bullet: true, bold: true } }
  ], {
    x: 0.2, y: 0.52, w: RW - 0.4, h: 1.7, fontSize: 10.5, fontFace: BODY_FONT,
    color: TEXT, paraSpaceAfter: 4, margin: 0, fit: "none"
  });
  const deploy = card(s, RX, 3.9, RW, 1.42, "E8F7F3");
  deploy.addText("一键部署", {
    x: 0.2, y: 0.12, w: 2, h: 0.3, fontSize: 13, fontFace: BODY_FONT, bold: true,
    color: GREEN, margin: 0
  });
  deploy.addText("Docker Compose 拉起全套依赖；\n后端 Python 3.12 + FastAPI；\n前端 Vite 构建，四类角色一套应用。", {
    x: 0.2, y: 0.46, w: RW - 0.4, h: 0.9, fontSize: 10.5, fontFace: BODY_FONT,
    color: TEXT, margin: 0, fit: "none"
  });
  s.render();
}

// ============================================================
// SLIDE 5  员工端
// ============================================================
{
  const s = newSlide();
  titleBar(s, "功能全景 · 员工端", "普通员工：查得到、答得准、看得见水印、等得起审批");
  const feats = [
    ["问", "智能问答工作台", "SSE 流式对话，实时展示引用来源（文档名+版本+定位）；无命中时标准拒答文案，绝不编造", PRIMARY],
    ["办", "站内待办中心", "数字员工执行到审批节点自动挂起并推送待办，批准/退回后从断点续跑", SECONDARY],
    ["库", "知识库与 DMS", "只读水印预览（姓名+工号+时间戳，前端防删除）；机密文档未审批下载直接 403", PRIMARY],
    ["市", "内部能力市场", "浏览、订阅已上架的智能体与工具，复用集团沉淀的 AI 能力", SECONDARY]
  ];
  feats.forEach(([ch, t, d, color], i) => {
    const x = CONTENT_X + (i % 2) * 4.62;
    const y = 1.42 + Math.floor(i / 2) * 1.98;
    const c = card(s, x, y, 4.38, 1.78);
    c.addShape(pres.shapes.RECTANGLE, { x: 0, y: 0, w: 0.08, h: 1.78, fill: { color } });
    iconCircle(c, 0.28, 0.26, 0.56, ch, color, 17);
    c.addText(t, {
      x: 1.0, y: 0.28, w: 3.2, h: 0.5, fontSize: 15.5, fontFace: BODY_FONT, bold: true,
      color: TEXT, valign: "middle", margin: 0
    });
    c.addText(d, {
      x: 0.3, y: 0.9, w: 3.9, h: 0.82, fontSize: 10.5, fontFace: BODY_FONT,
      color: MUTED, valign: "top", margin: 0, fit: "none"
    });
  });
  s.render();
}

// ============================================================
// SLIDE 6  开发工作室
// ============================================================
{
  const s = newSlide();
  titleBar(s, "功能全景 · 开发工作室", "业务开发者：画布编排 + DeepAgent + 测试集，低门槛构建智能体");

  const LW2 = 4.7;
  const items = [
    ["画", "可视化工作流画布", "Vue Flow 拖拽编排 8 类节点，实时试运行 + SSE 全链路调试追踪"],
    ["深", "DeepAgent 自主规划", "多步规划在 max_steps 内收敛，适合开放型复杂任务"],
    ["测", "工作流测试集", "输入/期望关键词用例维护，上架前自动试跑，杜绝带病上架"],
    ["追", "工具测试台", "试调用外部工具，实时查看双层鉴权数据隔离结果"]
  ];
  items.forEach(([ch, t, d], i) => {
    const y = 1.42 + i * 1.0;
    const c = card(s, CONTENT_X, y, LW2, 0.88);
    iconCircle(c, 0.18, 0.17, 0.54, ch, i % 2 === 0 ? PRIMARY : SECONDARY, 16);
    c.addText(t, {
      x: 0.88, y: 0.1, w: 3.6, h: 0.36, fontSize: 13.5, fontFace: BODY_FONT, bold: true,
      color: TEXT, margin: 0, valign: "middle"
    });
    c.addText(d, {
      x: 0.88, y: 0.46, w: 3.7, h: 0.38, fontSize: 9.5, fontFace: BODY_FONT,
      color: MUTED, margin: 0, fit: "none"
    });
  });

  const FX = CONTENT_X + 5.1, FW = CONTENT_W - 5.1;
  const flow = card(s, FX, 1.42, FW, 3.96, "FFFFFF");
  flow.addText("典型防幻觉工作流（画布节点）", {
    x: 0.2, y: 0.12, w: FW - 0.4, h: 0.32, fontSize: 12.5, fontFace: BODY_FONT, bold: true,
    color: PRIMARY, margin: 0
  });
  const nodes = [
    ["开始", 0.25, 0.6, PRIMARY],
    ["知识检索", 1.48, 0.6, SECONDARY],
    ["条件判断", 2.71, 0.6, AMBER],
    ["大模型", 0.25, 1.35, DARK],
    ["回复/拒答", 1.48, 1.35, PRIMARY],
    ["结束", 2.71, 1.35, SECONDARY]
  ];
  nodes.forEach(([label, nx, ny, color], i) => {
    const c = flow.addShape(pres.shapes.ROUNDED_RECTANGLE, {
      x: nx, y: ny, w: 1.0, h: 0.5, fill: { color }, rectRadius: 0.08, shadow: SHADOW
    });
    c.addText(label, {
      x: 0, y: 0, w: 1.0, h: 0.5, fontSize: 9, fontFace: BODY_FONT, bold: true,
      color: "FFFFFF", align: "center", valign: "middle", margin: 0
    });
    if (i % 3 < 2) {
      flow.addShape(pres.shapes.LINE, {
        x: nx + 1.0, y: ny + 0.25, w: 0.23, h: 0,
        line: { color: "8AA8A5", width: 1.2, endArrowType: "triangle" }
      });
    }
  });
  const rows = [
    ["命中", "大模型基于检索片段作答 + 标注引用来源", GREEN],
    ["未命中", "标准拒答 + 自动登记知识缺口工单", RED]
  ];
  rows.forEach(([b, d, color], i) => {
    const y = 2.1 + i * 0.62;
    const bc = flow.addShape(pres.shapes.ROUNDED_RECTANGLE, {
      x: 0.35, y, w: 0.86, h: 0.5, fill: { color }, rectRadius: 0.1
    });
    bc.addText(b + "分支", {
      x: 0, y: 0, w: 0.86, h: 0.5, fontSize: 9.5, fontFace: BODY_FONT, bold: true,
      color: "FFFFFF", align: "center", valign: "middle", margin: 0
    });
    flow.addText(d, {
      x: 1.35, y, w: FW - 1.55, h: 0.5, fontSize: 10.5, fontFace: BODY_FONT,
      color: TEXT, valign: "middle", margin: 0, fit: "none"
    });
  });
  flow.addText("SSE 事件：node_start · token · citation · trace · error · done", {
    x: 0.2, y: 3.35, w: FW - 0.4, h: 0.5, fontSize: 10, fontFace: BODY_FONT,
    color: MUTED, italic: true, valign: "middle", margin: 0
  });
  s.render();
}

// ============================================================
// SLIDE 7  管理后台
// ============================================================
{
  const s = newSlide();
  titleBar(s, "功能全景 · 集团管理后台 & 审计端", "管理员全局治理 + 审计员全站只读，写接口统一 403");
  const feats = [
    ["览", "运营总览", "全站调用、Token、费用、本地免费占比 KPI 看板", PRIMARY],
    ["人", "用户管理", "停用员工旧 JWT 1 秒内失效，防离职账号风险", SECONDARY],
    ["审", "市场分级审批", "单部门/跨部门自动分级，三级评审后自动上架", PRIMARY],
    ["密", "涉密摆渡", ".zls 包 AES-256 加密导出，SHA-256 验签导入，篡改即拒", SECONDARY],
    ["费", "成本与预算", "部门月度预算 + 80% 预警 + 超支硬拦截 + CSV 账单", AMBER],
    ["计", "脱敏审计", "手机号/身份证/邮箱/客户编号/工具秘钥零明文落库", DARK]
  ];
  feats.forEach(([ch, t, d, color], i) => {
    const x = CONTENT_X + (i % 3) * 3.05;
    const y = 1.45 + Math.floor(i / 3) * 1.98;
    const c = card(s, x, y, 2.9, 1.8);
    iconCircle(c, 0.22, 0.24, 0.52, ch, color, 15);
    c.addText(t, {
      x: 0.88, y: 0.26, w: 1.9, h: 0.48, fontSize: 13.5, fontFace: BODY_FONT, bold: true,
      color: TEXT, valign: "middle", margin: 0
    });
    c.addText(d, {
      x: 0.24, y: 0.88, w: 2.44, h: 0.84, fontSize: 10, fontFace: BODY_FONT,
      color: MUTED, valign: "top", margin: 0, fit: "none"
    });
  });
  s.render();
}

// ============================================================
// SLIDE 8  安全红线 (1-3)
// ============================================================
{
  const s = newSlide();
  titleBar(s, "六条安全红线（上）", "违背即视为严重 Bug —— 全部通过自动化验收实测");
  const lines = [
    ["1", "数据库级权限前置过滤", "检索 SQL 的 WHERE 子句强制拼接「子公司 + 密级 + 部门」条件；无权时返回空列表提示未找到，连文档是否存在都不泄露，严禁 403", "U-04 越权检索零泄露"],
    ["2", "AI 网关 Fail-Closed", "涉密内容/敏感图纸编号强制路由本地模型；本地模型宕机返回 503 并审计留痕，绝不自动降级切云端", "A-02 云端调用数为 0"],
    ["3", "无网沙箱隔离", "用户自定义代码只能进 network_mode: none 容器执行，主服务零 eval/exec；联网与读文件均被拦截", "D-02 联网/读文件拦截"]
  ];
  lines.forEach(([n, t, d, v], i) => {
    const y = 1.42 + i * 1.32;
    const c = card(s, CONTENT_X, y, CONTENT_W, 1.16, RED_BG, "E8CFC9");
    iconCircle(c, 0.24, 0.3, 0.56, n, RED, 18);
    c.addText(t, {
      x: 0.98, y: 0.12, w: 3.5, h: 0.44, fontSize: 14.5, fontFace: BODY_FONT, bold: true,
      color: RED, valign: "middle", margin: 0
    });
    c.addText(d, {
      x: 0.98, y: 0.56, w: 5.3, h: 0.56, fontSize: 10, fontFace: BODY_FONT,
      color: TEXT, valign: "top", margin: 0, fit: "none"
    });
    tag(c, 6.55, 0.16, 2.2, "✓ 验收 " + v, GREEN);
  });
  s.render();
}

// ============================================================
// SLIDE 9  安全红线 (4-6)
// ============================================================
{
  const s = newSlide();
  titleBar(s, "六条安全红线（下）", "从凭据、文档到回答的全链路防泄露");
  const lines = [
    ["4", "工具双层鉴权", "外部凭据 AES-256-GCM 加密存储、响应永不返回明文；执行时注入请求人实时身份做数据过滤，防「借工具越权」", "U-07 子公司数据隔离"],
    ["5", "水印 + 机密禁下载 + PII 脱敏", "预览带姓名+工号+时间戳水印；机密未审批下载 403；出云文本统一掩码手机号/身份证/邮箱", "U-03 / U-06 双校验"],
    ["6", "防幻觉严格拒答", "无命中/低相似度/仅命中废止文档时直接拒答，绝不调用 LLM 自由发挥，并自动生成知识缺口工单闭环", "U-05 废止文档拒答"]
  ];
  lines.forEach(([n, t, d, v], i) => {
    const y = 1.42 + i * 1.32;
    const c = card(s, CONTENT_X, y, CONTENT_W, 1.16, RED_BG, "E8CFC9");
    iconCircle(c, 0.24, 0.3, 0.56, n, RED, 18);
    c.addText(t, {
      x: 0.98, y: 0.12, w: 4.5, h: 0.44, fontSize: 13.5, fontFace: BODY_FONT, bold: true,
      color: RED, valign: "middle", margin: 0
    });
    c.addText(d, {
      x: 0.98, y: 0.56, w: 5.3, h: 0.56, fontSize: 10, fontFace: BODY_FONT,
      color: TEXT, valign: "top", margin: 0, fit: "none"
    });
    tag(c, 6.55, 0.16, 2.2, "✓ 验收 " + v, GREEN);
  });
  s.render();
}

// ============================================================
// SLIDE 10  验收结论
// ============================================================
{
  const s = newSlide();
  titleBar(s, "验收结论：符合预期", "规格书五大切片 100% 交付 · 端到端安全验收套件全绿");

  const big = card(s, CONTENT_X, 1.42, 3.4, 3.92, DARK, DARK);
  big.addText("21 / 21", {
    x: 0, y: 0.55, w: 3.4, h: 1.0, fontSize: 48, fontFace: TITLE_FONT, bold: true,
    color: ACCENT, align: "center", margin: 0
  });
  big.addText("验收项全部 PASS", {
    x: 0, y: 1.62, w: 3.4, h: 0.4, fontSize: 14, fontFace: BODY_FONT, bold: true,
    color: "FFFFFF", align: "center", margin: 0
  });
  big.addText([
    { text: "真实 PostgreSQL 16 环境", options: { bullet: true, breakLine: true } },
    { text: "含 pgvector / tsvector / pg_trgm", options: { bullet: true, breakLine: true } },
    { text: "全量套件约 130 秒跑完", options: { bullet: true, breakLine: true } },
    { text: "另：计费专项 7 passed", options: { bullet: true, breakLine: true } },
    { text: "前端生产构建通过", options: { bullet: true } }
  ], {
    x: 0.35, y: 2.2, w: 2.8, h: 1.6, fontSize: 10.5, fontFace: BODY_FONT,
    color: "C7E5DF", paraSpaceAfter: 5, margin: 0, fit: "none"
  });

  const rows = [
    [
      { text: "切片", options: { bold: true, color: "FFFFFF", fill: { color: PRIMARY } } },
      { text: "范围", options: { bold: true, color: "FFFFFF", fill: { color: PRIMARY } } },
      { text: "代表验收项", options: { bold: true, color: "FFFFFF", fill: { color: PRIMARY } } },
      { text: "状态", options: { bold: true, color: "FFFFFF", fill: { color: PRIMARY } } }
    ],
    ["Slice 0", "账号体系 + 四角色分权 + JWT 实时吊销", "A-01 停用 1 秒内 401", { text: "PASS", options: { bold: true, color: GREEN } }],
    ["Slice 1", "DMS + 权限前置检索 + 水印 + Fail-Closed + 拒答", "U-02 ~ U-06", { text: "PASS", options: { bold: true, color: GREEN } }],
    ["Slice 2", "工具链 + 无网沙箱 + 画布 + DSL 编译 + DeepAgent", "D-01 ~ D-04 / U-07", { text: "PASS", options: { bold: true, color: GREEN } }],
    ["Slice 3", "数字员工断点续跑 + 市场分级审批", "U-08 / A-03", { text: "PASS", options: { bold: true, color: GREEN } }],
    ["Slice 4", "气隙封禁 + .zls 摆渡 + 脱敏审计", "A-04 ~ A-06", { text: "PASS", options: { bold: true, color: GREEN } }]
  ];
  s.addTable(rows, {
    x: 4.2, y: 1.42, w: 5.3, colW: [0.95, 2.6, 1.2, 0.55],
    fontSize: 9.5, fontFace: BODY_FONT, color: TEXT,
    border: { pt: 0.75, color: "D8E8E5" }, fill: { color: "FFFFFF" },
    valign: "middle", rowH: 0.6, margin: 0.06
  });
  s.render();
}

// ============================================================
// SLIDE 11  新增亮点 1：AI 一键生成
// ============================================================
{
  const s = newSlide();
  titleBar(s, "新增亮点 ①：AI 一键生成智能体 / 工作流", "规格书未要求 · 超预期交付 —— 一句话需求直达可运行画布", 22);

  const lw = card(s, CONTENT_X, 1.42, 4.5, 3.94);
  lw.addText("两项能力", {
    x: 0.2, y: 0.12, w: 2, h: 0.32, fontSize: 13, fontFace: BODY_FONT, bold: true,
    color: PRIMARY, margin: 0
  });
  lw.addText([
    { text: "AI 创建智能体（/agents/ai-draft）", options: { bullet: true, breakLine: true, bold: true } },
    { text: "一句话生成名称、开场白、系统提示词、建议问题与知识库推荐", options: { bullet: true, breakLine: true, indentLevel: 1 } },
    { text: "越权防护：不推荐他人机密知识库（A-08）", options: { bullet: true, breakLine: true, indentLevel: 1 } },
    { text: "AI 创建工作流（/workflows/ai-generate）", options: { bullet: true, breakLine: true, bold: true } },
    { text: "直接生成含条件分支的完整工作流图（典型 7 节点 7 边）", options: { bullet: true, breakLine: true, indentLevel: 1 } },
    { text: "生成后可编译 + 试运行（A-10）", options: { bullet: true, indentLevel: 1 } }
  ], {
    x: 0.2, y: 0.5, w: 4.1, h: 2.1, fontSize: 10.5, fontFace: BODY_FONT,
    color: TEXT, paraSpaceAfter: 4, margin: 0, fit: "none"
  });
  tag(lw, 0.2, 3.0, 1.5, "✓ A-07 智能体草稿", GREEN);
  tag(lw, 1.85, 3.0, 1.4, "✓ A-09 图安检", GREEN);
  tag(lw, 3.4, 3.0, 0.9, "✓ A-10", GREEN);

  const rw = card(s, CONTENT_X + 4.8, 1.42, CONTENT_W - 4.8, 3.94, "E8F7F3");
  rw.addText("DSL 自动修复流水线（AI 生成错了系统自动纠）", {
    x: 0.2, y: 0.12, w: 3.3, h: 0.34, fontSize: 11, fontFace: BODY_FONT, bold: true,
    color: GREEN, margin: 0
  });
  const steps = ["Kahn 判环", "引用校验", "类型白名单", "补 default 分支", "自动布局"];
  steps.forEach((t, i) => {
    const y = 0.55 + i * 0.5;
    const c = rw.addShape(pres.shapes.ROUNDED_RECTANGLE, {
      x: 0.3, y, w: 3.1, h: 0.4, fill: { color: i % 2 === 0 ? PRIMARY : SECONDARY },
      rectRadius: 0.1, shadow: SHADOW
    });
    c.addText(t, {
      x: 0, y: 0, w: 3.1, h: 0.4, fontSize: 10.5, fontFace: BODY_FONT, bold: true,
      color: "FFFFFF", align: "center", valign: "middle", margin: 0
    });
    if (i < steps.length - 1) {
      rw.addShape(pres.shapes.LINE, {
        x: 1.85, y: y + 0.4, w: 0, h: 0.1,
        line: { color: "8AA8A5", width: 1.2, endArrowType: "triangle" }
      });
    }
  });
  rw.addText("坐标由 BFS 分层算法自动排布；环路 / 越权引用 / 非法节点在进入画布前全部拦截。", {
    x: 0.2, y: 3.15, w: 3.3, h: 0.72, fontSize: 9, fontFace: BODY_FONT,
    color: MUTED, valign: "top", margin: 0, fit: "none"
  });
  s.render();
}

// ============================================================
// SLIDE 12  新增亮点 2：成本与预算
// ============================================================
{
  const s = newSlide();
  titleBar(s, "新增亮点 ②：AI 成本计量与预算管控", "规格书未要求 · 本轮最新交付 —— 用得起、管得住");

  const steps = [
    ["调用", "对话 / 工作流 /\n数字员工 / AI 草稿", PRIMARY],
    ["计量", "Token 计量 +\n按模型单价估费", SECONDARY],
    ["累加", "Redis 微元账本\nINCRBY 原子累加", DARK],
    ["预警", "80% 用量站内预警\n每月每部门一次", AMBER],
    ["拦截", "超预算硬拦截\n返回 HTTP 429", RED]
  ];
  steps.forEach(([t, d, color], i) => {
    const x = CONTENT_X + i * 1.86;
    const c = s.addShape(pres.shapes.ROUNDED_RECTANGLE, {
      x, y: 1.45, w: 1.62, h: 1.05, fill: { color }, rectRadius: 0.1, shadow: SHADOW
    });
    c.addText(t, {
      x: 0, y: 0.08, w: 1.62, h: 0.4, fontSize: 13, fontFace: BODY_FONT, bold: true,
      color: "FFFFFF", align: "center", margin: 0
    });
    c.addText(d, {
      x: 0.05, y: 0.46, w: 1.52, h: 0.56, fontSize: 8.5, fontFace: BODY_FONT,
      color: "E3F6F1", align: "center", margin: 0, fit: "none"
    });
    if (i < steps.length - 1) {
      s.addShape(pres.shapes.LINE, {
        x: x + 1.62, y: 1.97, w: 0.24, h: 0,
        line: { color: "8AA8A5", width: 1.5, endArrowType: "triangle" }
      });
    }
  });

  const feats = [
    ["整", "微元整数账本", "1 元 = 1,000,000 微元，规避浮点漂移；消耗键是账本，绝不随配置清零", PRIMARY],
    ["容", "故障自动回退", "Redis 不可用时回退 PostgreSQL 当月聚合，绝不阻断业务主链路", SECONDARY],
    ["板", "成本看板", "月度 KPI / 部门预算进度条 / 模型单价在线配置", PRIMARY],
    ["单", "CSV 账单导出", "带 BOM 中文不乱码，Excel 直接打开对账", SECONDARY]
  ];
  feats.forEach(([ch, t, d, color], i) => {
    const x = CONTENT_X + (i % 2) * 4.62;
    const y = 2.78 + Math.floor(i / 2) * 1.32;
    const c = card(s, x, y, 4.38, 1.16);
    iconCircle(c, 0.18, 0.3, 0.52, ch, color, 15);
    c.addText(t, {
      x: 0.84, y: 0.14, w: 3.3, h: 0.4, fontSize: 12.5, fontFace: BODY_FONT, bold: true,
      color: TEXT, valign: "middle", margin: 0
    });
    c.addText(d, {
      x: 0.84, y: 0.54, w: 3.4, h: 0.56, fontSize: 9.5, fontFace: BODY_FONT,
      color: MUTED, valign: "top", margin: 0, fit: "none"
    });
  });
  s.addText("✓ 专项验收 test_m3_billing.py：7 passed（计量入账 / 预警去重 / 硬拦截 429 / 调额恢复 / CSV / RBAC / 汇总口径）", {
    x: CONTENT_X, y: 5.3, w: CONTENT_W, h: 0.28, fontSize: 9.5, fontFace: BODY_FONT,
    color: GREEN, valign: "middle", margin: 0
  });
  s.render();
}

// ============================================================
// SLIDE 13  总结
// ============================================================
{
  const s = newSlide();
  titleBar(s, "总结：能用 · 敢用 · 管得住");

  const quote = card(s, CONTENT_X, 1.42, CONTENT_W, 1.5, DARK, DARK);
  quote.addText("“", {
    x: 0.15, y: 0.02, w: 0.6, h: 0.6, fontSize: 40, fontFace: TITLE_FONT, bold: true,
    color: ACCENT, margin: 0
  });
  quote.addText("按规格书五大阶段全部交付并通过 21 项端到端安全自动化验收，六条安全红线全部实测落地；\n在此之上额外交付 AI 一键生成、工作流测试集与部门级成本预算管控三项能力——\n让平台不仅「能用、敢用」，更「用得起、管得住」。", {
    x: 0.75, y: 0.28, w: 7.9, h: 1.0, fontSize: 13, fontFace: BODY_FONT,
    color: "FFFFFF", italic: true, valign: "middle", margin: 0, fit: "none"
  });

  const kws = [
    ["能用 · 敢用", "知识统一检索 · 防幻觉拒答 · 权限零越权 · 水印溯源", PRIMARY],
    ["用得起", "Token 计量 · 部门预算 · 预警硬拦截 · CSV 对账", SECONDARY],
    ["管得住", "气隙摆渡 · 脱敏审计 · 四角色分权 · 全链路留痕", DARK]
  ];
  kws.forEach(([t, d, color], i) => {
    const x = CONTENT_X + i * 3.05;
    const c = card(s, x, 3.2, 2.9, 1.7);
    c.addShape(pres.shapes.RECTANGLE, { x: 0, y: 0, w: 2.9, h: 0.09, fill: { color } });
    c.addText(t, {
      x: 0.2, y: 0.28, w: 2.5, h: 0.5, fontSize: 17, fontFace: TITLE_FONT, bold: true,
      color: color, margin: 0, valign: "middle"
    });
    c.addText(d, {
      x: 0.2, y: 0.86, w: 2.5, h: 0.7, fontSize: 10.5, fontFace: BODY_FONT,
      color: MUTED, margin: 0, fit: "none"
    });
  });
  s.render();
}

// ============================================================
// SLIDE 14  END
// ============================================================
{
  const s = newSlide(true);
  s.addShape(pres.shapes.OVAL, { x: 8.05, y: 3.75, w: 1.55, h: 1.55, fill: { color: DARK2 } });
  s.addShape(pres.shapes.OVAL, { x: 0.3, y: 0.3, w: 1.5, h: 1.5, fill: { color: DARK2 } });
  s.addShape(pres.shapes.OVAL, { x: 0.78, y: 0.78, w: 0.55, h: 0.55, fill: { color: ACCENT, transparency: 55 } });

  s.addText("谢谢聆听", {
    x: 1, y: 1.95, w: 8, h: 1.0, fontSize: 44, fontFace: TITLE_FONT, bold: true,
    color: "FFFFFF", align: "center", charSpacing: 2.5, margin: 0
  });
  s.addText("智域灵枢 LingShu Hub v3.1 · 欢迎提问与现场演示", {
    x: 1, y: 3.1, w: 8, h: 0.45, fontSize: 15, fontFace: BODY_FONT,
    color: "9ED9CE", align: "center", margin: 0
  });
  s.addShape(pres.shapes.RECTANGLE, { x: 4.4, y: 3.75, w: 1.2, h: 0.05, fill: { color: ACCENT } });
  s.render();
}

// ============================================================
pres.writeFile({ fileName: "智域灵枢项目汇报.pptx" }).then(() => {
  console.log("DONE: 智域灵枢项目汇报.pptx");
});
