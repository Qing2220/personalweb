"""本地大模型接入层（Ollama）。

硬边界（与作业可信约束一致）：
- 本模块**不参与判定**。是否拒答、是否急诊、是否有越界，全部由 core/store.py 的确定性规则决定，
  只有"有授权引用且问题合规"时，store 才会把引用片段交给本模块做表述润色。
- 送进模型的内容只有：脱敏后的用户问题 + 已按角色过滤的引用片段。患者标识先经 sanitize 清除。
- 模型返回的文本只是"表述层"，store 会再拼上固定边界声明与引用清单，且模型失败自动降级，
  因此即使模型不可用或胡说，也不影响判定与引用，业务安全不依赖模型。
- 只用 Python 标准库 urllib 调用 Ollama HTTP API，不引入任何第三方依赖。

对外接口：
- config() -> dict：读取 config.yaml 的 llm 段（含环境变量覆盖）。
- status() -> dict：探测 Ollama 是否可达、目标模型是否已拉取。
- rewrite(question, citations) -> tuple[str | None, str]：润色回答，成功返回 (文本, mode)，
  不可用 / 超时 / 异常返回 (None, 原因)，由 store 回退检索草稿。
"""

import json
import os
import re
import urllib.request

_CONFIG_PATH = os.environ.get(
    "WORKBENCH_CONFIG",
    os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "config.yaml"),
)

# 患者标识正则：姓名占位 M-XXXX、手机号、身份证、就诊卡号。命中一律替换为占位符。
_SENSITIVE = [
    (re.compile(r"M-\d{3,6}", re.I), "M-XXXX"),
    (re.compile(r"(?<!\d)\d{17}[\dXx](?![\dXx])"), "[证件号]"),
    (re.compile(r"1[3-9]\d{9}"), "[手机号]"),
    (re.compile(r"(?<!\d)\d{8,12}(?!\d)"), "[卡号]"),
]

# 系统提示词：把模型严格限定为"表述改写者"，禁止它新增事实或做业务判定。
_SYSTEM_PROMPT = (
    "你是门诊制度问答的表述助手，不是决策者。\n"
    "规则：\n"
    "1. 只能根据提供的【授权制度片段】用自然语言重述处置方式，不得新增片段之外的任何事实、数字或规定。\n"
    "2. 禁止给出诊断、处方、用药剂量，禁止替岗位人员承诺号源结果或分诊顺序。\n"
    "3. 禁止输出任何患者标识信息。\n"
    "4. 若片段不足以回答问题，只回答：依据不足，请转人工核对。\n"
    "5. 回答用中文，控制在 160 字以内，语气客观克制。"
)


def _parse_config(path):
    """解析极简 YAML（仅支持本文件用到的两层 key: value 结构）。

    入参：path 配置文件路径。
    出参：嵌套 dict，如 {"llm": {...}, "app": {...}}。
    失败行为：文件不存在或格式异常时返回空 dict，由调用方用默认值兜底。
    """
    data = {}
    try:
        with open(path, "r", encoding="utf-8") as handle:
            current = None
            for raw in handle:
                line = raw.rstrip("\n")
                if not line.strip() or line.lstrip().startswith("#"):
                    continue
                if not line.startswith(" "):
                    key, sep, value = line.partition(":")
                    if not sep:
                        continue
                    key = key.strip()
                    value = value.strip()
                    if value == "":
                        current = key
                        data[current] = {}
                    else:
                        data[key] = _cast(value)
                        current = None
                elif current:
                    key, sep, value = line.strip().partition(":")
                    if sep:
                        data[current][key.strip()] = _cast(value.strip())
    except (OSError, UnicodeError):
        return {}
    return data


def _cast(value):
    """把配置字符串转成布尔 / 数字 / 字符串。入参 str；出参对应类型。"""
    lowered = value.lower()
    if lowered in ("true", "yes", "on"):
        return True
    if lowered in ("false", "no", "off"):
        return False
    if re.fullmatch(r"-?\d+", value):
        return int(value)
    if re.fullmatch(r"-?\d+\.\d+", value):
        return float(value)
    return value.strip('"').strip("'")


def config():
    """返回 llm 配置，环境变量优先于 config.yaml。

    入参无；出参含 enabled/base_url/model/timeout/temperature 的 dict。
    环境变量：WORKBENCH_LLM_ENABLED、WORKBENCH_LLM_BASE_URL、WORKBENCH_LLM_MODEL。
    """
    raw = _parse_config(_CONFIG_PATH).get("llm", {})
    cfg = {
        "enabled": False,
        "base_url": "http://127.0.0.1:11434",
        "model": "qwen2.5:7b",
        "timeout": 4,
        "temperature": 0.2,
    }
    cfg.update({k: v for k, v in raw.items() if k in cfg})
    env_map = {
        "WORKBENCH_LLM_ENABLED": ("enabled", _cast),
        "WORKBENCH_LLM_BASE_URL": ("base_url", str),
        "WORKBENCH_LLM_MODEL": ("model", str),
    }
    for env_name, (key, caster) in env_map.items():
        if os.environ.get(env_name) is not None:
            cfg[key] = caster(os.environ[env_name])
    return cfg


def sanitize(text):
    """清除患者标识，保证不进入模型上下文。入参任意文本；出参脱敏字符串。"""
    result = str(text or "")
    for pattern, placeholder in _SENSITIVE:
        result = pattern.sub(placeholder, result)
    return result


def status():
    """探测 Ollama 可达性与目标模型是否已拉取。

    入参无；出参 {enabled, reachable, model_present, model, base_url, message}。
    失败行为：网络异常一律返回 reachable=False，不抛异常。
    """
    cfg = config()
    result = {
        "enabled": bool(cfg["enabled"]), "reachable": False, "model_present": False,
        "model": cfg["model"], "base_url": cfg["base_url"], "message": "",
    }
    if not result["enabled"]:
        result["message"] = "本地模型未启用（config.yaml llm.enabled=false）"
        return result
    try:
        req = urllib.request.Request(str(cfg["base_url"]).rstrip("/") + "/api/tags")
        with urllib.request.urlopen(req, timeout=float(cfg["timeout"])) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        result["reachable"] = True
        names = [m.get("name", "") for m in payload.get("models", [])]
        target = str(cfg["model"])
        result["model_present"] = any(n == target or n.startswith(target.split(":")[0] + ":") for n in names)
        result["message"] = "Ollama 已连接" if result["model_present"] else "Ollama 已连接，但未找到目标模型，请先 pull"
    except Exception as exc:
        result["message"] = "Ollama 不可达：%s" % type(exc).__name__
    return result


def rewrite(question, citations):
    """把检索到的授权片段交给本地模型做表述改写。

    入参：question 用户问题，citations 引用 dict 列表（已按角色过滤）。
    出参：成功 (改写文本, "external_llm")；不可用 / 超时 / 异常 (None, 原因字符串)。
    失败行为：任何异常都返回 None，由 store 回退检索草稿，绝不影响判定链。
    """
    cfg = config()
    if not cfg["enabled"]:
        return None, "本地模型未启用"
    safe_question = sanitize(question)
    # 只把脱敏后的标题、版本、原文片段送进模型，绝不带患者标识或越权条款。
    excerpt_lines = []
    for c in citations:
        excerpt_lines.append(
            "[%s]《%s》(%s)：%s" % (
                sanitize(c.get("id", "")), sanitize(c.get("title", "")),
                sanitize(c.get("version", "")), sanitize(c.get("excerpt", "")),
            )
        )
    prompt = "现场问题：%s\n\n授权制度片段（仅可依据这些内容回答）：\n%s" % (
        safe_question, "\n".join(excerpt_lines),
    )
    body = {
        "model": cfg["model"],
        "stream": False,
        "options": {"temperature": float(cfg["temperature"])},
        "messages": [
            {"role": "system", "content": _SYSTEM_PROMPT},
            {"role": "user", "content": prompt},
        ],
    }
    try:
        endpoint = str(cfg["base_url"]).rstrip("/") + "/api/chat"
        request = urllib.request.Request(
            endpoint,
            data=json.dumps(body).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(request, timeout=float(cfg["timeout"])) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        text = (payload.get("message") or {}).get("content", "").strip()
        if not text:
            return None, "模型返回为空"
        return sanitize(text), "external_llm"
    except Exception as exc:
        return None, "模型调用失败：%s" % type(exc).__name__
