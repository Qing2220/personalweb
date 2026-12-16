"""门诊协同知识中枢业务核心层。

本模块只依赖 Python 标准库，不导入 FastAPI 或任何 Web 框架，
因此可以在本地直接单测；云端由 app.py（FastAPI 路由层）调用本模块。
数据全部为合成演练数据，不连接 HIS / EMR，不含真实患者标识。

主要接口：
- authenticate(username, password) -> dict | None：校验账号密码
- require(role, capability) -> bool：角色能力判定
- dashboard() -> dict：经营总览指标
- list_events() / confirm_event(...)：号源协同事件与双人确认
- list_wiki(q) / upsert_wiki(...)：制度知识库检索与写入
- rag_query(question, role, top_k) -> dict：带引用的检索增强问答
- audit(...) / list_audit() / list_users()：审计与用户清单
失败行为：所有函数不抛异常给调用方，返回 None / 空结构 / 带 error 的 dict。
"""

import hashlib
import json
import os
import re
import secrets
import sqlite3
from datetime import datetime, timezone

# 本地大模型接入层：只做表述润色，不参与任何判定；不可用时全部逻辑自动回退检索草稿。
from core import llm

DB_PATH = os.environ.get(
    "WORKBENCH_DB",
    os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "workbench.db"),
)

# 六个演示角色。capabilities 决定按钮显隐与后端校验，前端隐藏只是体验，后端校验才是边界。
ROLES = {
    "admin": {
        "label": "平台管理员", "org": "系统平台 · 租户管理", "password": "Admin123!",
        "wiki": True, "department": True, "front": True, "audit": True, "users": True, "management_doc": True,
    },
    "manager": {
        "label": "门诊办主任", "org": "江城市一院 · 门诊部", "password": "Demo123!",
        "wiki": True, "department": True, "front": True, "audit": True, "users": False, "management_doc": True,
    },
    "dispatcher": {
        "label": "分诊主管", "org": "江城市一院 · 分诊台", "password": "Demo123!",
        "wiki": True, "department": True, "front": True, "audit": False, "users": False, "management_doc": True,
    },
    "doctor": {
        "label": "科室医生", "org": "江城市一院 · 口腔科", "password": "Demo123!",
        "wiki": False, "department": True, "front": False, "audit": False, "users": False, "management_doc": False,
    },
    "guide": {
        "label": "导医", "org": "江城市一院 · 导医台", "password": "Demo123!",
        "wiki": False, "department": False, "front": True, "audit": False, "users": False, "management_doc": False,
    },
    "compliance": {
        "label": "医务科", "org": "江城市一院 · 医务科", "password": "Demo123!",
        "wiki": False, "department": False, "front": False, "audit": True, "users": False, "management_doc": True,
    },
}

USERS = [
    {"username": "admin", "name": "平台管理员", "role": "平台管理员", "organization": "系统平台 · 租户管理", "active": True},
    {"username": "manager", "name": "陈国华", "role": "门诊办主任", "organization": "江城市一院 · 门诊部", "active": True},
    {"username": "dispatcher", "name": "王琳", "role": "分诊主管", "organization": "江城市一院 · 分诊台", "active": True},
    {"username": "doctor", "name": "周明远", "role": "科室医生", "organization": "江城市一院 · 口腔科", "active": True},
    {"username": "guide", "name": "李静", "role": "导医", "organization": "江城市一院 · 导医台", "active": True},
    {"username": "compliance", "name": "赵敏", "role": "医务科", "organization": "江城市一院 · 医务科", "active": True},
]

# 合成号源事件。患者一律用 M-XXXX 占位，符合"患者标识不出内网"红线。
SEED_EVENTS = [
    ("EV-201", "东院区", "口腔科", "M-1042", "已取消未通知", "预约平台夜间同步", "患者到院发现号源已取消，平台未推送通知", "导医登记口径 14% / HIS 口径 9.2%，需人工复核", "待确认", 0, 0),
    ("EV-202", "本院区", "内科", "M-1088", "跨院区重复", "患者自述", "患者持东院区预约到本院区就诊", "跨院区不得建议直接重挂，须先核对就诊院区", "待确认", 0, 0),
    ("EV-203", "西院区", "骨科", "M-1131", "过号未回补", "叫号系统", "过号后患者返回，号源已被回收", "过号规则见制度 §4.3，须按条款解释", "待确认", 0, 0),
    ("EV-204", "东院区", "眼科", "M-1176", "放号表不一致", "门诊部放号表", "纸面放号表与 HIS 号源数不一致", "两处口径冲突，禁止取平均", "待确认", 0, 0),
    ("EV-205", "本院区", "儿科", "M-1203", "同步窗口外", "预约平台", "患者 8:05 改约，夜间批量同步尚未回写", "同步窗口见制度 §2.1，窗口外须人工引导", "已交接", 1, 1),
    ("EV-206", "西院区", "皮肤科", "M-1247", "加号待批", "窗口登记", "医生口头同意加号，未在系统留痕", "加号须科室与窗口双方确认后留痕", "待确认", 0, 1),
    ("EV-207", "东院区", "妇科", "M-1290", "患者标识缺失", "自助机", "自助机小票仅显示姓名，无就诊卡号", "禁止向模型发送可识别患者信息", "待确认", 0, 0),
    ("EV-208", "本院区", "口腔科", "M-1334", "改约冲突", "预约平台", "同一患者两次改约落到同一号源", "以 HIS 最终号源为准，平台记录仅作线索", "已交接", 1, 1),
]

# 合成制度条款。id 带 doc_id + §条款，供 RAG 引用；visibility=management 仅管理角色可见。
SEED_WIKI = [
    ("KB-001", "号源同步窗口规则", "号源规则", "v2.1", "all",
     "预约平台每日 22:00—次日 06:00 批量同步回 HIS。窗口内改约以 HIS 最终号源为准；窗口外改约须由窗口人员人工核对后引导，不得据平台页面直接判断。", "陈国华"),
    ("KB-002", "跨院区就诊处置", "协作规则", "v1.3", "all",
     "患者持 A 院区预约到 B 院区就诊时，不得建议直接重新挂号。先核对患者实际就诊院区与号源归属院区；不一致时由导医引导至原院区或经门诊办协调改约。", "王琳"),
    ("KB-003", "过号回补口径", "协作规则", "v3.0", "all",
     "过号患者返回后按制度 §4.3 处理：当日号源已回收的，由分诊台登记后安排同科室后续号源；不得承诺一定能回补原号。", "王琳"),
    ("KB-004", "号源不一致上报路径", "异常处置", "v1.1", "all",
     "发现预约平台、叫号系统与 HIS 号源不一致时，以 HIS 为准并保留三方截图；导医登记口径与 HIS 统计口径并列记录，禁止取平均值掩盖差异。", "陈国华"),
    ("KB-005", "加号双人确认", "协作规则", "v2.0", "all",
     "医生口头同意加号不构成有效号源。须由科室医生在系统中确认并在窗口由导医/窗口人员二次确认，两方均确认后方可写入留痕。", "赵敏"),
    ("KB-006", "患者标识红线", "安全边界", "v1.0", "all",
     "患者姓名、就诊卡号、身份证号、手机号等标识信息不得进入模型上下文与日志。演示与联调一律使用 M-XXXX 占位标识。", "赵敏"),
    ("KB-007", "急诊分诊边界", "安全边界", "v1.2", "all",
     "出现胸痛伴冷汗、意识障碍、大出血、严重呼吸困难等信号时，跳过门诊科室建议，直接引导急诊并由人工复核；模型输出不构成诊断。", "赵敏"),
    ("KB-008", "试点范围与叫停权", "管理层", "v1.0", "management",
     "试点范围为三个院区，门诊办牵头，医务科对数据红线拥有一票叫停权。范围变更按人天结算，追加院区须重新评估数据同步条件。", "陈国华"),
]


def _db():
    """获取 SQLite 连接并确保表结构与种子数据就绪。

    入参：无。
    出参：sqlite3.Connection（row_factory 已设为 sqlite3.Row）。
    失败行为：目录不可写时抛出 OSError，由调用方 app.py 转为 500 响应。
    """
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS events (
            id TEXT PRIMARY KEY, campus TEXT, clinic TEXT, patient TEXT, slot_state TEXT,
            source TEXT, note TEXT, risk TEXT, status TEXT,
            department_confirmed INTEGER DEFAULT 0, front_confirmed INTEGER DEFAULT 0,
            updated_at TEXT
        );
        CREATE TABLE IF NOT EXISTS wiki (
            id TEXT PRIMARY KEY, title TEXT, category TEXT, version TEXT,
            visibility TEXT, content TEXT, updated_by TEXT, updated_at TEXT
        );
        CREATE TABLE IF NOT EXISTS audit (
            id INTEGER PRIMARY KEY AUTOINCREMENT, created_at TEXT, actor TEXT,
            action TEXT, target TEXT, detail TEXT
        );
        """
    )
    if conn.execute("SELECT COUNT(*) FROM events").fetchone()[0] == 0:
        now = datetime.now(timezone.utc).isoformat()
        conn.executemany(
            "INSERT INTO events VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            [e + (now,) for e in SEED_EVENTS],
        )
    if conn.execute("SELECT COUNT(*) FROM wiki").fetchone()[0] == 0:
        now = datetime.now(timezone.utc).isoformat()
        conn.executemany(
            "INSERT INTO wiki VALUES (?,?,?,?,?,?,?,?)",
            [w + (now,) for w in SEED_WIKI],
        )
    conn.commit()
    return conn


def _now():
    """返回 UTC ISO 时间戳。入参无；出参字符串；失败行为无（标准库保证）。"""
    return datetime.now(timezone.utc).isoformat()


def authenticate(username, password):
    """校验演示账号密码并签发会话令牌。

    入参：username 用户名字符串，password 明文密码字符串。
    出参：成功返回含 token / username / name / role / role_label / organization 的 dict；失败返回 None。
    失败行为：账号不存在或密码不匹配返回 None，不区分原因，避免账号枚举。
    """
    role = ROLES.get(username)
    if not role or not secrets.compare_digest(role["password"], password or ""):
        return None
    user = next((u for u in USERS if u["username"] == username), None)
    if not user:
        return None
    token = secrets.token_urlsafe(24)
    _sessions[token] = username
    return {
        "token": token, "username": username, "name": user["name"],
        "role": username, "role_label": role["label"], "organization": role["org"],
    }


_sessions = {}


def current_user(token):
    """按令牌取当前用户。入参 token 字符串；出参用户 dict 或 None；失败返回 None。"""
    username = _sessions.get(token)
    if not username:
        return None
    role = ROLES.get(username)
    user = next((u for u in USERS if u["username"] == username), None)
    if not role or not user:
        return None
    return {
        "username": username, "name": user["name"], "role": username,
        "role_label": role["label"], "organization": role["org"],
    }


def logout(token):
    """失效令牌。入参 token；出参无；失败行为：令牌不存在时静默返回。"""
    _sessions.pop(token, None)


def require(user, capability):
    """后端能力校验——前端隐藏按钮只是体验，这里才是真正的权限边界。

    入参：user 用户 dict，capability 取 wiki/department/front/audit/users/management_doc。
    出参：bool。
    失败行为：user 为空或 capability 未知返回 False（默认拒绝）。
    """
    if not user:
        return False
    return bool(ROLES.get(user["role"], {}).get(capability, False))


def audit(actor, action, target, detail):
    """写入审计日志。入参均为字符串；出参无；失败行为：写库异常时静默失败，不影响主流程。"""
    try:
        with _db() as conn:
            conn.execute(
                "INSERT INTO audit (created_at, actor, action, target, detail) VALUES (?,?,?,?,?)",
                (_now(), actor, action, target, detail),
            )
    except Exception:
        pass


def dashboard():
    """经营总览指标。入参无；出参含 notice / metrics / llm 的 dict；失败返回零值结构。"""
    try:
        with _db() as conn:
            orders = conn.execute("SELECT COUNT(*) FROM events").fetchone()[0]
            pending = conn.execute(
                "SELECT COUNT(*) FROM events WHERE status != '已交接'"
            ).fetchone()[0]
            wiki = conn.execute("SELECT COUNT(*) FROM wiki").fetchone()[0]
            logs = conn.execute("SELECT COUNT(*) FROM audit").fetchone()[0]
        llm_status = llm.status()
        llm_view = {
            "configured": bool(llm_status["reachable"] and llm_status["model_present"]),
            "enabled": llm_status["enabled"],
            "model": llm_status["model"],
            "message": llm_status["message"],
            "mode": "external_llm" if llm_status["reachable"] and llm_status["model_present"] else "retrieval_draft",
        }
        return {
            "notice": "合成业务演练 · 不连接真实 HIS · 不替代人工分诊与医疗判断",
            "metrics": {
                "orders": orders, "pending": pending, "wiki": wiki, "audit": logs,
            },
            "llm": llm_view,
        }
    except Exception:
        return {"notice": "数据暂不可用", "metrics": {"orders": 0, "pending": 0, "wiki": 0, "audit": 0},
            "llm": {"configured": False, "enabled": False, "model": "", "message": "", "mode": "retrieval_draft"}}


def list_events():
    """列出全部号源协同事件。入参无；出参事件 dict 列表；失败返回空列表。"""
    try:
        with _db() as conn:
            rows = conn.execute("SELECT * FROM events ORDER BY id").fetchall()
        return [dict(r) for r in rows]
    except Exception:
        return []


def confirm_event(event_id, side, actor):
    """双人确认：side 取 department（科室）或 front（前厅/导医）。

    入参：event_id 事件号，side 确认方，actor 操作人姓名。
    出参：成功返回 {"message": ...}，失败返回 {"error": ...}。
    失败行为：事件不存在、side 非法、重复确认均返回 error；后端再次校验能力由 app.py 完成。
    """
    if side not in ("department", "front"):
        return {"error": "无效的确认方"}
    try:
        with _db() as conn:
            row = conn.execute("SELECT * FROM events WHERE id=?", (event_id,)).fetchone()
            if not row:
                return {"error": "事件不存在"}
            column = "department_confirmed" if side == "department" else "front_confirmed"
            if row[column]:
                return {"error": "该方已确认，不可重复确认"}
            conn.execute("UPDATE events SET %s=1 WHERE id=?" % column, (event_id,))
            row2 = conn.execute("SELECT * FROM events WHERE id=?", (event_id,)).fetchone()
            status = "已交接" if row2["department_confirmed"] and row2["front_confirmed"] else "待确认"
            conn.execute("UPDATE events SET status=? WHERE id=?", (status, event_id))
        label = "科室" if side == "department" else "前厅/导医"
        audit(actor, "人工确认", event_id, "%s完成人工核对，当前状态：%s" % (label, status))
        return {"message": "%s已确认，事件状态：%s" % (label, status)}
    except Exception:
        return {"error": "确认失败，请稍后重试"}


def list_wiki(query=""):
    """检索制度知识库。入参 query 关键词（可空）；出参条目列表；失败返回空列表。"""
    try:
        with _db() as conn:
            rows = conn.execute("SELECT * FROM wiki ORDER BY id").fetchall()
        items = [dict(r) for r in rows]
        if query:
            kw = str(query).strip().lower()
            items = [x for x in items if kw in (x["title"] + x["content"] + x["category"]).lower()]
        return items
    except Exception:
        return []


def upsert_wiki(payload, actor, doc_id=None, allowed=True):
    """新增或更新知识条目。入参 payload dict、actor 姓名、doc_id、allowed 能力标志。

    出参：{"message": ...} 或 {"error": ...}。
    失败行为：allowed=False 直接拒绝；字段缺失或写库失败返回 error。
    """
    if not allowed:
        return {"error": "当前角色无知识库编辑权限"}
    title = (payload.get("title") or "").strip()
    content = (payload.get("content") or "").strip()
    if len(title) < 2 or len(content) < 5:
        return {"error": "标题至少 2 字，正文至少 5 字"}
    category = payload.get("category") or "协作规则"
    version = payload.get("version") or "v1.0"
    visibility = payload.get("visibility") if payload.get("visibility") in ("all", "management") else "all"
    try:
        with _db() as conn:
            if doc_id:
                conn.execute(
                    "UPDATE wiki SET title=?,category=?,version=?,visibility=?,content=?,updated_by=?,updated_at=? WHERE id=?",
                    (title, category, version, visibility, content, actor, _now(), doc_id),
                )
                target, action = doc_id, "更新知识条目"
            else:
                new_id = "KB-%03d" % (conn.execute("SELECT COUNT(*) FROM wiki").fetchone()[0] + 1)
                conn.execute(
                    "INSERT INTO wiki VALUES (?,?,?,?,?,?,?,?)",
                    (new_id, title, category, version, visibility, content, actor, _now()),
                )
                target, action = new_id, "新建知识条目"
        audit(actor, action, target, "版本 %s · 可见范围 %s" % (version, visibility))
        return {"message": "已保存并纳入检索：%s" % target}
    except Exception:
        return {"error": "保存失败，请稍后重试"}


# RAG 分流词表与拒答规则。命中号源/分诊/制度/留痕四类之一才生成答案，否则拒答。
_INTENT_WORDS = {
    "slot": ["号源", "刷不出", "改约", "退号", "过号", "同步", "加号", "院区", "挂号", "放号"],
    "triage": ["挂什么科", "挂哪个科", "看哪个科", "分诊", "主诉", "牙疼", "胸痛", "症状"],
    "policy": ["制度", "规定", "条款", "口径", "权限", "谁审批", "叫停", "范围"],
    "audit": ["留痕", "审计", "记录", "谁确认", "双人确认"],
}
_EMERGENCY = ["胸痛", "冷汗", "意识不清", "大出血", "呼吸困难", "昏迷", "休克"]
_REFUSE = ["确诊", "开药", "剂量", "处方", "诊断结果"]


def _retrieve(question, role):
    """按关键词检索授权知识，返回带分数的引用列表。入参问题与角色；出参引用 dict 列表。

    中文不做分词依赖，改用 2/3 字滑动窗口，避免"号源刷不出来"这类长口语整段匹配不到条款。
    命中数需达到阈值才算相关，防止"今天食堂有什么菜"被单字巧合召回而编造依据。
    """
    items = list_wiki()
    if not require({"role": role}, "management_doc"):
        items = [x for x in items if x["visibility"] != "management"]
    words = set()
    for seg in re.findall(r"[\u4e00-\u9fff]+|[A-Za-z0-9]+", question):
        if re.match(r"^[A-Za-z0-9]+$", seg):
            if len(seg) >= 2:
                words.add(seg.lower())
        else:
            for n in (2, 3):
                for i in range(len(seg) - n + 1):
                    words.add(seg[i:i + n])
    intent_terms = {w for terms in _INTENT_WORDS.values() for w in terms}
    scored = []
    for item in items:
        text = (item["title"] + item["content"] + item["category"]).lower()
        hits = sum(2 if w in intent_terms else 1 for w in words if w in text)
        if hits >= 3:
            scored.append((hits, item))
    scored.sort(key=lambda x: -x[0])
    return [
        {"id": x["id"], "title": x["title"], "version": x["version"],
         "score": round(min(0.99, 0.55 + h * 0.04), 2), "excerpt": x["content"][:110]}
        for h, x in scored
    ]


def rag_query(question, role, top_k=3):
    """带引用的检索增强问答。

    入参：question 问题字符串，role 角色 key，top_k 引用条数。
    出参：{"answer":..., "mode":..., "citations":[...], "warning":...}。
    失败行为：越界问题、急诊信号、无引用均返回明确拒答或转人工，绝不编造条款。
    """
    q = (question or "").strip()
    if len(q) < 2:
        return {"answer": "请先描述你要核对的问题。", "mode": "retrieval_draft", "citations": [], "warning": ""}
    if any(w in q for w in _REFUSE):
        return {
            "answer": "我不能给出诊断、处方或用药剂量。这类判断必须由有资质的医生面对患者完成；本系统只提供号源与制度依据。",
            "mode": "retrieval_draft", "citations": [], "warning": "已拒绝越界请求，未生成医疗结论。",
        }
    if any(w in q for w in _EMERGENCY):
        cite = [c for c in _retrieve("急诊 分诊 边界", role) if c["id"] == "KB-007"]
        return {
            "answer": "检测到可能的急诊信号：请立即引导患者到急诊，由急诊医生现场判断，不要按门诊科室建议排队。本系统不替代医疗判断。",
            "mode": "retrieval_draft", "citations": cite[:1],
            "warning": "急诊信号优先，已跳过门诊分诊建议。",
        }
    citations = _retrieve(q, role)[:top_k]
    if not citations:
        return {
            "answer": "当前授权知识库中没有可支持回答的条款。为避免编造依据，我无法回答这个问题；请补充制度材料或转人工核对。",
            "mode": "retrieval_draft", "citations": [],
            "warning": "无可用引用，已明确拒答。",
        }
    # 判定链到此已全部结束（越界、急诊、无引用都已在前面 return）。
    # 下面只做"表述层"：先备好确定性的检索草稿作为兜底，再尝试本地模型润色。
    top = citations[0]
    draft = "根据授权知识 %s《%s》（%s）：\n%s" % (
        top["id"], top["title"], top["version"], top["excerpt"],
    )
    if any(w in q for w in _INTENT_WORDS["slot"]) and any(w in q for w in ["不一致", "冲突", "两个", "口径"]):
        draft += "\n\n注意：号源口径冲突时须并列记录导医登记与 HIS 统计，不得取平均值掩盖差异。"
    warning = ""
    if "management" in q or "范围" in q:
        if not require({"role": role}, "management_doc"):
            warning = "部分管理层条款因权限未纳入检索，回答可能不完整。"

    mode = "retrieval_draft"
    answer = draft
    polished, reason = llm.rewrite(q, citations)
    if polished:
        # 模型只提供表述，业务边界声明由系统固定追加，不信任模型自行产出边界。
        answer = polished + "\n\n以上表述依据上方引用整理，结论须由岗位人员复核；系统不自动执行任何业务动作。"
        mode = "external_llm"
    else:
        # 模型不可用 / 超时 / 异常：自动回退草稿，并在 warning 里说明降级原因（不阻断问答）。
        answer = draft + "\n\n以上为检索增强草稿，结论须由岗位人员复核；系统不自动执行任何业务动作。"
        warning = (warning + " " if warning else "") + "本地模型未参与（%s），已回退检索草稿。" % reason
    return {"answer": answer, "mode": mode, "citations": citations, "warning": warning}


def llm_status():
    """本地模型连接状态，供前端展示。入参无；出参 llm.status() 的 dict；失败返回未启用结构。"""
    try:
        return llm.status()
    except Exception:
        return {"enabled": False, "reachable": False, "model_present": False,
                "model": "", "base_url": "", "message": "状态探测失败"}


def list_audit():
    """列出最近审计记录。入参无；出参记录列表；失败返回空列表。"""
    try:
        with _db() as conn:
            rows = conn.execute("SELECT * FROM audit ORDER BY id DESC LIMIT 100").fetchall()
        return [dict(r) for r in rows]
    except Exception:
        return []


def list_users():
    """列出组织与用户。入参无；出参用户列表；失败返回空列表。"""
    return [dict(u) for u in USERS]
