#!/usr/bin/env python3
"""
ComfyUI 批量任务管理工具 —— 启动脚本
=========================================
基于 FastAPI 的 Web 界面，用于：
  1. 解析 API 格式的 ComfyUI 工作流（展示节点与连线关系）
  2. 展示每个节点的可编辑参数
  3. 批量执行任务（支持分组设置不同参数与保存目录）

使用方法：
  1. 确保 ComfyUI 已启动（端口 8188）
  2. 在 conda 中切换到 playground 环境：
       conda activate playground
  3. 运行本脚本：
       python run_batch_api.py [--host 127.0.0.1] [--port 8000]
  4. 浏览器访问 http://127.0.0.1:8000

注意：
  - 不修改 ComfyUI 本体代码
  - 依赖：fastapi, uvicorn（均在 playground 环境中）
"""

import argparse
import sys
from pathlib import Path

# 将脚本所在目录加入 sys.path，确保可以导入 wf_batch 包
BASE_DIR = Path(__file__).resolve().parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))


def main():
    parser = argparse.ArgumentParser(description="ComfyUI 批量任务管理 Web 服务器")
    parser.add_argument("--host", default="127.0.0.1", help="监听地址（默认 127.0.0.1）")
    parser.add_argument("--port", type=int, default=8000, help="监听端口（默认 8000）")
    parser.add_argument("--reload", action="store_true", help="开发模式自动重载")
    args = parser.parse_args()

    import uvicorn

    from wf_batch.api import create_app

    app = create_app()

    print("=" * 64)
    print("  ComfyUI 批量任务管理工具 (FastAPI)")
    print("=" * 64)
    print(f"  服务地址:  http://{args.host}:{args.port}/")
    print(f"  请确保 ComfyUI 已运行 (127.0.0.1:8188)")
    print(f"  按 Ctrl+C 停止服务")
    print("=" * 64)

    uvicorn.run(
        app,
        host=args.host,
        port=args.port,
        reload=args.reload,
    )


if __name__ == "__main__":
    main()
