# personalweb

My personal website. A place to showcase my projects, thoughts, and continuous growth in computer science.

> 杨美玲 · f25011412 · 「开源创新思维」课程作业仓库

---

## 一、FDE 九阶段作业：门诊预约与分诊协作

按 FDE（Forward Deployed Engineer）九阶段流程，交付门诊场景的发现、调研、方案与提示词。
结构直接对齐线上训练站（`fde-discovery-lab`，开源来源 `kalyvask/fde-simulation @536ab61`）：**9 阶段 / 27 项任务 / 9 道关卡 / 六视角 36 问 / 7 维评分**。

### 1. 交付文件

| 文件 | 内容 |
|---|---|
| [技术方案.docx](<docs/技术方案.docx>) | **主交付**：16 章、40 张表，Word 可直接打开 |
| [技术方案.md](<docs/技术方案.md>) | 同源 Markdown：27 条需求追溯矩阵、架构、接口、权限、红线、部署、harness |
| [提示词.md](<docs/提示词.md>) | 10 条提示词（P0–P9），逐条挂到站点任务号与评分维度 |
| [00-九阶段基线.md](<docs/00-九阶段基线.md>) | 站点原样基线：阶段、任务、关卡、工具、36 问、评分维度 |

### 2. 过程文档（阶段 1–2）

| 文件 | 内容 |
|---|---|
| [01-业务挖掘.md](<docs/01-业务挖掘.md>) | S1-1 — S1-3：业务机会、指标基线、决策链 |
| [04-现状流程图.md](<docs/04-现状流程图.md>) | S2-2：现状泳道图与四条异常路径 |
| [02-调研记录.md](<docs/02-调研记录.md>) | S2-1：六视角 36 问、36 条证据、五处矛盾 |
| [02-调研记录.csv](<docs/02-调研记录.csv>) | 同批证据的机读版（36 行 × 9 列） |
| [03-现场调研分析.md](<docs/03-现场调研分析.md>) | S2-3：四来源收敛、证据台账、问题优先级 |
| [05-项目资料清单.md](<docs/05-项目资料清单.md>) | 原有 4 份资料：版本、位置、可信度、缺口 |
| [06-附录-课件与线上站点差异清单.md](<docs/06-附录-课件与线上站点差异清单.md>) | 课件 27 项任务与线上站的 7 条差异 |

### 3. 报价包（六件套）

进 `docs/报价包/`，按「成本拆解 → 人天单价 → Token → 部署 → ROI → 报价单」六项一条链，六处数字互相咬合。

| 文件 | 内容 |
|---|---|
| [00-六件套与咬合校验.md](<docs/报价包/00-六件套与咬合校验.md>) | 六项清单 + 六条咬合点逐条复算（先看这份） |
| [01-成本拆解表.csv](<docs/报价包/01-成本拆解表.csv>) | 人力 / 模型 / 服务器 / 数据 / 运维 → **360,950** |
| [02-人天估算与单价表.csv](<docs/报价包/02-人天估算与单价表.csv>) | 95 人天 × 2,450 = 232,750；成本 1,960 |
| [03-Token月成本测算表.csv](<docs/报价包/03-Token月成本测算表.csv>) | 基准档 0 元（私有化）+ 三档云端 API 对照 |
| [04-部署方案对比表.csv](<docs/报价包/04-部署方案对比表.csv>) | 四方案对比 + 40,000 推荐配置单（10 个部件） |
| [05-客户ROI一页纸.md](<docs/报价包/05-客户ROI一页纸.md>) | 保守 4.8 年 / 中性 1.66 年 / 乐观首年回正 |
| [06-正式报价单.md](<docs/报价包/06-正式报价单.md>) | 首年 360,950、两年 419,750，含超量条款 |

核心口径：**实施费 302,150**（人力 232,750 + 数据 29,400 + 硬件 40,000）+ **年服务费 58,800** = 首年 360,950；成本 296,760，毛利 64,190（17.8%）。

### 4. 仓库结构

```
personalweb/
├─ README.md                      本文件
├─ INDEX 首页                      index.html（Pages 入口）
├─ LICENSE                        MIT
├─ docs/
│  ├─ 00-九阶段基线.md             站点原样结构
│  ├─ 01-业务挖掘.md
│  ├─ 02-调研记录.md / .csv
│  ├─ 03-现场调研分析.md
│  ├─ 04-现状流程图.md
│  ├─ 05-项目资料清单.md
│  ├─ 06-附录-课件与线上站点差异清单.md
│  ├─ 技术方案.md                 ← 主交付
│  ├─ 技术方案.docx               ← 主交付（Word）
│  ├─ 提示词.md
│  └─ 报价包/                     六件套（00 索引 + 01–06）
├─ src/
│  └─ README.md                   早期代码占位
├─ workbench/                     阶段 5 可运行工作台（门诊协同知识中枢）
│  ├─ README.md                   运行方式、角色、接口、Ollama 启用说明
│  ├─ app.py                      FastAPI 路由层
│  ├─ serve.py                    云端启动入口（读 PORT）
│  ├─ config.yaml                 统一配置（本地模型默认关闭）
│  ├─ core/                       业务核心 store.py + 本地模型客户端 llm.py
│  ├─ web/                        前端：登录页 + 五模块工作台
│  ├─ test_core.py / test_http.py / test_ollama.py   自测（24+21+17 项）
│  └─ preview_local.py            纯标准库本地预览服务
└─ f25011412-…-软件许可测试报告.docx/.pdf   上一轮课程作业
```

### 4.1 可运行工作台（阶段 5 落地）

[workbench/](<workbench/README.md>) 是把上面方案落成的一个可登录、可对话的业务工作台：五模块（门诊总览 / 号源协同事件 / 制度知识库 / 有依据的 RAG 问答 / 权限与审计）、六角色权限、双人确认、带制度引用的问答与全程审计。

- 本地运行：`cd workbench && pip install -r requirements.txt && python serve.py`
- 自测：核心 24/24、HTTP 21/21、Ollama 17/17，全部通过
- 本地模型：`config.yaml` 的 `llm.enabled` 默认关闭；启用后模型只做表述润色，不进入判定链
- 线上演示：部署于 WorkBuddy 应用，登录账号见 [workbench/README.md](<workbench/README.md>)

### 5. 技术栈与三条硬边界

`Python 3.11 · FastAPI · Ollama 本地部署 · 自建 harness`，不替换框架，不引入未要求的中间件：知识库用 SQLite 存索引，评测用 YAML 用例，日志用标准库。

1. 模型不在判定链上：号源结论由确定性规则算，模型只负责翻译与补全；
2. 关卡不由模型签核：模型只打分，具名确认人签结论；
3. 数据双层脱敏：入模型前一次、出站再一次。

### 6. 自查命令

```bash
# 27 个任务号是否齐全（期望 27）
grep -oE "S[1-9]-[1-3]" docs/技术方案.md | sort -u | wc -l
# 九阶段 id 是否齐全（期望 9）
grep -oE "opportunity|discovery|definition|solution|build|validation|pilot|handoff|operation" docs/技术方案.md | sort -u | wc -l
# 提示词是否 10 条（期望 10）
grep -cE "^## P[0-9] " docs/提示词.md
# 报价包五块是否加总等于表内合计（期望 True）
python -c "import csv;a=[int(x[3]) for x in list(csv.reader(open('docs/报价包/01-成本拆解表.csv',encoding='utf-8-sig')))[1:7]];print(sum(a[:-1])==a[-1])"
```

> 完成度如实标注：阶段 1 已完成；阶段 2 为 `24/36`（直接证据 24、间接 7、缺口 5），G2 只能「有条件通过」；阶段 3 未开始；阶段 4 方案待三方评审；阶段 5 已落地一个可运行工作台（见 `workbench/`）；阶段 6–9 未开始。

---

## 二、课程作业（上一轮）

《开源创新思维》平时作业报告 —— Apache Commons Text 软件许可合规检测

- [在线预览（PDF）](<f25011412-杨美玲-Apache Commons Text-软件许可测试报告.pdf>)
- [Word 原文件](<f25011412-杨美玲-Apache Commons Text-软件许可测试报告.docx>)

> 扫描对象：apache/commons-text（Apache-2.0）　工具：ScanCode Toolkit 32.5.0
