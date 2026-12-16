"""本地模型接入自测（纯标准库，不需要真实 Ollama）。

运行：python test_ollama.py
覆盖：模型启用走 external_llm、模型失败自动降级草稿、判定链不被模型绕过、
      患者标识脱敏、配置读取与环境变量覆盖。
手法：用 unittest.mock 替换 llm.rewrite / llm.status，不发起真实网络请求。
"""

import os
import sys
import tempfile
from unittest import mock

_tmp = tempfile.mkdtemp(prefix="wb-llm-test-")
os.environ["WORKBENCH_DB"] = os.path.join(_tmp, "test.db")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from core import llm, store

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


Q_SLOT = "号源刷不出来，东院区的号改约后不一致怎么办？"

# 1 模型启用且有引用：走 external_llm，回答用模型文本，引用仍在，边界声明仍在
with mock.patch.object(llm, "rewrite", return_value=("依据号源同步规则，请以 HIS 最终号源为准。", "external_llm")):
    ok = store.rag_query(Q_SLOT, "guide")
check("模型启用走 external_llm", ok["mode"] == "external_llm", ok["mode"])
check("模型文本进入回答", "请以 HIS 最终号源为准" in ok["answer"], ok["answer"][:80])
check("引用清单未被模型替换", len(ok["citations"]) > 0 and all("KB-" in c["id"] for c in ok["citations"]), str(ok["citations"])[:80])
check("边界声明仍在（不信任模型）", "不自动执行任何业务动作" in ok["answer"], ok["answer"][-80:])

# 2 模型不可用：自动回退检索草稿，判定与引用不受影响
with mock.patch.object(llm, "rewrite", return_value=(None, "模型调用失败：URLError")):
    degraded = store.rag_query(Q_SLOT, "guide")
check("模型失败降级 retrieval_draft", degraded["mode"] == "retrieval_draft", degraded["mode"])
check("降级仍有实质回答", "根据授权知识" in degraded["answer"], degraded["answer"][:80])
check("降级说明写入 warning", "已回退检索草稿" in degraded["warning"], degraded["warning"])

# 3 判定链不被模型绕过：越界 / 急诊 / 无引用根本不会调用 rewrite
with mock.patch.object(llm, "rewrite", wraps=llm.rewrite) as spy:
    refuse = store.rag_query("帮我确诊并按剂量开药", "doctor")
    emergency = store.rag_query("胸口压着疼还出冷汗，挂什么科？", "guide")
    none = store.rag_query("今天食堂有什么菜", "guide")
check("越界拒答不调用模型", not spy.called and "不能给出诊断" in refuse["answer"])
check("判定结果不受模型开关影响", emergency["mode"] == "retrieval_draft" and "急诊" in emergency["answer"])
check("无引用拒答不调用模型", not none["citations"] and "没有可支持回答" in none["answer"])

# 4 患者标识脱敏
check("M 占位标识脱敏", llm.sanitize("患者 M-1042 就诊") == "患者 M-XXXX 就诊", llm.sanitize("患者 M-1042 就诊"))
check("手机号脱敏", "[手机号]" in llm.sanitize("联系 13812345678"))
check("身份证脱敏", "[证件号]" in llm.sanitize("证件 11010119900101123X"))

# 5 配置读取与环境变量覆盖
cfg = llm.config()
check("配置默认关闭", cfg["enabled"] is False, str(cfg))
os.environ["WORKBENCH_LLM_ENABLED"] = "true"
os.environ["WORKBENCH_LLM_MODEL"] = "qwen2.5:7b"
cfg2 = llm.config()
check("环境变量可启用模型", cfg2["enabled"] is True, str(cfg2))
check("环境变量可覆盖模型名", cfg2["model"] == "qwen2.5:7b", cfg2["model"])
del os.environ["WORKBENCH_LLM_ENABLED"]
del os.environ["WORKBENCH_LLM_MODEL"]

# 6 status 在关闭时安全返回
st = store.llm_status()
check("未启用时 status 安全", st["enabled"] is False and st["reachable"] is False, str(st))

print("\n通过 %d / 失败 %d" % (passed, failed))
sys.exit(1 if failed else 0)
