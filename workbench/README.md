# 门诊协同知识中枢（演示站）

参照「知味协同知识中枢」的形态，用门诊号源与分诊协作业务重做的一套**带登录、五模块、双人确认与审计**的演示系统。合成数据，不连接真实 HIS，不替代医疗判断。

## 一、技术栈

- 后端：Python 3.11+ / FastAPI / SQLite（标准库 sqlite3，数据文件随项目走）
- 前端：原生 HTML / CSS / JavaScript，无框架、无外部 CDN（仅访问统计脚本）
- 部署：单端口 HTTP 服务，监听 `PORT`，绑定 `0.0.0.0`

## 二、目录结构

```
workbench/
├─ app.py              FastAPI 路由层：解析请求、后端权限校验、调用 core
├─ serve.py            云端启动入口：自行读 PORT（不依赖 shell 展开 $PORT）
├─ config.yaml         统一配置：模型开关 / Ollama 地址 / 模型名 / 超时
├─ core/store.py       业务核心：账号、事件双人确认、知识库、RAG、审计（纯标准库）
├─ core/llm.py         本地模型接入：配置读取、标识脱敏、Ollama 调用、降级（纯标准库）
├─ requirements.txt    fastapi / uvicorn
├─ web/                前端：index.html + styles.css + app.js + favicon.svg
├─ test_core.py        核心层自测（24 项）
├─ test_http.py        HTTP 路由自测（21 项，用 stub 模拟 FastAPI）
├─ test_ollama.py      模型接入自测（17 项，mock 模型，无需真实 Ollama）
├─ preview_local.py    本机预览服务（标准库，直接调 core，含 /api/llm/status）
└─ data/workbench.db   SQLite 数据文件（首次启动自动建表并写入合成种子）
```

## 三、六个演示身份

| 身份 | 账号 | 密码 | 能做什么 |
|---|---|---|---|
| 门诊办主任 | manager | Demo123! | 知识维护、科室确认、窗口确认、审计 |
| 分诊主管 | dispatcher | Demo123! | 知识维护、科室确认、窗口确认 |
| 科室医生 | doctor | Demo123! | 检索、科室确认 |
| 导医 | guide | Demo123! | 检索、窗口确认 |
| 医务科 | compliance | Demo123! | 检索、审计（数据红线的签核位） |
| 平台管理员 | admin | Admin123! | 全部权限 + 用户清单 |

登录页点演示身份卡片可一键进入。

## 四、五个模块

1. **经营总览**：合成事件数、待确认数、知识条目、审计记录 + 不可越过的边界
2. **协作事件**：号源异常事件表格；科室确认与前厅确认两方独立操作，双方确认后状态变「已交接」
3. **Wiki 知识库**：按标题/正文/分类检索，带编号、版本、可见范围；有权限角色可新建
4. **RAG 智能问答**：带引用来源的检索增强回答；无引用明确拒答；急诊信号直接转急诊
5. **权限与审计**：审计日志（登录、检索、人工确认、知识写入）；用户清单仅管理员可见

## 五、三条硬边界

- **患者标识不出内网**：事件与日志一律用 `M-XXXX` 占位；送入模型的文本还会经 `llm.sanitize()` 二次脱敏
- **模型不在判定链**：越界 / 急诊 / 无引用由 core 的确定性规则先行判定并拒答，根本不会调用模型；模型只在"有授权引用且问题合规"后做表述润色，输出仍由系统追加固定边界声明
- **人工才有签核权**：前端隐藏按钮只是体验，后端 `require()` 是真正的权限边界，抓包直调接口也会被 403 拦下

## 五点五、接入本地模型（Ollama，可选）

默认关闭，问答走检索草稿，无需任何外部依赖。要启用本地模型润色：

```bash
# 1. 本机安装 Ollama 并拉取模型
ollama pull qwen2.5:7b
ollama serve                       # 默认监听 127.0.0.1:11434

# 2. 打开开关（config.yaml）
#   llm.enabled: true
#   llm.base_url: http://127.0.0.1:11434
#   llm.model: qwen2.5:7b

# 3. 验证
python test_ollama.py              # 17/17，mock 模型无需真实服务
# 总览页会显示「本地模型已就绪」，问答返回 mode=external_llm；
# 若 Ollama 没起或模型没拉，问答自动回退检索草稿并在 warning 里说明，不影响判定。
```

也可用环境变量覆盖配置：`WORKBENCH_LLM_ENABLED`、`WORKBENCH_LLM_BASE_URL`、`WORKBENCH_LLM_MODEL`。
`GET /api/llm/status` 可查看连接探测结果。模型只做表述改写，边界与引用始终由系统控制。

## 六、启动与自测

```bash
cd workbench
python test_core.py     # 24/24
python test_http.py     # 21/21
python test_ollama.py   # 17/17

# 本机预览（无需 FastAPI，直接调 core，含 Ollama 状态接口）
python preview_local.py  # http://127.0.0.1:8766

# 本地直接启动（若已装依赖）
python serve.py

# 云端部署：沙箱自动装 requirements.txt，用 serve.py 读 PORT 启动
# 启动命令：python serve.py
```

## 六点五、线上代理注意（踩过的坑）

- 反向代理会剥掉自定义请求头 `X-Access-Token`，令牌必须同时走 query 参数 `access_token`（前端 `api()` 已处理）。
- 分享站的 `sharecode` 首次访问后写入 HttpOnly Cookie，后续同源请求自动携带，浏览器正常；用 curl 调试时需带 Cookie 或每次附 `?sharecode=`。
- 启动命令不要写 `uvicorn ... --port $PORT`：部署沙箱直接 exec 命令、不展开 shell 变量，会报 `--port requires an argument`；必须用 `serve.py` 在 Python 内读 `os.environ["PORT"]`。

## 七、与参考站的对应

| 知味参考站 | 本系统 |
|---|---|
| 运营经理 / 后厨 / 前厅 / SaaS 管理员 | 门诊办 / 科室医生 / 导医 / 平台管理员（另加分诊主管、医务科） |
| 协作事件 + 后厨确认 + 前厅确认 | 号源协同事件 + 科室确认 + 前厅确认 |
| 过敏风险提示 | 患者标识红线提示（M-XXXX） |
| Wiki 版本与可见范围 | 制度条款编号 + 版本 + 可见范围 |
| RAG 引用与拒答 | 号源/分诊/制度/留痕四类问答，带 KB 编号 |
| 权限与审计 | 同结构，用户为门诊角色 |
