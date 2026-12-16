import json, os, sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs
BASE = os.getcwd(); WEB = os.path.join(BASE, "web"); sys.path.insert(0, BASE)
from core import store

class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def send_json(self, code, obj):
        d = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code); self.send_header("Content-Type","application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(d))); self.end_headers(); self.wfile.write(d)
    def body(self):
        return json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
    def token(self, q): return self.headers.get("X-Access-Token") or q.get("access_token",[None])[0]
    def user(self, q):
        u = store.current_user(self.token(q))
        if not u: self.send_json(401, {"detail":"登录状态已失效，请重新登录"})
        return u
    def static(self, path):
        rel = path.lstrip("/") or "index.html"; fp = os.path.join(WEB, rel)
        if not os.path.abspath(fp).startswith(os.path.abspath(WEB)) or not os.path.isfile(fp):
            self.send_response(404); self.end_headers(); return
        mime = {".html":"text/html; charset=utf-8",".css":"text/css; charset=utf-8",
                ".js":"application/javascript; charset=utf-8",".svg":"image/svg+xml"}.get(os.path.splitext(fp)[1],"application/octet-stream")
        d = open(fp,"rb").read(); self.send_response(200); self.send_header("Content-Type",mime)
        self.send_header("Content-Length",str(len(d))); self.end_headers(); self.wfile.write(d)
    def do_GET(self):
        p=urlparse(self.path); path=p.path; q=parse_qs(p.query)
        try:
            if not path.startswith("/api/"): return self.static(path)
            if path=="/api/auth/me":
                u=self.user(q); return self.send_json(200,u) if u else None
            u=self.user(q)
            if not u: return
            if path=="/api/dashboard": return self.send_json(200,store.dashboard())
            if path=="/api/orders": return self.send_json(200,store.list_events())
            if path=="/api/wiki":
                items=store.list_wiki(q.get("q",[""])[0])
                if not store.require(u,"management_doc"): items=[x for x in items if x.get("visibility")!="management"]
                return self.send_json(200,items)
            if path=="/api/llm/status": return self.send_json(200,store.llm_status())
            if path=="/api/audit":
                if not store.require(u,"audit"): return self.send_json(403,{"detail":"当前角色无审计查看权限"})
                return self.send_json(200,store.list_audit())
            if path=="/api/admin/users":
                if not store.require(u,"users"): return self.send_json(403,{"detail":"仅平台管理员可查看用户清单"})
                return self.send_json(200,store.list_users())
            return self.send_json(404,{"detail":"接口不存在"})
        except Exception as exc: return self.send_json(400,{"detail":str(exc)})
    def do_POST(self):
        p=urlparse(self.path); path=p.path; q=parse_qs(p.query)
        try:
            if path=="/api/auth/login":
                b=self.body(); data=store.authenticate(b.get("username"),b.get("password"))
                if not data: return self.send_json(401,{"detail":"账号或密码错误"})
                store.audit(data["name"],"登录",data["username"],"登录成功，角色："+data["role_label"])
                return self.send_json(200,{"access_token":data["token"],"user":{"name":data["name"],"username":data["username"],"role":data["role"],"role_label":data["role_label"],"organization":data["organization"]}})
            if path=="/api/auth/logout": store.logout(self.token(q)); return self.send_json(200,{"message":"已退出"})
            u=self.user(q)
            if not u: return
            parts=path.strip("/").split("/")
            if len(parts)==4 and parts[1]=="orders" and parts[3]=="confirm":
                b=self.body(); side=b.get("side"); cap="department" if side=="department" else "front" if side=="front" else None
                if not cap or not store.require(u,cap): return self.send_json(403,{"detail":"当前角色无权执行该确认"})
                r=store.confirm_event(parts[2],side,u["name"]); return self.send_json(400 if "error" in r else 200,r)
            if path=="/api/wiki":
                if not store.require(u,"wiki"): return self.send_json(403,{"detail":"当前角色无知识库编辑权限"})
                r=store.upsert_wiki(self.body(),u["name"]); return self.send_json(400 if "error" in r else 200,r)
            if path=="/api/rag/query":
                b=self.body(); question=(b.get("question") or "").strip()
                if not question: return self.send_json(400,{"detail":"请先输入要核对的问题"})
                r=store.rag_query(question,u["role"],int(b.get("top_k") or 3))
                r["boundary"]="回答仅供核对；不得据此自动改号源、调整分诊顺序或替代医疗判断。"
                store.audit(u["name"],"知识检索",question[:60],"模式："+r["mode"]); return self.send_json(200,r)
            return self.send_json(404,{"detail":"接口不存在"})
        except Exception as exc: return self.send_json(400,{"detail":str(exc)})
    def do_PUT(self):
        p=urlparse(self.path); q=parse_qs(p.query)
        try:
            u=self.user(q)
            if not u: return
            parts=p.path.strip("/").split("/")
            if len(parts)==3 and parts[1]=="wiki":
                if not store.require(u,"wiki"): return self.send_json(403,{"detail":"当前角色无知识库编辑权限"})
                r=store.upsert_wiki(self.body(),u["name"],doc_id=parts[2]); return self.send_json(400 if "error" in r else 200,r)
            return self.send_json(404,{"detail":"接口不存在"})
        except Exception as exc: return self.send_json(400,{"detail":str(exc)})

print("本地预览(含Ollama状态): http://127.0.0.1:8766", flush=True)
ThreadingHTTPServer(("127.0.0.1",8766),H).serve_forever()
