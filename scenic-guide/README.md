# AI 景区数字人导览（课程设计演示版）

> 当前交付目标是“能启动、能演示”。数字人直接使用成熟项目
> **Open-LLM-VTuber 1.2.1**（`digital-human/`，MIT）作为底座；
> 本目录保留景区知识代理与 Vue 管理后台，不再维护自研游客端。

## 1. 运行组成

| 服务 | 目录 | 默认地址 | 作用 |
|---|---|---|---|
| 数字人 | `digital-human/` | http://127.0.0.1:12393 | Live2D、文字/半双工语音对话、字幕、手动打断、播报 |
| 知识库 | `infra/dify/` | http://127.0.0.1 | 文档解析、分块、Embedding、混合检索与 Rerank |
| 知识代理 | `scenic-guide/backend/` | http://127.0.0.1:8000 | OpenAI 兼容接口、本地知识检索、Qwen3-Omni 适配 |
| 管理后台 | `scenic-guide/admin/` | http://127.0.0.1:5174（开发模式端口；桌面模式下管理台是应用内窗口 `app://scenic`） | 知识库、FAQ、形象配置、感受度、数据大屏 |

数字人页面使用 Open-LLM-VTuber 自带 Web 前端和 `deepfish`（DeepFish 大肥鱼）
Live2D 皮套。模型仅用于课程设计和非商业演示，不得二次分发。
知识代理通过 `POST /v1/chat/completions` 接入 Open-LLM-VTuber，
不需要修改其 LLM 协议。

## 2. 一键启动（推荐）

双击项目根目录的 **`景区导览数字人后台.exe`**（或 `打开数字人.lnk`）会拉起本地桌面应用
`scenic-guide/desktop`：

- 管理后台以独立窗口运行；首次运行设置管理员账号，之后每次启动校验账号密码；
- 应用内「运行控制」页提供知识网关、数字人和 Dify 的状态检测、启动/停止与日志入口；
- 「启动数字人页面」用系统 Edge 打开 `http://127.0.0.1:12393`；
- 除登录、初始化与登出外，管理端接口均要求 `Authorization: Bearer <token>`；
- 登录、登出、创建管理员账号与登录失败，以及桌面应用运行控制里的服务启停、打开数字人页面会写入 `admin_audit_log`；删文档与改形象当前不写审计。

“景区导览数字人后台”启动器源码与构建说明见 [`../demo-launcher/README.md`](../demo-launcher/README.md)；
完整的设计、启停流程、日志和排障说明见
[`../技术文档/05_演示启动器与运行控制.md`](../技术文档/05_演示启动器与运行控制.md)。

## 3. 命令行启动（备选）

在仓库根目录：

```powershell
powershell -ExecutionPolicy Bypass -File .\start-demo.ps1
```

脚本会跳过已启动的服务，并等待三个业务端口和 Dify 就绪。Dify 未启动时，
脚本会按需启动 Docker Desktop 并执行 Compose。日志位于根目录 `logs\demo\`。
只启动服务、不自动打开浏览器：

```powershell
powershell -ExecutionPolicy Bypass -File .\start-demo.ps1 -NoBrowser
```

只启动三个业务进程、不管理 Dify：

```powershell
powershell -ExecutionPolicy Bypass -File .\start-demo.ps1 -SkipDify
```

## 4. 手动启动

### 4.1 知识代理

```powershell
cd D:\Desktop\softwarecup\scenic-guide\backend
.\.venv\Scripts\python.exe -m uvicorn app.main:app `
  --host 127.0.0.1 --port 8000
```

初始化演示 FAQ 与 `deepfish` 形象记录：

```powershell
.\.venv\Scripts\python.exe .\scripts\seed_demo.py
.\.venv\Scripts\python.exe .\scripts\import_knowledge.py
```

`import_knowledge.py` 默认导入 `知识库/示范景区公开资料包`，包括本次新增的
`灵山胜境运营信息补充.md`；已存在的同名文档会自动跳过。

### 4.2 数字人

```powershell
cd D:\Desktop\softwarecup\digital-human
.\.venv\Scripts\python.exe .\run_server.py
```

### 4.3 管理后台

```powershell
cd D:\Desktop\softwarecup\scenic-guide\admin
npm run dev
```

### 4.4 Dify 知识库

控制台或 `start-demo.ps1` 会自动执行以下步骤；手工排查时也可以直接运行：

```powershell
cd D:\Desktop\softwarecup\scenic-guide\infra\dify\docker
docker compose up -d
docker compose ps
```

控制台地址为 `http://127.0.0.1`。首次部署、Dataset 和密钥配置见
[`infra/README.md`](infra/README.md)。

## 5. Qwen3-Omni 配置

```powershell
Copy-Item D:\Desktop\softwarecup\scenic-guide\.env.example `
  D:\Desktop\softwarecup\scenic-guide\.env
```

填写真实 DashScope Key：

```text
DASHSCOPE_API_KEY=sk-...
QWEN_OMNI_MODEL=qwen3.5-omni-flash
```

重启知识代理后：

- 文本问答优先使用 Qwen3-Omni 生成；
- 浏览器麦克风录音提交到 `/api/transcribe`，由 Qwen3-Omni 转写；
- 当前已配置本地 Dify 1.20.0，优先使用混合检索、通义 Embedding 和 Rerank；
  Dify 不可用时回退 SQLite 本地知识索引。

未配置 Key 时，文本问答自动回退到本地知识证据，仍可完成课堂演示；
语音转写会尝试窗口本机 `System.Speech` 的 `zh-CN` 识别器（需已安装中文语音包）。

## 6. 演示步骤

1. 打开数字人页面，确认 Live2D 皮套和“已连接”状态。
2. 输入“灵山大佛有多高？”，观察字幕、语音播报和 Live2D 动作。
3. 打开管理后台，展示知识文档、FAQ、Top-K 检索和最近对话。
4. 在答辩中说明：联网时使用 Qwen3-Omni，本地无 Key 时使用知识回退和 Windows 离线识别。

## 7. 当前实现

- 数字人底座：Open-LLM-VTuber 1.2.1，使用其 Web 前端、Live2D、对话记忆和手动打断能力。
- 视觉形象：`deepfish`（DeepFish 大肥鱼）Live2D 皮套，不做服装/换装系统。
- 语音交互：半双工一问一答，手动录音 → WAV 转写 → 回答生成 → 播报；播报中可手动停止，不启用持续 VAD。
- 语音识别：自定义 `omni_asr` 适配器，WAV 上行到本地知识代理；在线失败时回退到 Windows 中文识别。
- 语音合成：Edge TTS 中文音色；网络不可用时回退到 Windows 系统中文语音。
- 知识库：Dify 1.20.0 本地实例 + 通义 `text-embedding-v4` + 混合检索 +
  `gte-rerank-v2`；无 Dify 时使用 SQLite 文档分块、FAQ 和关键词检索。
- 管理后台：本地 SQLite 持久化知识文档、FAQ、形象配置和对话统计。
- 游客运营分析：已实现独立 ETL、SQLite 分析库、`/api/admin/tourism/*` 只读接口和 Vue 页面；数据范围是 2025 年历史样例，不接入实时大屏。

### 游客运营分析执行

游客分析数据写入独立的 `var/tourism-analysis.db`，默认不与数字人实时数据库
`var/guide.db` 混用。首次运行先安装后端依赖，再执行导入：

```powershell
cd D:\Desktop\softwarecup\scenic-guide\backend
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe .\scripts\import_tourism.py `
  --excel "D:\Desktop\softwarecup\知识库\示范景区公开资料包\景点景区旅游数据行为分析数据.xlsx" `
  --db "D:\Desktop\softwarecup\scenic-guide\var\tourism-analysis.db" `
  --report "D:\Desktop\softwarecup\scenic-guide\var\tourism_quality.json" `
  --hive-dir "D:\Desktop\softwarecup\scenic-guide\var\tourism-hive"
```

启动后台后访问 `http://127.0.0.1:5174/`（桌面模式下在应用内窗口打开后台），选择“游客运营分析”。如使用其他
分析库，可在启动前设置 `TOURISM_DB_PATH`。本轮实测结果、接口证据和 CentOS 7
集群限制见 [`eval/reports/tourism-analysis-run-20261120.md`](eval/reports/tourism-analysis-run-20261120.md)。

## 8. 验证

```powershell
cd D:\Desktop\softwarecup\scenic-guide\backend
.\.venv\Scripts\python.exe -m pytest -q

Invoke-RestMethod http://127.0.0.1:8000/api/health

# 管理端接口需要令牌：先登录，取响应里的 token 再调用
$login = Invoke-RestMethod -Method Post `
  -Uri http://127.0.0.1:8000/api/admin/login `
  -ContentType 'application/json' `
  -Body '{"username":"admin","password":"<password>"}'

Invoke-RestMethod -Method Post `
  -Uri http://127.0.0.1:8000/api/admin/knowledge/retrieve `
  -Headers @{Authorization="Bearer $($login.token)"} `
  -ContentType 'application/json' `
  -Body '{"query":"灵山大佛有多高？","top_k":4}'

cd D:\Desktop\softwarecup\digital-human
.\.venv\Scripts\python.exe .\scripts\smoke_ws.py `
  --text "灵山大佛有多高？"

cd D:\Desktop\softwarecup\scenic-guide\admin
npm run build
```

### 实测结果（2026-11-20）

| 指标 | 结果 |
|---|---:|
| 100 题事实问答 | 100 / 100（100%） |
| 文本问答 P50 / P95 | 1082.2 / 1336.8 ms |
| 知识代理 30 次首音频 P95 | 2884.8 ms |
| 数字人链路优化前 P50 / P95 | 5183.3 / 6237.3 ms |
| 数字人链路优化后 P50 / P95 | **2682.6 / 3108.6 ms** |
| 数字人链路优化后最大首音频 | **4040.4 ms** |
| 数字人语音请求成功 | 30 / 30（优化后全部一次尝试） |
| 浏览器实际扬声器首声 P50 / P95 | 4461.2 / **4953.7 ms**（10/10，文本框提交口径） |
| 10 题语音质量回归 | 10 / 10 通过 |
| Dify 检索 | 3 份资料 `completed`；`source=dify`；首条 88 米证据 score 0.9346 |
| 后端自动化测试 | 29 passed |

评测使用 `qwen3.5-omni-flash` 和真实 DashScope 在线调用；首音频测试走真实
16 kHz WAV 转写链路，不使用 `--text` 冒烟数据。需要区分两条链路：知识代理的
2884.8 ms 只覆盖 Omni 原生音频流；数字人链路优化前走 `omni_asr + 文本回答 +
Edge TTS`，P95 为 6237.3 ms。2026-11-20 已把 `digital-human` 音频输入接入知识代理的
`POST /api/chat/audio/stream`，按 300/500 ms 把原生 PCM 封装为 WAV，正式 30 次
测试 30/30 成功，P95 降至 3108.6 ms，**服务端首个可播放 WAV 已低于 5 秒**。
浏览器实际扬声器回环另测 10/10 成功，P95 为 4953.7 ms；该次 `t0` 使用文本框
提交问题，不等同于“松开录音按钮”口径。完整明细、阶段拆分和复现命令见
[`eval/reports/REPORT.md`](eval/reports/REPORT.md)。

## 9. 演示边界

- 没有真实 Key 时，回答来自“本地检索 + 模板化表述”，不是 Qwen3-Omni 实时生成。
- Windows 离线识别依赖系统已安装 `zh-CN` 语音识别器，不能替代在线 Qwen3-Omni 的多语言能力。
- `deepfish` 由神宫凉子制作、霓虹猫_NeonNeko 建模，来源为 B 站
  `BV1KmxY66EZ3`，角色许可为 CC BY-NC-SA 4.0；仅限课程设计、个人学习和
  非商业演示，不得二次分发模型文件。
- 管理后台记录的形象配置不会自动改写 `digital-human/conf.yaml`；当前实际皮套以该配置为准。
- 不做 GPS/室内定位，不把半双工描述成全双工；当前不实现持续收音、自动 VAD 或语音插话。
- 100 题准确率和两条首音频 P95 仅引用本轮实测报告，不外推到其他模型、网络环境或全双工场景。
- 数字人服务端首音频已通过 5 秒验收；但当前计时终点是 WebSocket 收到首个合法
  WAV，不是扬声器首声。浏览器实声已另测 10/10，P95 4953.7 ms，但使用文本框
  提交口径；不得把服务端 3108.6 ms 写成实际首声。

## 10. 详细文档

- [当前架构](docs/00_cleanroom_architecture.md)
- [API 契约](docs/01_api_contract.md)
- [赛题需求契合度](docs/02_requirements_fit.md)
- [管理后台详细设计（含游客运营分析）](../技术文档/04_管理后台详细设计.md)
- [游客运营分析需求与设计](../技术文档/07_游客行为数据分析小项目需求文档.md)
- [游客运营分析技术设计](../技术文档/08_游客行为数据分析小项目设计文档.md)
