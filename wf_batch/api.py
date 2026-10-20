"""FastAPI 后端路由：提供工作流解析、批量任务管理、前端静态服务。"""

import json
import re
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .analyzer import WorkflowAnalyzer
from .comfy_client import ComfyUIClient
from .task_engine import BatchEngine

# 默认配置
DEFAULT_WORKFLOW_DIR = Path("./ComfyUI/user/default/workflows")
DEFAULT_OUTPUT_BASE = Path("./batch_output")

# 全局单例
_analyzer = WorkflowAnalyzer()
_client = ComfyUIClient()
_engine = BatchEngine(client=_client)

def create_app() -> FastAPI:
    """构建并返回 FastAPI 应用实例。"""
    app = FastAPI(title="ComfyUI 批量任务管理", version="1.0.0")

    static_dir = Path(__file__).resolve().parent / "static"
    app.mount(
        "/static",
        StaticFiles(directory=str(static_dir)),
        name="static",
    )

    # ========== Pydantic 模型 ==========

    class GroupConfig(BaseModel):
        """一组批量运行配置。start/end 为含端点的范围。"""
        start: int
        end: int
        overrides: dict = Field(default_factory=dict)
        folder: str = ""

    class CreateBatchBody(BaseModel):
        name: str
        workflow_path: str = ""
        workflow_content: str = ""      # 二选一：工作流路径或直接 JSON 内容
        groups: list[GroupConfig]
        save_base: str = str(DEFAULT_OUTPUT_BASE)
        comfyui_host: str = "127.0.0.1:8188"

    # ========== 首页 ==========

    @app.get("/", response_class=HTMLResponse)
    async def index():
        return FileResponse(str(static_dir / "index.html"))

    # ========== 健康检查 ==========

    @app.get("/api/health")
    async def health():
        online = _client.is_online()
        return {
            "status": "ok",
            "comfyui": "online" if online else "offline",
            "api": "ok",
        }

    # ========== 工作流管理 ==========

    @app.get("/api/workflows")
    async def list_workflows():
        """列出可选工作流文件（位于 DEFAULT_WORKFLOW_DIR）。"""
        files = []
        if DEFAULT_WORKFLOW_DIR.exists():
            for p in sorted(DEFAULT_WORKFLOW_DIR.glob("*.json")):
                files.append({
                    "name": p.name,
                    "path": str(p),
                    "size": p.stat().st_size,
                    "modified": p.stat().st_mtime,
                })
        return {"workflows": files}

    @app.post("/api/workflow/load")
    async def load_workflow(body: dict):
        """根据路径加载并解析工作流。"""
        filepath = body.get("path", "")
        p = Path(filepath)
        if not p.exists():
            alt = DEFAULT_WORKFLOW_DIR / filepath
            if alt.exists():
                p = alt
            else:
                raise HTTPException(404, f"工作流文件不存在: {filepath}")
        try:
            result = _analyzer.load_file(p)
            result["ok"] = True
            result["filename"] = p.name
            result["path"] = str(p)
            with open(p, "r", encoding="utf-8") as f:
                result["workflow"] = json.load(f)
            return result
        except json.JSONDecodeError as e:
            raise HTTPException(400, f"JSON 解析失败: {e}")
        except Exception as e:
            raise HTTPException(400, f"加载失败: {e}")

    @app.post("/api/workflow/import")
    async def import_workflow(body: dict):
        """导入工作流 JSON 内容到工作流目录。"""
        content = body.get("content", "")
        filename = body.get("filename", "imported_workflow.json")
        try:
            wf = json.loads(content)
        except json.JSONDecodeError as e:
            raise HTTPException(400, f"JSON 解析失败: {e}")

        import re as _re
        safe_name = _re.sub(r'[<>:"/\\|?*]', "_", filename)
        target = DEFAULT_WORKFLOW_DIR / safe_name
        target.parent.mkdir(parents=True, exist_ok=True)
        with open(target, "w", encoding="utf-8") as f:
            json.dump(wf, f, ensure_ascii=False, indent=2)

        result = _analyzer.analyze(wf)
        result["ok"] = True
        result["filename"] = target.name
        result["path"] = str(target)
        result["workflow"] = wf
        return result

    # ========== 批量任务 ==========

    @app.post("/api/batch/create")
    async def batch_create(body: CreateBatchBody):
        """创建并启动一个批量任务。"""
        # 获取工作流
        if body.workflow_content:
            try:
                workflow = json.loads(body.workflow_content)
            except json.JSONDecodeError as e:
                raise HTTPException(400, f"工作流 JSON 解析失败: {e}")
            workflow_path = "(直接内容)"
        elif body.workflow_path:
            p = Path(body.workflow_path)
            if not p.exists():
                alt = DEFAULT_WORKFLOW_DIR / body.workflow_path
                if alt.exists():
                    p = alt
            if not p.exists():
                raise HTTPException(404, f"工作流文件不存在: {body.workflow_path}")
            with open(p, "r", encoding="utf-8") as f:
                workflow = json.load(f)
            workflow_path = str(p)
        else:
            raise HTTPException(400, "必须提供 workflow_path 或 workflow_content")

        if not body.groups:
            raise HTTPException(400, "至少需要一组运行配置")

        # 更新客户端 host（如与默认不同）
        if body.comfyui_host and body.comfyui_host != "127.0.0.1:8188":
            global _client, _engine
            _client = ComfyUIClient(body.comfyui_host)
            _engine = BatchEngine(client=_client)

        group_configs = [
            {
                "start": g.start,
                "end": g.end,
                "overrides": g.overrides,
                "folder": g.folder,
            }
            for g in body.groups
        ]

        task = _engine.create_task(
            name=body.name,
            workflow=workflow,
            workflow_path=workflow_path,
            group_configs=group_configs,
            save_base=body.save_base,
        )
        _engine.start(task.batch_id)
        return {
            "batch_id": task.batch_id,
            "status": task.status,
            "total_runs": task.total_runs,
        }

    @app.get("/api/batch/{batch_id}")
    async def batch_get(batch_id: str):
        """查询指定批量任务的状态和结果。"""
        task = _engine.get_task(batch_id)
        if not task:
            raise HTTPException(404, f"任务不存在: {batch_id}")
        return task.to_dict()

    @app.get("/api/batches")
    async def batch_list():
        """列出所有批量任务。"""
        return {"tasks": _engine.list_tasks()}

    @app.post("/api/batch/{batch_id}/cancel")
    async def batch_cancel(batch_id: str):
        """取消批量任务。"""
        result = _engine.cancel(batch_id)
        if "error" in result:
            raise HTTPException(404, result["error"])
        return result

    # ========== ComfyUI 系统状态 ==========

    @app.get("/api/system_stats")
    async def system_stats():
        """查询 ComfyUI 系统状态。"""
        try:
            return _client.get_system_stats()
        except Exception as e:
            raise HTTPException(502, f"ComfyUI 不可达: {e}")

    @app.get("/api/queue")
    async def queue_status():
        """查询 ComfyUI 当前队列状态。"""
        try:
            return _client.get_queue()
        except Exception as e:
            raise HTTPException(502, f"ComfyUI 不可达: {e}")

    return app

# ========== 独立运行入口 ==========
if __name__ == "__main__":
    import uvicorn
    uvicorn.run(create_app(), host="127.0.0.1", port=8000)
