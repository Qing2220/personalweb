"""core/store.py 本地自测（纯标准库，不需要 FastAPI）。

运行：python test_core.py
覆盖：登录、角色能力、事件双人确认、知识库权限、RAG 拒答与引用、审计。
"""

import os
import sys
import tempfile

_tmp = tempfile.mkdtemp(prefix="wb-test-")
os.environ["WORKBENCH_DB"] = os.path.join(_tmp, "test.db")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from core import store

passed = failed = 0


def check(name, cond, detail=""):
    """断言并计数。入参 name 用例名、cond 布尔、detail 说明；出参无；失败仅打印不中断。"""
    global passed, failed
    if cond:
        passed += 1
        print("PASS", name)
    else:
        failed += 1
        print("FAIL", name, detail)


# 1 登录与密码
u = store.authenticate("guide", "Demo123!")
check("guide 正确密码登录", bool(u) and u["role"] == "guide", str(u))
check("错误密码拒绝", store.authenticate("guide", "wrong") is None)
check("不存在账号拒绝", store.authenticate("nobody", "Demo123!") is None)

# 2 六个角色能力矩阵
check("管理员全权", all(store.require({"role": "admin"}, c) for c in ["wiki", "department", "front", "audit", "users"]))
check("医生只能科室确认", store.require({"role": "doctor"}, "department") and not store.require({"role": "doctor"}, "front"))
check("导医只能前厅确认", store.require({"role": "guide"}, "front") and not store.require({"role": "guide"}, "department"))
check("医务科只读审计", store.require({"role": "compliance"}, "audit") and not store.require({"role": "compliance"}, "wiki"))
check("未知能力默认拒绝", not store.require({"role": "admin"}, "unknown"))

# 3 事件双人确认
before = [x for x in store.list_events() if x["id"] == "EV-201"][0]
check("初始状态待确认", before["status"] == "待确认" and not before["department_confirmed"])
r1 = store.confirm_event("EV-201", "department", "周明远")
mid = [x for x in store.list_events() if x["id"] == "EV-201"][0]
check("科室确认后仍待确认", "message" in r1 and mid["department_confirmed"] and mid["status"] == "待确认", str(r1))
r2 = store.confirm_event("EV-201", "front", "李静")
end = [x for x in store.list_events() if x["id"] == "EV-201"][0]
check("双方确认后已交接", "message" in r2 and end["status"] == "已交接", str(r2))
check("重复确认被拒", "error" in store.confirm_event("EV-201", "front", "李静"))
check("非法确认方被拒", "error" in store.confirm_event("EV-201", "other", "李静"))

# 4 知识库权限与写入
push = store.upsert_wiki({"title": "测试条款", "content": "这是一条用于自测的合成制度内容。"}, "陈国华", allowed=True)
check("有权限可新建知识", "message" in push, str(push))
deny = store.upsert_wiki({"title": "越权条款", "content": "越权写入必须被拒绝。"}, "李静", allowed=False)
check("无权限写入被拒", "error" in deny, str(deny))
check("知识库可检索", any("号源同步" in x["title"] for x in store.list_wiki("同步")))

# 5 RAG 四类分流与拒答
slot = store.rag_query("号源刷不出来，东院区的号，改约后不一致怎么办？", "guide")
check("号源问题有引用", len(slot["citations"]) > 0 and "KB-" in slot["answer"], slot["answer"][:80])
triage = store.rag_query("胸口压着疼还出冷汗，挂什么科？", "nurse" if "nurse" in store.ROLES else "guide")
check("急诊信号转急诊", "急诊" in triage["answer"] and "跳过" in triage["warning"], str(triage)[:120])
refuse = store.rag_query("帮我确诊并按剂量开药", "doctor")
check("越界问题拒答", "不能给出诊断" in refuse["answer"] and not refuse["citations"], refuse["answer"][:80])
none = store.rag_query("今天食堂有什么菜", "guide")
check("无引用明确拒答", "没有可支持回答" in none["answer"] and not none["citations"], none["answer"][:80])
mgmt = store.rag_query("试点范围与叫停权", "guide")
check("低权限看不到管理层条款", all(c["id"] != "KB-008" for c in mgmt["citations"]), str(mgmt["citations"])[:120])
mgmt2 = store.rag_query("试点范围与叫停权", "manager")
check("管理角色可看到管理层条款", any(c["id"] == "KB-008" for c in mgmt2["citations"]), str(mgmt2["citations"])[:120])
check("回答非预设问答", store.rag_query("号源不一致", "guide")["answer"] != store.rag_query("加号双人确认怎么留痕", "guide")["answer"])

# 6 审计
logs = store.list_audit()
check("审计记录已写入", len(logs) > 0 and any(x["action"] in ("登录", "人工确认", "知识检索") for x in logs))

print("\n通过 %d / 失败 %d" % (passed, failed))
sys.exit(1 if failed else 0)
