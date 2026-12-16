"""门诊协同知识中枢 HTTP 入口（FastAPI 路由层）。

职责边界：本文件只做三件事——解析请求、调用 core/store.py 的业务函数、按角色做后端权限校验。
所有业务判定都在 core 层，本地可用 stub 无框架自测；云端由 requirements.txt 安装真实 FastAPI。

启动：uvicorn app:app --host 0.0.0.0 --port $PORT
失败行为：鉴权失败统一 401；越权 403；业务失败由 core 返回 {"error": ...}，本层转成 400。
"""

import os
import sys

from fastapi import FastAPI, Request, HTTPException
from fastapi.responses import JSONResponse, FileResponse
from fastapi.staticfiles import StaticFiles

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from core import store

app = FastAPI(title="门诊协同知识中枢", docs_url=None, redoc_url=None)
WEB_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "web")


def _user(request):
    """从请求头或查询参数取令牌并解析用户。

    入参：Request 对象。
    出参：用户 dict。
    失败行为：令牌缺失或失效抛出 HTTPException(401)，前端收到后退回登录页。
    """
    token = request.headers.get("X-Access-Token") or request.query_params.get("access_token")
    user = store.current_user(token)
    if not user:
        raise HTTPException(status_code=401, detail="登录状态已失效，请重新登录")
    return user


@app.post("/api/auth/login")
async def login(request: Request):
    """登录接口。入参 JSON {username, password}；出参 {access_token, user}；失败 401。"""
    body = await request.json()
    data = store.authenticate(body.get("username"), body.get("password"))
    if not data:
        raise HTTPException(status_code=401, detail="账号或密码错误")
    store.audit(data["name"], "登录", data["username"], "登录成功，角色：" + data["role_label"])
    return {"access_token": data["token"], "user": {
        "name": data["name"], "username": data["username"], "role": data["role"],
        "role_label": data["role_label"], "organization": data["organization"],
    }}


@app.get("/api/auth/me")
async def me(request: Request):
    """恢复会话。入参带令牌的 Request；出参用户 dict；失败 401。"""
    return _user(request)


@app.post("/api/auth/logout")
async def logout(request: Request):
    """退出登录。入参带令牌的 Request；出参 {"message": ...}；令牌失效时仍返回成功。"""
    token = request.headers.get("X-Access-Token") or request.query_params.get("access_token")
    store.logout(token)
    return {"message": "已退出"}


@app.get("/api/dashboard")
async def dashboard(request: Request):
    """经营总览指标。入参带令牌 Request；出参指标 dict；失败 401。"""
    _user(request)
    return store.dashboard()


@app.get("/api/orders")
async def orders(request: Request):
    """号源协同事件列表。入参带令牌 Request；出参事件列表；失败 401。"""
    _user(request)
    return store.list_events()


@app.post("/api/orders/{event_id}/confirm")
async def confirm(event_id: str, request: Request):
    """双人确认。入参事件号、JSON {side, note}；出参 {message} 或 400。

    失败行为：角色不具备对应确认能力时返回 403——后端校验是真正的权限边界，
    前端隐藏按钮只是体验，抓包直接调接口也必须在这里被拦住。
    """
    user = _user(request)
    body = await request.json()
    side = body.get("side")
    capability = "department" if side == "department" else "front" if side == "front" else None
    if not capability or not store.require(user, capability):
        raise HTTPException(status_code=403, detail="当前角色无权执行该确认")
    result = store.confirm_event(event_id, side, user["name"])
    if "error" in result:
        raise HTTPException(status_code=400, detail=result["error"])
    return result


@app.get("/api/wiki")
async def wiki_list(request: Request, q: str = ""):
    """知识库检索。入参带令牌 Request 与查询串 q；出参条目列表；失败 401。

    管理层可见条目在此过滤——前端不显示不等于接口不返回，必须在服务端过滤。
    """
    user = _user(request)
    items = store.list_wiki(q)
    if not store.require(user, "management_doc"):
        items = [x for x in items if x.get("visibility") != "management"]
    return items


@app.post("/api/wiki")
async def wiki_create(request: Request):
    """新建知识条目。入参 JSON payload；出参 {message}；无权限 403，字段错误 400。"""
    user = _user(request)
    if not store.require(user, "wiki"):
        raise HTTPException(status_code=403, detail="当前角色无知识库编辑权限")
    result = store.upsert_wiki(await request.json(), user["name"])
    if "error" in result:
        raise HTTPException(status_code=400, detail=result["error"])
    return result


@app.put("/api/wiki/{doc_id}")
async def wiki_update(doc_id: str, request: Request):
    """更新知识条目。入参条目号与 JSON payload；出参 {message}；无权限 403。"""
    user = _user(request)
    if not store.require(user, "wiki"):
        raise HTTPException(status_code=403, detail="当前角色无知识库编辑权限")
    result = store.upsert_wiki(await request.json(), user["name"], doc_id=doc_id)
    if "error" in result:
        raise HTTPException(status_code=400, detail=result["error"])
    return result


@app.post("/api/rag/query")
async def rag(request: Request):
    """带引用的检索增强问答。入参 JSON {question, top_k}；出参 answer/citations/mode。

    失败行为：无引用或越界问题由 core 返回明确拒答，不编造条款；无权限角色看不到管理层条款。
    """
    user = _user(request)
    body = await request.json()
    question = (body.get("question") or "").strip()
    if not question:
        raise HTTPException(status_code=400, detail="请先输入要核对的问题")
    result = store.rag_query(question, user["role"], int(body.get("top_k") or 3))
    result["boundary"] = "回答仅供核对；不得据此自动改号源、调整分诊顺序或替代医疗判断。"
    store.audit(user["name"], "知识检索", question[:60], "模式：" + result["mode"])
    return result


@app.get("/api/llm/status")
async def llm_status(request: Request):
    """本地模型状态。入参带令牌 Request；出参 llm.status() 的连接探测结果；失败 401。"""
    _user(request)
    return store.llm_status()


@app.get("/api/audit")
async def audit_list(request: Request):
    """审计日志。入参带令牌 Request；出参记录列表；无权限 403。"""
    user = _user(request)
    if not store.require(user, "audit"):
        raise HTTPException(status_code=403, detail="当前角色无审计查看权限")
    return store.list_audit()


@app.get("/api/admin/users")
async def admin_users(request: Request):
    """组织与用户清单。入参带令牌 Request；出参用户列表；仅平台管理员 200，其余 403。"""
    user = _user(request)
    if not store.require(user, "users"):
        raise HTTPException(status_code=403, detail="仅平台管理员可查看用户清单")
    return store.list_users()


@app.get("/")
async def index():
    """首页。入参无；出参 web/index.html；失败行为：文件缺失时由框架返回 404。"""
    return FileResponse(os.path.join(WEB_DIR, "index.html"))


app.mount("/", StaticFiles(directory=WEB_DIR, html=True), name="web")
