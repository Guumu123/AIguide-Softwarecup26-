# AI 景区数字人向导（课程设计演示版）

本项目面向“AI 景区数字人向导”课程设计答辩，目标是**能稳定启动、能完整演示**，
不追求把已有开源项目重新实现一遍。

当前实现直接使用以下成熟项目作为底座：

| 模块 | 采用方案 | 本地地址 |
|---|---|---|
| 数字人、Live2D、文字/半双工语音对话、手动打断 | Open-LLM-VTuber 1.2.1 | http://127.0.0.1:12393 |
| 景区知识解析、向量化、混合检索与引用 | Dify 1.20.0 | http://127.0.0.1 |
| 景区知识与对话记录网关 | `scenic-guide/backend`，提供 OpenAI 兼容接口 | http://127.0.0.1:8000 |
| 知识库、数字人形象、感受度、数据大屏 | `scenic-guide/admin` | http://127.0.0.1:5174（开发模式端口；桌面模式下管理台是应用内窗口 `app://scenic`） |

Dify 在项目中不是数字人渲染器，也不负责语音；它承担 **RAG 知识层**：接收景区
Word/Markdown 资料，完成解析、分块、Embedding、向量存储、混合检索和 Rerank，
再把可引用证据交给本地知识网关。相比纯 SQLite 关键词检索，它能处理同义表达、
长文档语义召回和跨段落问题；代价是多一套服务、Embedding/Rerank 调用和相应延迟。
网关保留本地回退，Dify 不可用时演示仍可继续。

数字人默认使用已接入的 `deepfish`（DeepFish 大肥鱼）Live2D 皮套，不制作新服装。
该模型仅用于课程设计和非商业演示，作者、来源与许可见
`digital-human/live2d-models/deepfish/MODEL_NOTICE.md`。
多模态模型统一表述为 **Qwen3-Omni**；未配置 `DASHSCOPE_API_KEY` 时，
文本问答仍可使用 Dify 或 SQLite 本地知识检索结果完成降级演示。

## 目录结构

| 目录 | 用途 |
|---|---|
| `scenic-guide/` | 当前景区向导主工程：FastAPI 知识网关、Vue 管理后台、Dify 部署配置与数据库脚本 |
| `scenic-guide/desktop/` | 本地桌面应用（Electron）：管理台窗口、管理员登录、服务启停与 Edge 打开数字人 |
| `digital-human/` | Open-LLM-VTuber 数字人客户端：Live2D、语音对话与前端资源 |
| `demo-launcher/` | `景区导览数字人后台.exe` 的 C# 源码与图标构建脚本 |
| `tools/` | 源码展示导航等辅助工具 |
| `知识库/` | 景区原始资料、知识库示范数据 |
| `技术文档/` | 当前技术设计、验收报告与源码导览 |
| `课程设计文档/` | 正式课程设计提交材料 |
| `UML图/` | UML 九种图 PlantUML 源码与导出 PNG，用于课程设计提交材料 |
| `legacy/` | 已退出当前基线的旧原型与上游 Git 备份，仅作追溯 |
| `logs/` | 本地运行日志，不属于交付源码 |

旧目录 `guide-pwa/`、`app-v2/`、`launcher/` 已分别更名为
`scenic-guide/`、`digital-human/`、`demo-launcher/`；旧原型 `AI/`、`backend/`、
`flutter/`、`manager/` 已统一收进 `legacy/`。

## 一键启动（推荐）

双击项目根目录的 **`景区导览数字人后台.exe`**（或 **`打开数字人.lnk`**）即可拉起本地桌面应用
（`scenic-guide/desktop`）。启动器只有一个「打开后台」按钮，**不负责服务启停与 Docker 编排**。

管理台在桌面应用内以 `app://scenic` 窗口加载（只有开发模式才是 `http://127.0.0.1:5174`），
需要管理员账号登录；数字人页面只能由管理员在应用内用系统 Edge 打开。

服务启停、端口状态与日志查看都在应用内的「运行控制」页：

1. 服务列表是知识网关 `8000`、数字人 `12393`、Dify `80` 三行（管理台在应用内，没有 5174 一行）。
2. 页面提供「启动全部服务」「停止全部服务」按钮，也可对单个服务点“启动/停止”；状态每 5000 ms 刷新一次，端口探测用 `net.connect`。
3. 启动 Dify 会按需执行 `docker compose up -d`（工作目录 `scenic-guide/infra/dify/docker`）；“停止”只按端口结束进程，不会停止 Dify 容器。
4. 点「启动数字人页面（系统 Edge）」才会打开 `http://127.0.0.1:12393`。
5. 关闭桌面应用会结束它拉起的知识网关与数字人进程；Dify 容器独立运行，不会被停止。

桌面应用日志写在 `logs\console-backend.log`、`logs\console-avatar.log`、`logs\console-dify.log`、
`logs\console-electron.log`；命令行脚本 `start-demo.ps1` 的日志在 `logs\demo\<name>.out.log` 与 `<name>.err.log`。

启动器的界面说明、启停机制、构建方法和故障排查见
[`技术文档/05_演示启动器与运行控制.md`](技术文档/05_演示启动器与运行控制.md)。

## 命令行启动（备选）

在仓库根目录执行：

```powershell
powershell -ExecutionPolicy Bypass -File .\start-demo.ps1
```

脚本会依次检查并启动 `8000`、`12393`、`5174`、`80` 四个端口，必要时启动
Docker Desktop 和 Dify 容器，并打开数字人页面和管理后台。日志写入 `logs\demo\`。
如果只想启动三个业务进程、不管理 Dify：

```powershell
powershell -ExecutionPolicy Bypass -File .\start-demo.ps1 -SkipDify
```

## 三分钟演示流程

1. 打开数字人页面，展示 Live2D 皮套、连接状态和麦克风入口。
2. 输入“灵山大佛有多高？”，展示数字人字幕、语音播报、Live2D 动作和 Dify 引用。
3. 打开管理后台，展示 Dify 绑定、知识文档、FAQ、Top-K 检索和对话记录。
4. 说明 Qwen3-Omni 为多模态模型选型；当前已用真实 Key 跑通文本、语音转写和语音播报。

## 启用 Qwen3-Omni

复制配置并填写真实密钥：

```powershell
Copy-Item .\scenic-guide\.env.example .\scenic-guide\.env
```

至少修改：

```text
DASHSCOPE_API_KEY=sk-...
QWEN_OMNI_MODEL=qwen3.5-omni-flash
```

在控制台执行“停止全部”再“启动全部”（或重启 `start-demo.ps1`）后，文本回答改由 Qwen3-Omni 生成；
麦克风语音输入通过本地 `/api/transcribe` 转写。未配置密钥时，
知识代理回退到本地检索，语音转写回退到 Windows 离线中文识别。

## Dify 知识库

当前已部署 Dify 1.20.0，并创建“灵山胜境知识库”：

- Embedding：通义 `text-embedding-v4`；
- 检索：混合检索 + 通义 `gte-rerank-v2`；
- 资料：历史文化与景点指南、结构化景点数据、运营信息补充；
- 业务配置：`DIFY_BASE_URL`、`DIFY_API_KEY`、`DIFY_DATASET_ID` 位于
  `scenic-guide/.env`，其中 Key 不提交仓库。
- 启动器的“Dify 知识库”卡片和 `start-demo.ps1` 都可以自动启动 Docker
  Desktop 与 Compose；Dify 失败不会阻止其他三个服务启动，但后台会回退本地索引。

部署、重建、接口核对和验收证据见
[`技术文档/12_Dify知识库部署与验证.md`](技术文档/12_Dify知识库部署与验证.md)。

## 已演示通过

- Live2D 页面加载成功，能看到 `deepfish` 皮套和“已连接”状态。
- 文本问题经过本地知识代理，返回“灵山大佛通高 88 米”等资料事实。
- 回答能显示字幕并触发语音播报状态。
- 真实 DashScope 评测完成：100 题事实问答 100/100（100%）；知识代理 30 次首音频 P95 2884.8 ms；数字人链路优化后 30/30 成功，P95 3108.6 ms，服务端首个可播放 WAV 已低于 5 秒；浏览器实际扬声器首声 10/10 成功，P95 4953.7 ms（文本框提交口径），10 题语音质量 10/10 通过。详见 [`技术文档/13_P0验收实施报告.md`](技术文档/13_P0验收实施报告.md)。
- 游客运营分析已完成本地闭环：140,447 条历史样例、8 个只读接口和 Vue 页面，支持筛选、KPI、图表和质量报告。
- Dify 1.20.0 已完成真实上传、解析、混合检索、Rerank、聊天引用和删除闭环；
  “灵山大佛有多高？”首条引用明确包含通高 88 米。
- 管理后台可打开，知识库、检索测试、对话记录和统计页面可用。
- 后端自动化测试通过，当前为 29 项。
- 本轮摘要：本地桌面应用（Electron，`app://scenic` 管理台）已可用，管理员登录与审计已生效；
  运行库共 10 张表（7 张业务表 + 3 张管理端表 `admin_user`、`admin_session`、`admin_audit_log`）。

## 演示边界

- 语音交互为半双工：手动开始/结束录音，转写后生成回答并播报；播报中可手动停止/打断。不宣称持续收音、自动 VAD 或语音插话，全双工不作为本期目标。
- 没有真实 `DASHSCOPE_API_KEY` 时，回答是“本地知识检索 + 模板化表述”，不是大模型实时生成。
- Dify 当前为单机本地部署，不是高可用集群；Dify 异常时自动回退 SQLite 关键词
  检索，答辩时不得把回退结果说成 Dify 检索。
- Edge TTS 在线音色已实测；断网或服务异常时自动回退到 Windows 系统中文语音。
- 不实现 GPS/室内定位，不实现服装/换装系统。
- `deepfish` 由神宫凉子制作、霓虹猫_NeonNeko 建模，来源为 B 站
  `BV1KmxY66EZ3`，角色许可为 CC BY-NC-SA 4.0；仅用于课程设计，
  不得商用或二次分发模型文件。

更细的运行说明见 `scenic-guide/README.md`；启动器设计与运行控制见
`技术文档/05_演示启动器与运行控制.md`。

## 课程设计正式文档

- [需求分析文档](课程设计文档/01_需求分析文档.md)
- [概要设计文档](课程设计文档/02_概要设计文档.md)
- [详细设计文档](课程设计文档/03_详细设计文档.md)
- [数据库设计文档](课程设计文档/04_数据库设计文档.md)
- [可行性分析文档](课程设计文档/05_可行性分析文档.md)

Word 版本：

- [需求分析文档](课程设计文档/Word版/01_需求分析文档.docx)
- [概要设计文档](课程设计文档/Word版/02_概要设计文档.docx)
- [详细设计文档](课程设计文档/Word版/03_详细设计文档.docx)
- [数据库设计文档](课程设计文档/Word版/04_数据库设计文档.docx)
- [可行性分析文档](课程设计文档/Word版/05_可行性分析文档.docx)
