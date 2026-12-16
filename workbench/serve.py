"""云端启动入口：自行读取 PORT 环境变量并启动 uvicorn。

不依赖 shell 展开 $PORT——部署沙箱直接 exec 启动命令时，
shell 语法不会展开，导致 uvicorn 收到空的 --port 参数而启动失败。

入参：无（从环境变量 PORT 读取端口，默认 3000）。
出参：无（本函数阻塞运行服务）。
失败行为：PORT 非整数时退回 3000；uvicorn 启动异常直接抛出。
"""

import os

import uvicorn


def main():
    """读取端口并启动服务。入参无；出参无；失败行为：非法 PORT 回退 3000。"""
    raw = os.environ.get("PORT", "3000")
    try:
        port = int(raw)
    except (TypeError, ValueError):
        port = 3000
    if port <= 0 or port > 65535:
        port = 3000
    uvicorn.run("app:app", host="0.0.0.0", port=port, log_level="info")


if __name__ == "__main__":
    main()
