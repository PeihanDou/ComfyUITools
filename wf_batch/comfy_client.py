"""ComfyUI API 客户端，基于 Python 标准库 urllib 实现，无第三方依赖。"""

import json
import time
import uuid
from urllib import request as urllib_request
from urllib.parse import urlencode
from urllib.error import HTTPError, URLError
from pathlib import Path
from typing import Optional


class ComfyUIClient:
    """与运行中的 ComfyUI 服务交互的客户端。"""

    def __init__(self, host: str = "127.0.0.1:8188", timeout: int = 30):
        self.host = host
        self.base_url = f"http://{host}"
        self.timeout = timeout
        self.client_id = str(uuid.uuid4())

    # ---------- 基础 HTTP 方法 ----------

    def _post_json(self, url: str, payload: dict) -> dict:
        data = json.dumps(payload).encode("utf-8")
        req = urllib_request.Request(
            url, data=data,
            headers={"Content-Type": "application/json"},
        )
        with urllib_request.urlopen(req, timeout=self.timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def _get_json(self, url: str) -> dict:
        with urllib_request.urlopen(url, timeout=self.timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))

    # ---------- ComfyUI API 接口 ----------

    def queue_prompt(self, workflow: dict) -> dict:
        """提交工作流，返回 {prompt_id, number}。"""
        payload = {"prompt": workflow, "client_id": self.client_id}
        return self._post_json(f"{self.base_url}/prompt", payload)

    def get_history(self, prompt_id: str) -> dict:
        """根据 prompt_id 查询历史执行结果。"""
        return self._get_json(f"{self.base_url}/history/{prompt_id}")

    def get_queue(self) -> dict:
        """查询当前队列状态。"""
        return self._get_json(f"{self.base_url}/queue")

    def get_system_stats(self) -> dict:
        """查询系统状态。"""
        return self._get_json(f"{self.base_url}/system_stats")

    def fetch_image_data(
        self, filename: str, subfolder: str = "", img_type: str = "output"
    ) -> bytes:
        """下载图片二进制数据。"""
        query = urlencode(
            {"filename": filename, "subfolder": subfolder, "type": img_type}
        )
        url = f"{self.base_url}/view?{query}"
        with urllib_request.urlopen(url, timeout=60) as resp:
            return resp.read()

    def interupt(self):
        """中断当前正在执行的任务。"""
        return self._post_json(f"{self.base_url}/interrupt", {})

    # ---------- 辅助方法 ----------

    def is_online(self) -> bool:
        """检测 ComfyUI 服务是否在线。"""
        try:
            self.get_queue()
            return True
        except Exception:
            return False

    def wait_for_completion(self, prompt_id: str, timeout: int = 600) -> Optional[dict]:
        """轮询等待指定 prompt 执行完成，返回 history 记录；超时抛出异常。"""
        start = time.time()
        while time.time() - start < timeout:
            try:
                history = self.get_history(prompt_id)
                if prompt_id in history:
                    record = history[prompt_id]
                    status = record.get("status", {})
                    if status.get("completed", False) or record.get("outputs"):
                        return record
                    if status.get("status_str") == "error":
                        raise RuntimeError(
                            f"任务执行出错: {status.get('messages', [])}"
                        )
            except HTTPError as e:
                if e.code == 400:
                    # 400 表示未在 history 中，检查队列
                    queue = self.get_queue()
                    running = [item[1] for item in queue.get("queue_running", [])]
                    pending = [item[1] for item in queue.get("queue_pending", [])]
                    if prompt_id not in running and prompt_id not in pending:
                        raise RuntimeError("任务未找到或已从 history 消失")
                elif e.code != 400:
                    raise
            except URLError:
                pass  # 服务暂时不可达，继续等待
            time.sleep(2)
        raise RuntimeError(f"等待任务 {prompt_id} 超时（>{timeout}s）")

    def _collect_output_images(
        self,
        record: dict,
        workflow: Optional[dict] = None,
        only_final: bool = True,
    ) -> list[tuple[str, dict]]:
        """从 history 记录中挑出需要保存的图片。

        返回 ``[(node_id, img_info), ...]``。

        - 只保留 ``type == "output"`` 的正式输出（SaveImage 节点），
          自动过滤掉 PreviewImage 等预览节点产生的 ``type == "temp"`` 图片；
        - 如果工作流里存在 SaveImage 节点，则进一步只取这些节点的输出；
        - 若整个记录里没有任何正式输出（例如工作流只用了预览节点），
          再回退为全部图片，避免一张都存不下来。
        """
        outputs = record.get("outputs", {}) or {}
        items: list[tuple[str, dict]] = []
        for node_id, node_output in outputs.items():
            if not isinstance(node_output, dict):
                continue
            for img_info in node_output.get("images") or []:
                if isinstance(img_info, dict):
                    items.append((str(node_id), img_info))

        if not items or not only_final:
            return items

        final = [it for it in items if it[1].get("type", "output") == "output"]
        if workflow:
            save_nodes = {
                str(nid) for nid, nd in workflow.items()
                if isinstance(nd, dict) and nd.get("class_type") == "SaveImage"
            }
            if save_nodes:
                preferred = [it for it in final if it[0] in save_nodes]
                if preferred:
                    return preferred
        if final:
            return final
        return items

    @staticmethod
    def _unique_target(target: Path) -> Path:
        """若目标文件已存在，追加 _2 / _3 ... 避免覆盖。"""
        if not target.exists():
            return target
        stem, suffix = target.stem, target.suffix
        n = 2
        while target.exists():
            target = target.parent / f"{stem}_{n}{suffix}"
            n += 1
        return target

    def download_images(
        self,
        record: dict,
        save_dir,
        base_name: Optional[str] = None,
        workflow: Optional[dict] = None,
        only_final: bool = True,
    ) -> list[str]:
        """从 history 记录中下载图片，保存到指定目录，返回已保存文件路径列表。

        Args:
            record: ``/history/{prompt_id}`` 返回的单个记录。
            save_dir: 保存目录。
            base_name: 自定义文件名（不含扩展名，通常包含时间与参数）。
                传入时按该名字保存；一次运行有多张图时自动加 ``_2``、``_3``。
            workflow: 提交的工作流，用于识别 SaveImage 节点、过滤预览图。
            only_final: 为 True 时只保存正式输出，跳过 temp 预览图。
        """
        save_dir = Path(save_dir)
        save_dir.mkdir(parents=True, exist_ok=True)
        saved = []
        images = self._collect_output_images(record, workflow=workflow, only_final=only_final)
        total = len(images)
        for idx, (node_id, img_info) in enumerate(images, start=1):
            filename = img_info.get("filename", "")
            subfolder = img_info.get("subfolder", "")
            img_type = img_info.get("type", "output")
            try:
                data = self.fetch_image_data(filename, subfolder, img_type)
                if base_name:
                    suffix = Path(filename).suffix or ".png"
                    stem = base_name if total == 1 else f"{base_name}_{idx}"
                    target = save_dir / f"{stem}{suffix}"
                else:
                    target = save_dir / filename
                target = self._unique_target(target)
                target.write_bytes(data)
                saved.append(str(target))
            except Exception as e:
                saved.append(f"下载失败: {filename}: {e}")
        return saved