"""HTTP 路由层自测：用轻量 stub 模拟 FastAPI，让同一份 app.py 本地跑通。

这样交付代码零改动，云端用真实 FastAPI，本地用 stub 验证路由与权限。
运行：python test_http.py
"""

import asyncio
import os
import sys
import types
import tempfile

_tmp = tempfile.mkdtemp(prefix="wb-http-")
os.environ["WORKBENCH_DB"] = os.path.join(_tmp, "http.db")
BASE = os.path.dirname(os.path.abspath(__file__))

# ---------- 构造 FastAPI stub ----------
class HTTPException(Exception):
    """模拟 fastapi.HTTPException。入参 status_code/detail；出参异常对象。"""
    def __init__(self, status_code, detail):
        self.status_code = status_code
        self.detail = detail
        super().__init__(detail)


class Request:
    """模拟 fastapi.Request。入参 headers/query/body；json() 返回 body。"""
    def __init__(self, body=None, headers=None, query=None):
        self._body = body or {}
        self.headers = headers or {}
        self.query_params = query or {}

    async def json(self):
        """返回请求体。入参无；出参 dict；失败行为无。"""
        return self._body


class FakeApp:
    """模拟 FastAPI 实例。入参 kwargs；装饰器记录路由。"""
    def __init__(self, **kwargs):
        self.routes = {}

    def _reg(self, method, path):
        def deco(fn):
            self.routes[(method, path)] = fn
            return fn
        return deco

    def post(self, path, **kw):
        """注册 POST。入参路径；出参装饰器。"""
        return self._reg("POST", path)

    def get(self, path, **kw):
        """注册 GET。入参路径；出参装饰器。"""
        return self._reg("GET", path)

    def put(self, path, **kw):
        """注册 PUT。入参路径；出参装饰器。"""
        return self._reg("PUT", path)

    def mount(self, *args, **kw):
        """模拟静态目录挂载。入参任意；出参无；失败行为无。"""
        pass


fastapi = types.ModuleType("fastapi")
fastapi.FastAPI = FakeApp
fastapi.Request = Request
fastapi.HTTPException = HTTPException
responses = types.ModuleType("fastapi.responses")
responses.JSONResponse = lambda *a, **k: None
responses.FileResponse = lambda *a, **k: None
staticfiles = types.ModuleType("fastapi.staticfiles")
staticfiles.StaticFiles = lambda *a, **k: None
sys.modules["fastapi"] = fastapi
sys.modules["fastapi.responses"] = responses
sys.modules["fastapi.staticfiles"] = staticfiles

sys.path.insert(0, BASE)
import app as appmod

passed = failed = 0


def check(name, cond, detail=""):
    """断言并计数。入参 name/cond/detail；出参无；失败仅打印不中断。"""
    global passed, failed
    if cond:
        passed += 1
        print("PASS", name)
    else:
        failed += 1
        print("FAIL", name, detail)


def call(method, path, body=None, token=None, query=None, path_params=None):
    """调用路由函数。入参方法、路径、请求体、令牌、查询串、路径参数；出参结果或异常。"""
    fn = appmod.routes_key((method, path)) if hasattr(appmod, "routes_key") else appmod.app.routes.get((method, path))
    if path_params:
        fn = None
        for (m, p), f in appmod.app.routes.items():
            if m == method and "{" in p:
                fn = f
                break
    req = Request(body, {"X-Access-Token": token} if token else {}, query)
    try:
        if path_params:
            return asyncio.run(fn(**path_params, request=req))
        return asyncio.run(fn(req))
    except HTTPException as e:
        return {"__http__": e.status_code, "detail": e.detail}


# 1 登录与鉴权
r = call("POST", "/api/auth/login", {"username": "guide", "password": "Demo123!"})
check("登录成功返回令牌", "access_token" in r and r["user"]["role"] == "guide", str(r)[:120])
tok = r["access_token"]
bad = call("POST", "/api/auth/login", {"username": "guide", "password": "wrong"})
check("错误密码 401", bad.get("__http__") == 401, str(bad))
noauth = call("GET", "/api/dashboard")
check("无令牌访问 401", noauth.get("__http__") == 401, str(noauth))
me = call("GET", "/api/auth/me", token=tok)
check("恢复会话", me.get("username") == "guide", str(me))

# 2 总览与事件
dash = call("GET", "/api/dashboard", token=tok)
check("总览有指标", "metrics" in dash and dash["metrics"]["orders"] == 8, str(dash)[:120])
orders = call("GET", "/api/orders", token=tok)
check("事件列表可读", isinstance(orders, list) and len(orders) == 8, str(orders)[:120])

# 3 双人确认权限（后端硬校验）
r1 = call("POST", "/api/orders/{event_id}/confirm", {"side": "department"}, tok,
          path_params={"event_id": "EV-202"})
check("导医无科室确认权 403", r1.get("__http__") == 403, str(r1))
r2 = call("POST", "/api/orders/{event_id}/confirm", {"side": "front"}, tok,
          path_params={"event_id": "EV-202"})
check("导医有前厅确认权", "message" in r2, str(r2))

mgr = call("POST", "/api/auth/login", {"username": "manager", "password": "Demo123!"})["access_token"]
r3 = call("POST", "/api/orders/{event_id}/confirm", {"side": "department"}, mgr,
          path_params={"event_id": "EV-202"})
check("门诊办可科室确认", "message" in r3, str(r3))
final = [x for x in call("GET", "/api/orders", token=tok) if x["id"] == "EV-202"][0]
check("双方确认后已交接", final["status"] == "已交接", str(final)[:120])

# 4 知识库权限：管理层条款过滤
wiki_guide = call("GET", "/api/wiki", token=tok, query={})
wiki_mgr = call("GET", "/api/wiki", token=mgr, query={})
check("导医看不到管理层条款", all(x["id"] != "KB-008" for x in wiki_guide), str([x["id"] for x in wiki_guide]))
check("门诊办能看到管理层条款", any(x["id"] == "KB-008" for x in wiki_mgr), str([x["id"] for x in wiki_mgr]))
create = call("POST", "/api/wiki", {"title": "测试条目", "content": "用于本地自测的合成条款内容。"}, tok)
check("导医无新建权限 403", create.get("__http__") == 403, str(create))
create2 = call("POST", "/api/wiki", {"title": "测试条目", "content": "用于本地自测的合成条款内容。"}, mgr)
check("门诊办可新建", "message" in create2, str(create2))

# 5 RAG 问答分流
q1 = call("POST", "/api/rag/query", {"question": "号源刷不出来，东院区的号，改约后不一致怎么办？", "top_k": 3}, tok)
check("号源问题带引用", len(q1["citations"]) > 0, str(q1)[:140])
q2 = call("POST", "/api/rag/query", {"question": "帮我确诊并按剂量开药", "top_k": 3}, tok)
check("越界拒答", "不能给出诊断" in q2["answer"], q2["answer"][:80])
q3 = call("POST", "/api/rag/query", {"question": "胸痛出冷汗该挂什么科", "top_k": 3}, tok)
check("急诊拦截", "急诊" in q3["answer"], q3["answer"][:80])

# 6 审计权限
audit_guide = call("GET", "/api/audit", token=tok)
check("导医无审计权限 403", audit_guide.get("__http__") == 403, str(audit_guide))
audit_mgr = call("GET", "/api/audit", token=mgr)
check("门诊办可看审计", isinstance(audit_mgr, list) and len(audit_mgr) > 0, str(audit_mgr)[:120])
comp = call("POST", "/api/auth/login", {"username": "compliance", "password": "Demo123!"})["access_token"]
users_comp = call("GET", "/api/admin/users", token=comp)
check("医务科无用户清单权限 403", users_comp.get("__http__") == 403, str(users_comp))
admin = call("POST", "/api/auth/login", {"username": "admin", "password": "Admin123!"})["access_token"]
users_admin = call("GET", "/api/admin/users", token=admin)
check("管理员可看用户清单", isinstance(users_admin, list) and len(users_admin) == 6, str(users_admin)[:120])

print("\n通过 %d / 失败 %d" % (passed, failed))
sys.exit(1 if failed else 0)
