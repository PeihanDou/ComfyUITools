"""ComfyUI 批量任务驱动模块。

提供工作流解析、节点连线分析、可编辑参数展示、
以及基于分组配置的批量任务执行功能：

  - analyzer.py     工作流解析与参数覆盖
  - comfy_client.py ComfyUI API 客户端（提交/等待/下载，只下载正式输出）
  - naming.py       生成含时间与参数的文件名
  - task_engine.py  后台批量执行与进度统计
  - api.py          FastAPI 路由
"""
