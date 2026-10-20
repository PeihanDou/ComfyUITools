"""工作流解析器：读取 API 格式的 ComfyUI 工作流 JSON，
分析节点结构、连线关系、可编辑参数等信息。
"""

import json
import copy
from pathlib import Path
from typing import Any, Optional


class WorkflowAnalyzer:
    """解析 API 格式的 ComfyUI 工作流文件。"""

    @staticmethod
    def is_connection(value: Any) -> bool:
        """判断一个值是否为节点连线输入（形如 ['node_id', output_index]）。"""
        if isinstance(value, list) and len(value) == 2:
            if isinstance(value[0], str) and isinstance(value[1], int):
                return True
        return False

    @staticmethod
    def param_to_type(value: Any) -> str:
        """根据参数值判断其数据类型。"""
        if isinstance(value, bool):
            return "boolean"
        elif isinstance(value, int):
            return "int"
        elif isinstance(value, float):
            return "float"
        elif isinstance(value, str):
            return "string"
        elif value is None:
            return "null"
        return "unknown"


    def analyze(self, workflow: dict) -> dict:
        """分析工作流，返回完整结构信息。

        返回格式：
        {
            "ok": True,
            "node_count": N,
            "nodes": [
                {
                    "node_id": "12",
                    "class_type": "KSampler",
                    "title": "K采样器",
                    "inputs": [ ... 可编辑和连线参数 ... ],
                    "connections": {
                        "incoming": [
                            {"param": "model", "from_node": "15", "output_index": 0}
                        ],
                        "outgoing": []
                    }
                }
            ]
        }
        """
        nodes = []
        node_map = {}  # node_id -> node_info
        for node_id, node_data in workflow.items():
            if not isinstance(node_data, dict):
                continue
            class_type = node_data.get("class_type", "Unknown")
            title = node_data.get("_meta", {}).get("title", "") or class_type

            raw_inputs = node_data.get("inputs", {})
            input_list = []
            for param_name, param_value in raw_inputs.items():
                is_conn = self.is_connection(param_value)
                if is_conn:
                    input_list.append({
                        "name": param_name,
                        "type": "connection",
                        "value": param_value,
                        "editable": False,
                        "is_connection": True,
                        "from_node": param_value[0],
                        "output_index": param_value[1],
                    })
                else:
                    input_list.append({
                        "name": param_name,
                        "type": self.param_to_type(param_value),
                        "value": param_value,
                        "editable": True,
                        "is_connection": False,
                        "from_node": None,
                        "output_index": None,
                    })

            input_list.sort(key=lambda x: (not x["editable"], x["name"]))

            node_map[str(node_id)] = {
                "node_id": str(node_id),
                "class_type": class_type,
                "title": title,
                "inputs": input_list,
                "editable_count": sum(1 for x in input_list if x["editable"]),
                "is_save_node": class_type == "SaveImage",
                "connections": {"incoming": [], "outgoing": []},
            }
            nodes.append(node_map[str(node_id)])

        # 第二遍：填充 incoming 连接关系
        for node_id, node_data in workflow.items():
            if not isinstance(node_data, dict):
                continue
            key = str(node_id)
            if key not in node_map:
                continue
            for param_name, param_value in node_data.get("inputs", {}).items():
                if self.is_connection(param_value):
                    node_map[key]["connections"]["incoming"].append({
                        "param": param_name,
                        "from_node": str(param_value[0]),
                        "output_index": param_value[1],
                    })
        # 第三遍：填充 outgoing 连接关系
        for node_id, node_data in workflow.items():
            if not isinstance(node_data, dict):
                continue
            key = str(node_id)
            for param_name, param_value in node_data.get("inputs", {}).items():
                if self.is_connection(param_value):
                    from_node = str(param_value[0])
                    out_idx = param_value[1]
                    if from_node in node_map:
                        node_map[from_node]["connections"]["outgoing"].append({
                            "output_index": out_idx,
                            "to_node": key,
                            "to_param": param_name,
                        })

        return {
            "ok": True,
            "node_count": len(nodes),
            "nodes": nodes,
        }

    def load_file(self, path) -> dict:
        """从文件加载并分析工作流。"""
        p = Path(path)
        with open(p, "r", encoding="utf-8") as f:
            workflow = json.load(f)
        return self.analyze(workflow)

    def apply_overrides(self, workflow: dict, overrides: dict) -> dict:
        """深拷贝工作流并应用参数覆盖表。"""
        wf = copy.deepcopy(workflow)
        for node_id, params in overrides.items():
            if node_id not in wf:
                continue
            if not isinstance(params, dict):
                continue
            for param_name, param_value in params.items():
                if param_name in wf[node_id].get("inputs", {}):
                    wf[node_id]["inputs"][param_name] = param_value
        return wf


def find_save_node(workflow: dict) -> Optional[str]:
    """找到保存图像(SaveImage)节点ID。"""
    for node_id, node_data in workflow.items():
        if isinstance(node_data, dict):
            if node_data.get("class_type") == "SaveImage":
                return str(node_id)
    return None

    @staticmethod
    def param_to_type(value: Any) -> str:
        """根据参数值判断其数据类型。"""
        if isinstance(value, bool):
            return "boolean"
        elif isinstance(value, int):
            return "int"
        elif isinstance(value, float):
            return "float"
        elif isinstance(value, str):
            return "string"
        elif value is None:
            return "null"
        return "unknown"