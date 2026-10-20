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

    def download_images(self, record: dict, save_dir) -> list[str]:
        """从 history 记录中下载所有图片，保存到指定目录，返回已保存文件路径列表。"""
        save_dir = Path(save_dir)
        save_dir.mkdir(parents=True, exist_ok=True)
        saved = []
        outputs = record.get("outputs", {})
        for node_id, node_output in outputs.items():
            if "images" in node_output:
                for img_info in node_output["images"]:
                    filename = img_info.get("filename", "")
                    subfolder = img_info.get("subfolder", "")
                    img_type = img_info.get("type", "output")
                    try:
                        data = self.fetch_image_data(filename, subfolder, img_type)
                        target = save_dir / filename
                        if target.exists():
                            stem = target.stem
                            suffix = target.suffix
                            n = 2
                            while target.exists():
                                target = save_dir / f"{stem}_{n}{suffix}"
                                n += 1
                        target.write_bytes(data)
                        saved.append(str(target))
                    except Exception as e:
                        saved.append(f"下载失败: {filename}: {e}")
        return saved