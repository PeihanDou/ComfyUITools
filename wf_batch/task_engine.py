"""批量任务执行引擎。

支持将多次运行分组配置，每组可指定：
  - 执行范围[起始, 结束]（含端点，如 [1,10]）
  - 参数覆盖表 overrides: {node_id: {param: value}}
  - 保存文件夹 relative_folder

引擎会在后台线程中顺序执行每组任务，将图片下载到对应目录：
  - 文件名包含保存时间、任务名、分组/运行序号以及参数与参数值（见 naming.py）
  - 只保存正式输出，自动跳过 PreviewImage 产生的 temp 预览图
  - 实时记录完成数、已用时与预计剩余时间，供前端绘制进度条
"""

import json
import re
import threading
import time
import traceback
from pathlib import Path
from typing import Optional

from . import naming
from .analyzer import WorkflowAnalyzer
from .comfy_client import ComfyUIClient


class BatchGroup:
    """批量任务中的一个分组配置。"""

    def __init__(self, start: int, end: int, overrides: dict, folder: str = ""):
        self.start = int(start)
        self.end = int(end)
        self.overrides = overrides or {}
        self.folder = folder or f"group_{start}_{end}"

    def to_dict(self) -> dict:
        return {
            "start": self.start,
            "end": self.end,
            "overrides": self.overrides,
            "folder": self.folder,
            "count": self.end - self.start + 1,
        }
class BatchTask:
    """一个批量任务实例，包含多组配置。"""

    def __init__(
        self,
        batch_id: str,
        name: str,
        workflow: dict,
        workflow_path: str,
        group_configs: list,
        save_base: str = "./comfyui_batch_output",
        total_runs: Optional[int] = None,
    ):
        self.batch_id = batch_id
        self.name = name
        self.workflow = workflow
        self.workflow_path = workflow_path
        self.analyzer = WorkflowAnalyzer()

        # 解析分组配置
        self.groups = []
        for cfg in group_configs:
            self.groups.append(BatchGroup(
                start=cfg.get("start", cfg.get("range", [1, 1])[0]),
                end=cfg.get("end", cfg.get("range", [1, 1])[1]),
                overrides=cfg.get("overrides", {}),
                folder=cfg.get("folder", cfg.get("save_folder", "")),
            ))

        self.save_base = Path(save_base)
        if not self.save_base.is_absolute():
            self.save_base = Path.cwd() / self.save_base
        self.total_runs = total_runs or self._compute_total()
        self.status = "pending"  # pending / running / finished / error / cancelled
        self.current_index = 0
        self.current_group = -1
        self.results = []
        self.error_message = None

        # ---- 进度统计 ----
        self.completed_runs = 0
        self.failed_runs = 0
        self.current_run = 0
        self.started_at = None
        self.finished_at = None
        self.started_ts = None
        self.finished_ts = None
        self.current_run_started_ts = None

        self.created_at = time.strftime("%Y-%m-%d %H:%M:%S")

    def _compute_total(self) -> int:
        total = 0
        for g in self.groups:
            total += g.end - g.start + 1
        return total

    def progress_dict(self) -> dict:
        """返回前端进度条所需的统计数据。"""
        total = max(int(self.total_runs or 0), 0)
        completed = int(self.completed_runs or 0)
        if total:
            completed = min(completed, total)

        percent = round(completed / total * 100, 1) if total else 0.0
        if self.status == "finished":
            percent = 100.0

        elapsed = 0.0
        if self.started_ts:
            end = self.finished_ts or time.time()
            elapsed = max(end - self.started_ts, 0.0)

        eta = None
        if self.status == "running" and 0 < completed < total:
            eta = round(elapsed / completed * (total - completed), 1)

        current_run_elapsed = None
        if self.status == "running" and self.current_run_started_ts:
            current_run_elapsed = round(time.time() - self.current_run_started_ts, 1)

        return {
            "percent": percent,
            "completed": completed,
            "failed": int(self.failed_runs or 0),
            "total": total,
            "remaining": max(total - completed, 0),
            "elapsed_seconds": round(elapsed, 1),
            "eta_seconds": eta,
            "current_run": self.current_run,
            "current_run_elapsed": current_run_elapsed,
            "current_group": self.current_group,
        }

    def to_dict(self, include_workflow: bool = False) -> dict:
        d = {
            "batch_id": self.batch_id,
            "name": self.name,
            "workflow_path": self.workflow_path,
            "save_base": str(self.save_base),
            "total_runs": self.total_runs,
            "status": self.status,
            "current_index": self.current_index,
            "current_group": self.current_group,
            "current_run": self.current_run,
            "completed_runs": self.completed_runs,
            "failed_runs": self.failed_runs,
            "progress": self.progress_dict(),
            "error_message": self.error_message,
            "created_at": self.created_at,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "groups": [g.to_dict() for g in self.groups],
            "results": self.results,
        }
        if include_workflow:
            d["workflow"] = self.workflow
        return d


class BatchEngine:
    """批量任务执行器，在后台线程中顺序执行所有分组。"""

    def __init__(self, client: Optional[ComfyUIClient] = None):
        self.client = client or ComfyUIClient()
        self.tasks: dict[str, BatchTask] = {}
        self._lock = threading.Lock()
        self._threads: dict[str, threading.Thread] = {}

    # ---------- 任务管理 ----------

    def create_task(
        self,
        name: str,
        workflow: dict,
        workflow_path: str,
        group_configs: list,
        save_base: str,
    ) -> BatchTask:
        import uuid
        batch_id = uuid.uuid4().hex[:12]
        task = BatchTask(
            batch_id=batch_id,
            name=name,
            workflow=workflow,
            workflow_path=workflow_path,
            group_configs=group_configs,
            save_base=save_base,
        )
        with self._lock:
            self.tasks[batch_id] = task
        return task

    def get_task(self, task_id: str) -> Optional[BatchTask]:
        return self.tasks.get(task_id)

    def list_tasks(self) -> list[dict]:
        result = []
        for tid, t in self.tasks.items():
            result.append(t.to_dict())
        result.sort(key=lambda x: x["created_at"], reverse=True)
        return result

    def start(self, task_id: str) -> dict:
        """启动任务，在后台线程中执行。"""
        task = self.tasks.get(task_id)
        if not task:
            return {"error": f"任务不存在: {task_id}"}
        if task.status == "running":
            return {"error": "任务已在运行中"}

        thread = threading.Thread(
            target=self._run, args=(task_id,), daemon=True
        )
        self._threads[task_id] = thread
        thread.start()
        return {"batch_id": task_id, "status": "running"}

    def cancel(self, task_id: str) -> dict:
        """取消任务（在下次循环时终止）。"""
        task = self.tasks.get(task_id)
        if not task:
            return {"error": f"任务不存在: {task_id}"}
        if task.status == "running":
            task.status = "cancelled"
            try:
                self.client.interupt()
            except Exception:
                pass
        return {"ok": True, "status": task.status}

    # ---------- 执行核心 ----------

    def _run(self, task_id: str):
        """在后台线程中执行批量任务。"""
        task = self.tasks.get(task_id)
        if not task:
            return

        task.status = "running"
        task.error_message = None
        task.started_at = time.strftime("%Y-%m-%d %H:%M:%S")
        task.started_ts = time.time()
        task.completed_runs = 0
        task.failed_runs = 0

        for gi, group in enumerate(task.groups):
            if task.status == "cancelled":
                break
            task.current_group = gi

            save_dir = task.save_base / group.folder
            save_dir.mkdir(parents=True, exist_ok=True)

            for run_no in range(group.start, group.end + 1):
                if task.status == "cancelled":
                    break
                task.current_index = run_no
                task.current_run = run_no
                task.current_run_started_ts = time.time()
                run_started_ts = task.current_run_started_ts

                try:
                    # 应用参数覆盖，生成实际提交的工作流
                    wf = task.analyzer.apply_overrides(task.workflow, group.overrides)

                    # 生成清晰的文件名：时间 + 任务 + 分组/序号 + 参数与参数值
                    base_name = naming.build_run_name(
                        task_name=task.name,
                        group_no=gi + 1,
                        run_no=run_no,
                        workflow=wf,
                        overrides=group.overrides,
                    )

                    # 同步覆盖所有 SaveImage 节点的 filename_prefix，
                    # 使 ComfyUI 输出目录里的图片同样带有时间与参数信息
                    for _, nd in wf.items():
                        if isinstance(nd, dict) and nd.get("class_type") == "SaveImage":
                            inputs = nd.setdefault("inputs", {})
                            inputs["filename_prefix"] = base_name

                    # 提交到 ComfyUI
                    resp = self.client.queue_prompt(wf)
                    prompt_id = resp.get("prompt_id")
                    if not prompt_id:
                        raise RuntimeError("ComfyUI 未返回 prompt_id")

                    # 等待执行完成
                    record = self.client.wait_for_completion(prompt_id, timeout=600)

                    # 下载图片（只保存正式输出，自动跳过 temp 预览图）
                    saved_files = self.client.download_images(
                        record,
                        save_dir,
                        base_name=base_name,
                        workflow=wf,
                    )

                    task.results.append({
                        "index": run_no,
                        "group": gi,
                        "prompt_id": prompt_id,
                        "folder": str(save_dir),
                        "files": saved_files,
                        "name_base": base_name,
                        "params": naming.build_param_summary(wf, group.overrides),
                        "duration_seconds": round(time.time() - run_started_ts, 1),
                        "ok": True,
                    })
                except Exception:
                    task.failed_runs += 1
                    task.results.append({
                        "index": run_no,
                        "group": gi,
                        "prompt_id": None,
                        "folder": str(save_dir),
                        "files": [],
                        "duration_seconds": round(time.time() - run_started_ts, 1),
                        "ok": False,
                        "error": str(traceback.format_exc()),
                    })
                finally:
                    task.completed_runs += 1
                    task.current_run_started_ts = None

        task.finished_ts = time.time()
        task.current_run_started_ts = None
        if task.status == "cancelled":
            task.status = "cancelled"
        else:
            failed = [r for r in task.results if not r["ok"]]
            if failed:
                task.status = "error"
                task.error_message = f"有 {len(failed)} 次运行失败。首次错误: {failed[0].get('error', '未知')}"
            else:
                task.status = "finished"
        task.finished_at = time.strftime("%Y-%m-%d %H:%M:%S")
