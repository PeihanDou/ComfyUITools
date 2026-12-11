"""图片文件命名工具。

为批量任务生成清晰、可排序、跨平台安全的图片文件名，包含：

  - 保存时间      ``YYYYMMDD-HHMMSS``
  - 任务名与序号  ``任务名_g1_r3``
  - 参数与参数值  ``seed=123_steps=30_cfg=7.5_sampler=euler``

示例::

    20261030-152001_探索画风_g1_r3_seed=123_steps=30_cfg=7.5.png
"""

import re
import time
from typing import Any, Optional

# 时间戳格式（可排序、无非法字符）
TIME_FORMAT = "%Y%m%d-%H%M%S"

# Windows / POSIX 文件名非法字符；% 会被 ComfyUI 当作变量占位符，一并替换
_ILLEGAL_CHARS = re.compile(r'[<>:"/\\|?*%\x00-\x1f]')
_WHITESPACE = re.compile(r"\s+")
_MULTI_UNDERSCORE = re.compile(r"_{2,}")

# 这些参数内容过长或与图片本身无关，不写入文件名
_SKIP_PARAMS = {
    "text", "prompt", "positive", "negative", "filename_prefix",
    "unique_id", "control_after_generate", "api_key", "token",
}

# 常用生成参数，按此顺序优先写入文件名
_KEY_PARAMS = [
    "seed", "noise_seed", "steps", "cfg", "sampler_name", "scheduler",
    "denoise", "guidance", "width", "height", "batch_size",
    "ckpt_name", "model_name", "vae_name", "lora_name",
    "strength_model", "strength_clip", "control_net_name",
]

# 简短易懂的参数别名
_LABEL_ALIASES = {
    "ckpt_name": "ckpt",
    "model_name": "model",
    "vae_name": "vae",
    "lora_name": "lora",
    "sampler_name": "sampler",
    "scheduler": "sched",
    "batch_size": "batch",
    "strength_model": "lora_w",
    "strength_clip": "lora_c",
    "control_net_name": "cn",
    "noise_seed": "seed",
}

_WINDOWS_RESERVED = {
    "con", "prn", "aux", "nul",
    *(f"com{i}" for i in range(1, 10)),
    *(f"lpt{i}" for i in range(1, 10)),
}

_MODEL_EXTENSIONS = (".safetensors", ".ckpt", ".pt", ".pth", ".bin", ".gguf", ".onnx")


def sanitize(text: Any, max_len: Optional[int] = None) -> str:
    """把任意文本转成安全的文件名片段（保留中文）。"""
    s = "" if text is None else str(text)
    s = _ILLEGAL_CHARS.sub("-", s)
    s = _WHITESPACE.sub("_", s).strip(" ._-")
    s = _MULTI_UNDERSCORE.sub("_", s)
    if max_len and len(s) > max_len:
        s = s[:max_len].rstrip(" ._-")
    if not s:
        return "unnamed"
    if s.lower() in _WINDOWS_RESERVED:
        s = f"_{s}"
    return s


def format_value(value: Any, max_len: int = 28) -> str:
    """把参数值格式化成适合放进文件名的短文本；无法表示时返回空串。"""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        text = f"{value:.4f}".rstrip("0").rstrip(".")
        return text or "0"
    if value is None:
        return "none"
    if isinstance(value, (list, tuple, dict)):
        return ""
    text = sanitize(value, max_len)
    lowered = text.lower()
    for ext in _MODEL_EXTENSIONS:
        if lowered.endswith(ext):
            text = text[: -len(ext)]
            break
    return text


def _is_connection(value: Any) -> bool:
    """判断是否为 ComfyUI 的节点连线（形如 ["12", 0]）。"""
    return (
        isinstance(value, (list, tuple))
        and len(value) == 2
        and isinstance(value[0], str)
        and isinstance(value[1], int)
        and not isinstance(value[1], bool)
    )


def _iter_workflow_params(workflow: dict):
    """遍历工作流里所有可记录的标量参数，产出 (node_id, name, value)。"""
    for node_id, node in (workflow or {}).items():
        if not isinstance(node, dict):
            continue
        inputs = node.get("inputs")
        if not isinstance(inputs, dict):
            continue
        for name, value in inputs.items():
            if name in _SKIP_PARAMS:
                continue
            if _is_connection(value) or isinstance(value, (list, dict)):
                continue
            yield str(node_id), name, value


def collect_param_items(
    workflow: dict,
    overrides: Optional[dict] = None,
    max_items: int = 8,
) -> list:
    """收集要写入文件名的参数。

    顺序：本次运行覆盖的参数（实验变量）优先，其次按常用生成参数顺序补充。
    同名参数取值不同时追加节点号区分，例如 ``seed@12=1``。

    返回 ``[{"label": "seed", "value_text": "123"}, ...]``。
    """
    items = []          # [{"name","value_text","node_id"}]
    seen_pairs = set()

    def add(name: str, value: Any, node_id: str = "") -> None:
        if name in _SKIP_PARAMS or _is_connection(value):
            return
        if isinstance(value, (list, dict)):
            return
        value_text = format_value(value)
        if not value_text:
            return
        key = (name, value_text)
        if key in seen_pairs:
            return
        seen_pairs.add(key)
        items.append({"name": name, "value_text": value_text, "node_id": str(node_id)})

    # 1) 分组覆盖参数：最能体现本次运行的差异
    overridden = set()   # 已被覆盖的 (node_id, param)，避免与工作流原值重复
    if isinstance(overrides, dict):
        for node_id in sorted(overrides, key=lambda k: str(k)):
            params = overrides.get(node_id)
            if not isinstance(params, dict):
                continue
            for name, value in params.items():
                add(name, value, str(node_id))
                overridden.add((str(node_id), name))

    # 2) 工作流中的常用生成参数
    order = {name: idx for idx, name in enumerate(_KEY_PARAMS)}
    wf_items = []
    for node_id, name, value in _iter_workflow_params(workflow):
        if name not in order:
            continue
        if (str(node_id), name) in overridden:
            continue
        wf_items.append((order[name], node_id, name, value))
    wf_items.sort(key=lambda item: (item[0], item[1]))
    for _, node_id, name, value in wf_items:
        add(name, value, node_id)

    if not items:
        return []

    name_counts = {}
    for item in items:
        name_counts[item["name"]] = name_counts.get(item["name"], 0) + 1

    result = []
    for item in items[:max_items]:
        label = _LABEL_ALIASES.get(item["name"], item["name"])
        if name_counts.get(item["name"], 0) > 1 and item["node_id"]:
            label = f"{label}@{item['node_id']}"
        result.append({
            "label": label,
            "name": item["name"],
            "value_text": item["value_text"],
            "node_id": item["node_id"],
        })
    return result


def build_param_summary(
    workflow: dict,
    overrides: Optional[dict] = None,
    max_items: int = 8,
    max_chars: int = 120,
) -> str:
    """生成 ``key=value_key=value`` 形式的参数摘要（长度受控）。"""
    parts = []
    total = 0
    for item in collect_param_items(workflow, overrides, max_items=max_items):
        part = f"{item['label']}={item['value_text']}"
        extra = len(part) + (1 if parts else 0)
        if parts and total + extra > max_chars:
            break
        parts.append(part)
        total += extra
    return "_".join(parts)


def build_run_name(
    task_name: str,
    group_no: int,
    run_no: int,
    workflow: dict,
    overrides: Optional[dict] = None,
    timestamp: Optional[str] = None,
    max_len: int = 170,
) -> str:
    """构建单次运行的图片基础名（不含扩展名）。

    形如 ``20261030-152001_探索画风_g1_r3_seed=123_steps=30_cfg=7.5``。
    """
    ts = timestamp or time.strftime(TIME_FORMAT)
    parts = [
        sanitize(ts, 24),
        sanitize(task_name or "batch", 24),
        f"g{int(group_no)}_r{int(run_no)}",
    ]
    summary = build_param_summary(workflow, overrides)
    if summary:
        parts.append(summary)
    name = "_".join(part for part in parts if part)
    if len(name) > max_len:
        name = name[:max_len].rstrip(" ._-")
    return name or "image"
