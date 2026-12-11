#!/usr/bin/env python3
"""
ComfyUI 批量参数实验工具
功能：参数网格 → 批量提交 → 分层存储 → 双模型评分
"""

import json
import os
import time
import uuid
import itertools
import requests
import websocket
from pathlib import Path
from PIL import Image
import torch
import numpy as np

# ============ 配置区 ============
COMFYUI_HOST = "127.0.0.1:8188"
OUTPUT_BASE = Path("./experiments")
WORKFLOW_PATH = "workflow_api.json"  # 你的 ComfyUI API 格式工作流

# 参数网格：每组的 key 是 ComfyUI 节点标题，value 是参数名到候选值的映射
PARAM_GRID = {
    "KSampler": {
        "cfg": [7, 9, 12],
        "sampler_name": ["euler", "dpmpp_2m"],
    },
    "CLIP Text Encode (Positive)": {
        "text": ["a cat sitting on a windowsill, soft light"],
    },
    # 如需批量测试提示词，在 text 的列表里加多个值
}

# 评分模型开关
ENABLE_CLIP_SCORE = True
ENABLE_AESTHETIC_SCORE = True


# ============ ComfyUI 交互层 ============
class ComfyUIClient:
    def __init__(self, host):
        self.base_url = f"http://{host}"
        self.ws_url = f"ws://{host}/ws"
        self.client_id = str(uuid.uuid4())

    def queue_prompt(self, workflow):
        """提交工作流，返回 prompt_id"""
        payload = {"prompt": workflow, "client_id": self.client_id}
        resp = requests.post(f"{self.base_url}/prompt", json=payload)
        resp.raise_for_status()
        return resp.json()["prompt_id"]

    def wait_for_result(self, prompt_id, timeout=300):
        """通过 WebSocket 等待执行完成，返回输出图片的字节数据列表"""
        ws = websocket.WebSocket()
        ws.connect(self.ws_url)
        start = time.time()
        try:
            while time.time() - start < timeout:
                out = ws.recv()
                if isinstance(out, str):
                    msg = json.loads(out)
                    if msg["type"] == "executing":
                        data = msg["data"]
                        if data["node"] is None and data["prompt_id"] == prompt_id:
                            break
                # 二进制数据是预览图，跳过
        finally:
            ws.close()

        # 从 history 获取输出图片
        history = requests.get(f"{self.base_url}/history/{prompt_id}").json()
        images = []
        for node_output in history[prompt_id]["outputs"].values():
            if "images" in node_output:
                for img_info in node_output["images"]:
                    img_data = requests.get(
                        f"{self.base_url}/view",
                        params={
                            "filename": img_info["filename"],
                            "subfolder": img_info.get("subfolder", ""),
                            "type": img_info["type"],
                        },
                    ).content
                    images.append(img_data)
        return images


# ============ 参数注入层 ============
def inject_params(workflow, param_overrides):
    """
    按节点标题定位节点，注入参数。
    param_overrides: {"Node Title": {"param_name": value}}
    """
    import copy
    wf = copy.deepcopy(workflow)
    for node_id, node_data in wf.items():
        if not isinstance(node_data, dict):
            continue
        title = node_data.get("_meta", {}).get("title", "")
        if title in param_overrides:
            for param, value in param_overrides[title].items():
                if param in node_data.get("inputs", {}):
                    node_data["inputs"][param] = value
    return wf


def generate_param_combinations(grid):
    """
    将参数网格展开为所有组合。
    返回列表，每项是 {"Node Title": {"param": value}} 格式。
    """
    # 收集所有可调参数的路径和候选值
    param_paths = []
    for node_title, params in grid.items():
        for param_name, values in params.items():
            param_paths.append((node_title, param_name, values))

    # 笛卡尔积
    all_combinations = []
    for combo in itertools.product(*[v for _, _, v in param_paths]):
        override = {}
        for (node_title, param_name, _), value in zip(param_paths, combo):
            override.setdefault(node_title, {})[param_name] = value
        all_combinations.append(override)

    return all_combinations


# ============ 评分层 ============
class CLIPScorer:
    """基于 CLIP 的图文对齐评分"""

    def __init__(self, device=None):
        from transformers import CLIPModel, CLIPProcessor
        self.device = device or ("cuda" if torch.cuda.is_available() else "cpu")
        self.model = CLIPModel.from_pretrained("openai/clip-vit-base-patch32").to(self.device)
        self.processor = CLIPProcessor.from_pretrained("openai/clip-vit-base-patch32")
        self.model.eval()

    @torch.no_grad()
    def score(self, image: Image.Image, text: str) -> float:
        inputs = self.processor(text=[text], images=image, return_tensors="pt", padding=True)
        inputs = {k: v.to(self.device) for k, v in inputs.items()}
        outputs = self.model(**inputs)
        return outputs.logits_per_image.squeeze().item()


class AestheticScorer:
    """基于 Aesthetic Predictor V2.5 的美学评分（1-10）"""

    def __init__(self, device=None):
        from aesthetic_predictor_v2_5 import convert_v2_5_from_siglip
        self.device = device or ("cuda" if torch.cuda.is_available() else "cpu")
        self.model, self.preprocessor = convert_v2_5_from_siglip(
            low_cpu_mem_usage=True, trust_remote_code=True
        )
        self.model = self.model.to(torch.bfloat16).to(self.device)
        self.model.eval()

    @torch.inference_mode()
    def score(self, image: Image.Image) -> float:
        pixel_values = self.preprocessor(images=image, return_tensors="pt").pixel_values
        pixel_values = pixel_values.to(torch.bfloat16).to(self.device)
        score = self.model(pixel_values).logits.squeeze().float().cpu().numpy()
        return float(score)


# ============ 主流程 ============
def run_experiment():
    # 加载工作流
    with open(WORKFLOW_PATH) as f:
        base_workflow = json.load(f)

    # 生成所有参数组合
    combinations = generate_param_combinations(PARAM_GRID)
    print(f"共 {len(combinations)} 组参数组合")

    # 初始化 ComfyUI 客户端
    client = ComfyUIClient(COMFYUI_HOST)

    # 初始化评分器（按需）
    clip_scorer = CLIPScorer() if ENABLE_CLIP_SCORE else None
    aes_scorer = AestheticScorer() if ENABLE_AESTHETIC_SCORE else None

    # 准备输出目录
    OUTPUT_BASE.mkdir(parents=True, exist_ok=True)
    results = []

    for idx, override in enumerate(combinations):
        # 构建参数路径（用于分层存储）
        path_parts = []
        for node_title, params in override.items():
            for param, value in params.items():
                # 简化 value 字符串，避免非法路径字符
                safe_value = str(value).replace("/", "_").replace(" ", "_")
                path_parts.append(f"{param}={safe_value}")
        param_dir = OUTPUT_BASE / "__".join(path_parts)
        param_dir.mkdir(parents=True, exist_ok=True)

        # 注入参数并提交
        workflow = inject_params(base_workflow, override)
        prompt_id = client.queue_prompt(workflow)
        print(f"[{idx+1}/{len(combinations)}] 提交 {prompt_id} → {param_dir.name}")

        # 等待并获取图片
        images = client.wait_for_result(prompt_id)

        # 提取正向提示词文本（用于 CLIP 评分）
        prompt_text = ""
        for node_data in workflow.values():
            if isinstance(node_data, dict):
                title = node_data.get("_meta", {}).get("title", "")
                if "Positive" in title or "正向" in title:
                    prompt_text = node_data.get("inputs", {}).get("text", "")
                    break

        # 保存图片 + 评分
        for i, img_data in enumerate(images):
            img_path = param_dir / f"image_{i}.png"
            img_path.write_bytes(img_data)

            # 转为 PIL 用于评分
            from io import BytesIO
            pil_img = Image.open(BytesIO(img_data)).convert("RGB")

            record = {
                "params": override,
                "image_path": str(img_path),
                "prompt": prompt_text,
            }

            if clip_scorer:
                record["clip_score"] = clip_scorer.score(pil_img, prompt_text)
            if aes_scorer:
                record["aesthetic_score"] = aes_scorer.score(pil_img)

            results.append(record)

    # 保存汇总 JSON
    summary_path = OUTPUT_BASE / "results.json"
    with open(summary_path, "w") as f:
        json.dump(results, f, indent=2, ensure_ascii=False)

    print(f"\n完成。共 {len(results)} 张图片，结果已保存至 {summary_path}")


if __name__ == "__main__":
    run_experiment()