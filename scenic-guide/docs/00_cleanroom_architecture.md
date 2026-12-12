# 00 当前架构

> 2026-12-11 校正：游客端统一表述为 Open-LLM-VTuber Web 前端；`scenic-guide/web`
> 是已停用的自研游客端，不属于当前交付入口。
>
> 2026-11-20 修订：新增游客运营分析的历史数据链路和管理端边界。
>
> 2026-11-18 修订：课程设计以“成熟项目 + 少量集成”为主，
> 不再采用从零重写数字人的 clean-room 路线。

## 1. 技术路线

数字人使用 **Open-LLM-VTuber 1.2.1** 作为底座，直接获得：

- Live2D Web 前端和 DeepFish 大肥鱼皮套；
- 文字输入、TTS 播报、字幕、角色记忆和手动打断；
- WebSocket 会话协议与对话日志；
- 可扩展的 LLM、ASR、TTS 适配器接口。

本项目只补充课程设计需要、底座中不存在的业务能力：

- 景区知识库检索与 OpenAI 兼容适配；
- Qwen3-Omni 语音转写适配；
- 知识库、数字人配置、游客感受度、数据大屏和游客运营分析管理页面。

## 2. 运行架构

```text
浏览器
  └─ Open-LLM-VTuber Web 前端（127.0.0.1:12393）
        ├─ Live2D：deepfish（DeepFish 大肥鱼）
        ├─ 对话：WebSocket
        ├─ ASR：omni_asr → 127.0.0.1:8000/api/transcribe
        ├─ LLM：openai_compatible_llm → 127.0.0.1:8000/v1
        └─ TTS：Edge TTS，失败时回退 Windows 系统语音
                         │
                景区知识代理（127.0.0.1:8000）
                  ├─ /v1/chat/completions（流式/非流式）
                  ├─ Dify 1.20 本地检索（混合 + Rerank）
                  ├─ SQLite 本地文档与 FAQ 检索
                  ├─ Qwen3-Omni 文本生成（配置 Key 时）
                  └─ 对话轮次写入 SQLite
                         │
                管理后台（桌面模式：应用内窗口 app://scenic；开发模式：127.0.0.1:5174）
                  ├─ 知识文档与 FAQ
                  ├─ 数字人形象记录
                  ├─ 游客感受度
                  ├─ 游客运营分析（2025 历史样例）
                  ├─ 数据大屏与对话记录
                  └─ 路线效果分析
                         │
                 SQLite tourism_* / fact_* / dim_* / ads_* / dq_*（实测 11 张表）
                  ← 本地 ETL（游客行为 Excel，可选 Hive 演示）
```

桌面入口 `景区导览数字人后台.exe` 位于上述三个服务之上，现已瘦身为只负责拉起本地桌面应用
（`scenic-guide/desktop`）；端口检测、服务启停、打开页面和收集日志都迁入应用内的「运行控制」页，
不改变业务链路。桌面模式下管理台在应用内窗口（`app://scenic`）加载，5174 只是开发模式的 vite 端口。
只打开数字人时可使用 `打开数字人.lnk`。
设计与排障说明见
[`技术文档/05_演示启动器与运行控制.md`](../../技术文档/05_演示启动器与运行控制.md)。

## 3. 关键接入点

### 3.1 OpenAI 兼容知识接口

`scenic-guide/backend/app/api/openai_compat.py` 提供：

```text
POST /v1/chat/completions
```

`digital-human/conf.yaml` 使用：

```yaml
llm_provider: openai_compatible_llm
base_url: http://127.0.0.1:8000/v1
model: scenic-guide
```

这样 Open-LLM-VTuber 的对话状态机和前端不需要改动。

### 3.2 Qwen3-Omni 语音转写

`digital-human/src/open_llm_vtuber/asr/omni_asr.py` 将浏览器录音转为 16 kHz WAV，
提交到知识代理的 `/api/transcribe`。知识代理再调用 DashScope
OpenAI 兼容接口的 `qwen3.5-omni-flash`。

### 3.3 离线演示回退

- 无 DashScope Key：知识代理直接返回本地检索到的证据句，并标注“资料中查到”；
  语音转写回退到 Windows `System.Speech` 的 `zh-CN` 识别器。
- Edge TTS 无法联网：`edge_tts.py` 调用 Windows `System.Speech` 生成中文 WAV。
- 无 Dify：使用 SQLite 文档分块与 FAQ 关键词检索；当前演示环境已接入
  本地 Dify 1.20.0，正常请求优先返回 Dify 引用。

这些回退只保证课堂演示可用，不等同于在线大模型的完整能力。

### 3.4 历史游客运营分析

游客运营分析走独立数据链路：

```text
游客行为 Excel
  → 本地流式 ETL / 可选 Hive
  → fact_tourism_visit + dim_attraction + ADS（含总览） + 质量报告
  → SQLite tourism_* / fact_* / dim_* / ads_* / dq_* 表（实测 11 张表）
  → /api/admin/tourism/*
  → Vue“游客运营分析”页面
```

- 表类别覆盖 `tourism_*`、`fact_*`、`dim_*`、`ads_*` 与 `dq_*`（如 `dq_tourism_quality`、`dim_date`、`dim_attraction_content_variant`），实测 11 张表。
- 数据范围是 2025-01-01 至 2025-12-31 的历史样例，不是实时数据。
- 记录数、游客数、次均消费、2–5 分满意度和景点样本量必须同时展示。
- 景点长文本只存在维表，事实表不保存 `attraction_content` 或 `user_nickname`。
- Hive 是可选的批处理证据链，不是在线请求依赖；虚拟机不可用时本地 ETL 仍可交付。
- 历史指标不得写入 `dashboard_metric_hourly`，也不得替代游客感受度的实时情感结果。

## 4. 范围决策

| 事项 | 决策 |
|---|---|
| 数字人底座 | Open-LLM-VTuber，直接运行，不重写 |
| 数字人服装 | 本期不做，只用已接入的 `deepfish` 皮套 |
| 多模态模型 | 明确为 Qwen3-Omni |
| 终端 | Open-LLM-VTuber Web 前端 + 桌面浏览器演示 |
| 定位 | 不做 |
| 管理后台 | 保留并细化，使用 SQLite 持久化；新增游客运营分析独立页面和接口 |
| 旧原型 | `flutter/`、旧 `backend/`、`manager/`、`AI/` 不作为实现基线 |

## 5. 当前限制

- 语音交互为半双工：手动开始/结束录音，WAV 转写后生成并播报；播报中可手动停止，不实现持续收音、自动 VAD 或自动语音插话。全双工不作为本期目标。
- 无真实 `DASHSCOPE_API_KEY` 时，文本回答是本地知识回退，语音转写走 Windows 离线识别。
- Windows 离线识别要求系统安装 `zh-CN` 语音识别器，且只保证中文普通话课堂演示。
- 管理后台的形象配置与 `digital-human/conf.yaml` 尚未自动同步。
- 游客运营分析使用 2025 年历史样例数据，当前不接入真实景区经营数据，也不提供 GPS/实时拥堵路线。
- 已有 100 题准确率报告（100/100）和两条语音链路报告；知识代理首音频 P95
  2884.8 ms。数字人接入原生音频桥接后，30 次服务端首音频测试 P95 为
  3108.6 ms，已达到 5 秒目标。浏览器实际扬声器首声另测 10/10，P95
  4953.7 ms（文本框提交口径）；10 题质量回归 10/10 通过。
- `deepfish` 仅获准用于非商业课程演示，不得把模型文件提交到公开仓库或二次分发。
