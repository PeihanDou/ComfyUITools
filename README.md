# ComfyUITools

**给 ComfyUI 加一层「批量跑图」的外壳**：读入 API 格式的工作流，按分组批量改参数、自动排队执行、按目录归档，并把时间/参数写进文件名和进度条里，全程在浏览器里点。

[![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)](#环境要求)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.111%2B-009688?logo=fastapi&logoColor=white)](#环境要求)
[![ComfyUI](https://img.shields.io/badge/ComfyUI-API%20Format-5C5C5C)](#第-0-步把工作流导出成-api-格式最容易踩的坑)
[![UI](https://img.shields.io/badge/UI-原生%20HTML%2FJS-FFB300)](#界面四个标签页)

---

## 它解决什么问题

ComfyUI 自带队列只能「一个工作流排队 N 次」，而真实做实验时你需要的是：

- 同一个工作流，**第 1–10 张用 seed 1–10，第 11–20 张换成另一组 CFG**
- 两批结果**自动分到不同文件夹**，文件名里带着当时的参数，事后能对得上
- 跑完不用去 `output/` 里翻，**直接落到指定目录**
- 中途看得到进度条和预估剩余时间，不想跑了能**一键取消**
- 刷新页面/切走再回来，还能**接回正在跑的任务**

ComfyUITools 把这些做成一个本地 Web 工具：**解析工作流 → 列出可编辑参数 → 分组配参数 → 后台顺序执行 → 按规则重命名并归档**。它不改 ComfyUI 本体，只通过 HTTP API 与 `127.0.0.1:8188` 通信。

```text
                    ┌──────────────────────────────────────────────┐
  浏览器 :8000 ───▶ │  FastAPI (wf_batch/)                         │
                    │   ├─ analyzer      解析工作流 / 应用参数覆盖   │
                    │   ├─ task_engine   分组顺序执行 + 进度统计     │
                    │   ├─ naming        生成含时间与参数的文件名    │
                    │   └─ comfy_client  HTTP 客户端（纯标准库）     │
                    └───────────────┬──────────────────────────────┘
                                    │ /prompt /history /view /queue /interrupt
                                    ▼
                          ComfyUI  http://127.0.0.1:8188
```

---

## 功能特性

| 能力 | 说明 |
|---|---|
| **工作流解析** | 读 API 格式 JSON，输出节点清单、每个节点的可编辑参数、完整出入连线（谁喂给谁） |
| **参数覆盖** | 每个分组独立设置 `{节点ID: {参数名: 值}}`，组间互不干扰 |
| **分组批量** | 一个任务可拆多组，每组独立「运行范围 `[start, end]` + 参数覆盖 + 保存文件夹」，支持**整套复制分组**再微调 |
| **参数→分组** | ② 页调完参数点一下，只把**与当前值不同**的项复制成一个新分组，不用重复填 |
| **智能命名** | 文件名自动带 `保存时间 + 任务名 + 组/序号 + 关键参数`，见[输出与文件命名](#输出与文件命名) |
| **只存正式输出** | 自动过滤 `PreviewImage` 之类产生的 temp 预览图，只保存 `SaveImage` 的正式结果 |
| **实时进度** | 百分比、已完成/总数、失败数、已用时、**预估剩余时间**、当前这次已跑多久；运行中 1s 轮询 |
| **可取消 / 可接回** | 进度面板与历史列表都能取消（同时向 ComfyUI 发 `/interrupt`）；刷新页面自动接回运行中的任务 |
| **零侵入** | 不改 ComfyUI 源码；HTTP 客户端用 `urllib` 手写，服务端只多依赖 fastapi/uvicorn/pydantic |
| **远程 ComfyUI** | 批量任务页可填 `host:port`，不限于本机 8188 |

---

## 界面（四个标签页）

1. **① 工作流** — 下拉选 `workflows/` 里的 JSON，或点「导入 JSON」上传本地文件（存进工作流目录并立即解析）；加载后看到节点结构、参数表、连线关系
2. **② 参数设置** — 按节点列出所有可编辑参数，改「新值」后点 **「⧉ 用当前修改的参数新建分组」**，直接把这批改动变成一个批量分组（只带改过的参数）
3. **③ 批量任务** — 填任务名、保存根目录、ComfyUI 地址；「＋添加分组」逐组配置；分组右上角「⧉ 复制分组」整套复制；点「🚀启动批量任务」后出现**运行进度面板**
4. **④ 历史记录** — 所有任务的状态、进度、总数、保存路径、每次运行的落盘文件与耗时

> 界面预览图可放在 `docs/screenshot.png`，在上一行后加 `![界面](docs/screenshot.png)` 即可展示。

---

## 环境要求

| 项 | 要求 |
|---|---|
| Python | 3.10+（用到 `list[...]` / `dict[...]` 内置泛型与 Pydantic v2） |
| ComfyUI | 已在运行，默认 `http://127.0.0.1:8188` |
| 依赖 | `fastapi`、`uvicorn`、`pydantic`（见 `requirements.txt`） |
| 显卡 | 无特殊要求，跟着 ComfyUI 走 |

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate    Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt
```

> `requirements.txt` 里的 `transformers` / `aesthetic-predictor-v2-5` 属于可选的图像评分依赖（供 `theta_tuning.py` 用），只跑批量出图可以不装。`torch` 请按你的 CUDA 版本单独安装，本工具本身不 import torch。

---

## 快速开始

### 第 0 步：把工作流导出成 API 格式（最容易踩的坑）

1. ComfyUI → 设置（齿轮）→ 勾选 **Enable Dev mode Options**
2. 画布顶部出现 **Save (API Format)** 按钮
3. 点它，得到 `xxx_api.json`，内容是 `{"3": {"class_type": ..., "inputs": {...}}, ...}`

> ⚠️ 普通的「Save / 导出」得到的是 UI 格式 `{"nodes": [...], "links": [...]}`，本工具**不认**，加载后节点数为 0。

把 JSON 放进：

```text
<脚本所在目录>/ComfyUI/user/default/workflows/
```

（即 `api.py` 里的 `DEFAULT_WORKFLOW_DIR`。ComfyUI 装在别处时，最省事是建个软链接，或改这个常量。）

### 第 1 步：启动

```bash
# 先确保 ComfyUI 已经在 8188 跑着
python run_batch_api.py                    # http://127.0.0.1:8000
python run_batch_api.py --port 8080        # 换端口
python run_batch_api.py --host 0.0.0.0     # 局域网可访问（无鉴权，慎用）
python run_batch_api.py --reload           # 开发模式热重载
```

浏览器打开 <http://127.0.0.1:8000>，右上角显示 `ComfyUI 在线` 即链路通。

### 第 2 步：跑一个批次

1. ① 页选工作流 →「加载解析」，确认节点数与参数
2. ③ 页：任务名 `sdxl_seed_scan`、保存根目录 `./batch_output`
3. 「＋添加分组」两次：
   - 分组1：范围 `1`–`10`，文件夹 `group_low_cfg`，覆盖 `#3 KSampler.cfg = 4`
   - 分组2：范围 `1`–`10`，文件夹 `group_high_cfg`，覆盖 `#3 KSampler.cfg = 8`
4. 启动 → 进度面板实时刷新 → 结果在 `./batch_output/group_low_cfg/`、`./batch_output/group_high_cfg/`

### 参数覆盖的数据结构

UI 提交的就是这份 JSON，也可以直接调 API：

```json
{
  "name": "sdxl_seed_scan",
  "workflow_path": "sdxl_work_api.json",
  "save_base": "./batch_output",
  "comfyui_host": "127.0.0.1:8188",
  "groups": [
    {
      "start": 1,
      "end": 10,
      "folder": "group_low_cfg",
      "overrides": { "3": { "cfg": 4, "steps": 20 } }
    }
  ]
}
```

- `overrides` 的键是**节点 ID 字符串**（JSON 里那串 `"3"`），值是 `{参数名: 新值}`
- 只覆盖该节点**原本就存在**的 input；写错参数名会被静默跳过（见 FAQ）

---

## 输出与文件命名

每次运行都由 `wf_batch/naming.py` 生成一个基础名，同时写进两处：

- **本地保存**的文件名
- 工作流里**所有 `SaveImage` 节点的 `filename_prefix`**（所以 ComfyUI 自己的 `output/` 里也是同样的名字）

```text
{YYYYMMDD-HHMMSS}_{任务名}_g{组号}_r{序号}_{参数摘要}.png
20261124-152001_探索画风_g1_r3_seed=123_steps=30_cfg=7.5_sampler=euler.png
```

如果这一次覆盖了 `cfg`，覆盖项会被提到最前面（实测输出）：

```text
20261124-152001_探索画风_g1_r3_cfg=7.5_seed=123_steps=30_sampler=euler_sched=normal_denoise=1_ckpt=sdxl_base_1.0.png
```

参数摘要的规则（`collect_param_items`）：

| 规则 | 说明 |
|---|---|
| 优先 | 本次分组**覆盖过的参数**排在前面，最能体现这次跑的差异 |
| 补充 | 再按常用顺序补：`seed / noise_seed / steps / cfg / sampler_name / scheduler / denoise / guidance / width / height / batch_size / 模型名 / lora 权重` |
| 跳过 | `text / prompt / positive / negative / filename_prefix / api_key / token` 等过长或与图无关的参数 |
| 去重 | 同名同值只写一次；同名不同值追加节点号，如 `seed@12=1` |
| 别名 | `ckpt_name→ckpt`、`sampler_name→sampler`、`batch_size→batch`、`strength_model→lora_w` |
| 上限 | 最多 8 项 / 120 字符，总文件名 ≤ 170 字符 |
| 安全 | 去掉 Windows/POSIX 非法字符与 `%`（ComfyUI 的占位符），规避 `CON/PRN/AUX/NUL/COM1..` 等保留名，**保留中文** |

其它落盘细节：

- 一次运行产出多张图 → 追加 `_1`、`_2`
- 目标文件已存在 → 追加 `_2`、`_3`，**绝不覆盖**旧图
- 只保存 `type == "output"` 的正式输出，`PreviewImage` 的 temp 预览图被过滤；若整个工作流没有任何正式输出，则回退为保存全部

---

## 进度与取消

`GET /api/batch/{id}` 返回里带 `progress` 字段，前端据此画进度条（运行中 1s 轮询一次）：

| 字段 | 含义 |
|---|---|
| `percent` | 完成百分比（`finished` 时强制 100） |
| `completed` / `failed` / `total` / `remaining` | 已完成 / 失败 / 总数 / 剩余 |
| `elapsed_seconds` | 从任务启动到现在的秒数 |
| `eta_seconds` | 预估剩余秒数（`elapsed / completed × remaining`，刚开始或已跑完时为 `null`） |
| `current_run` / `current_run_elapsed` | 当前第几次运行 / 这一次已跑多久 |
| `current_group` | 当前分组下标（0 起） |

取消：前端按钮 → `POST /api/batch/{id}/cancel` → 任务标记 `cancelled`，并向 ComfyUI 发 `/interrupt` 掐掉当前这一次。**页面刷新后**前端会调 `attachRunningBatch()` 自动接回正在跑的任务，进度条继续走。

---

## 目录结构

```text
ComfyUITools/
├── run_batch_api.py          # 入口：解析参数、起 uvicorn
├── requirements.txt
├── script.py                 # 最小示例：读工作流 → 改参数 → 提交（节点 ID 需按自己的改）
├── t.py                      # 最小示例：requests 版的一行提交
├── theta_tuning.py           # 参数扫描 + CLIP/美学评分（可选依赖，见 requirements 末尾）
├── webui.py                  # 早期的命令行/脚本式入口
├── wf_batch/                 # ★ 后端主包
│   ├── api.py                #   FastAPI 路由：工作流 / 批量任务 / 系统状态
│   ├── analyzer.py           #   工作流解析：节点、参数、连线、apply_overrides
│   ├── task_engine.py        #   批量引擎：分组、后台线程、顺序执行、进度统计、归档
│   ├── comfy_client.py       #   ComfyUI HTTP 客户端（urllib）+ 输出筛选与重命名下载
│   ├── naming.py             #   文件名/参数摘要生成（时间、任务、序号、参数）
│   └── static/               #   前端（index.html / app.js / style.css）
├── webui_frontend/           # 早期静态原型，只有 HTML+CSS，未接后端（留作参考）
└── ComfyUI/user/default/workflows/   # 示例 API 格式工作流
```

---

## HTTP 接口

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/health` | 自身状态 + ComfyUI 是否在线 |
| GET | `/api/workflows` | 列出工作流目录下的 `*.json` |
| POST | `/api/workflow/load` | 按路径加载并解析（`{"path": "xxx_api.json"}`） |
| POST | `/api/workflow/import` | 提交 JSON 内容，落盘到工作流目录并解析 |
| POST | `/api/batch/create` | 创建并**立即启动**批量任务 |
| GET | `/api/batches` | 所有任务摘要（按创建时间倒序） |
| GET | `/api/batch/{id}` | 单任务详情：状态、`progress`、各组配置、每次运行结果 |
| POST | `/api/batch/{id}/cancel` | 取消任务（同时向 ComfyUI 发 `/interrupt`） |
| GET | `/api/system_stats` | 透传 ComfyUI `/system_stats`（显存等） |
| GET | `/api/queue` | 透传 ComfyUI `/queue` |

任务状态机：`pending → running → finished / error / cancelled`

单次运行结果里除 `index / group / prompt_id / folder / files / ok` 外，还有 `name_base`（命名基础名）、`params`（参数摘要）、`duration_seconds`（这一次耗时）。

---

## 常见问题

**Q：加载后节点数是 0 / 报 JSON 解析失败？**
你给的是 UI 格式（`nodes`/`links` 数组），必须用 **Save (API Format)** 导出的那份。

**Q：② 页改了参数，任务里却没变？**
② 页是「参数工作台」，不会自动并入任务。两种正确用法：点 **「⧉ 用当前修改的参数新建分组」**，或直接在 ③ 页分组的「节点参数覆盖」里逐项填。

**Q：改了参数但出图没变化？**
① `overrides` 里的节点 ID 或参数名写错——代码只覆盖**已存在**的 input，写错会被静默跳过；② 工作流里有多个 `CLIPTextEncode`，命中了非预期那个。建议先看 ② 页参数表核对 ID 与参数名。

**Q：文件名太长 / 中文乱码？**
文件名上限 170 字符，参数摘要最多 8 项 120 字符，超了自动截断；中文会被保留（`sanitize` 只替换 `<>:"/\|?*%` 与控制字符）。

**Q：图片下载到了本地，ComfyUI 的 `output/` 里还有一份吗？**
有，而且 `filename_prefix` 也被改成了同一个基础名，两处名字一致，方便对照。

**Q：进度一直不动 / 卡在某一次运行？**
单次运行默认超时 600s，超时记为失败并继续下一组。本来就慢的任务可调 `task_engine.py` 里的 `wait_for_completion(..., timeout=600)`。

**Q：两个分组的运行范围重叠会怎样？**
照跑，前端弹「范围重叠」提示但不阻止——重合的那几次执行两遍，各自落到自己的文件夹。

**Q：任务能并发吗？**
不能。同一任务内顺序执行（每任务一个后台线程），多任务也建议串行——ComfyUI 本身就是单队列。

**Q：ComfyUI 在另一台机器 / 另一个端口？**
③ 页「ComfyUI 地址」填 `192.168.1.10:8188`；该地址在**创建任务时**生效，已创建的任务仍用旧客户端。

**Q：服务能给别人用吗？**
`--host 0.0.0.0` 可以，但**没有任何鉴权**，等于开放「提交任意工作流 + 写文件」的能力，只建议可信内网。

---

## 已知限制与计划

- [ ] 任务记录只在内存，重启后 ④ 页历史清空（计划落 SQLite）
- [ ] 分组「保存文件夹」不支持占位符替换（如 `{seed}`），按字面量建目录
- [ ] 工作流目录 / 输出根目录是代码内常量，未做成 `--workflow-dir` / `--output-dir` 参数
- [ ] `webui_frontend/` 是早期原型，未接后端
- [ ] 无鉴权、无 HTTPS，仅适合本机 / 内网
- [x] `__pycache__/*.pyc` 曾被误提交，现已加入 `.gitignore` 并从版本库移除

---

## 致谢

- [ComfyUI](https://github.com/comfyanonymous/ComfyUI) —— 工作流与 API
- [FastAPI](https://fastapi.tiangolo.com/) / [Uvicorn](https://www.uvicorn.org/) —— Web 层

## 许可证

仓库目前**未声明许可证**。若要开源给他人使用，建议补一个 `LICENSE`（MIT 或 Apache-2.0）；在补之前默认保留所有权利。
