# 评测与延迟报告

## 最新实测结果（2026-11-20）

| 指标 | 结果 | 目标 |
|---|---:|---:|
| 100 题事实问答 | 100 / 100（100%） | ≥ 90% |
| 文本问答 P50 / P95 | 1082.2 / 1336.8 ms | - |
| 知识代理首音频 P50 / P95 | 2632.5 / 2884.8 ms | < 5000 ms |
| 知识代理首音频最大值 | 2993.9 ms | - |
| 数字人链路优化前首音频 P50 / P95 | 5183.3 / 6237.3 ms | < 5000 ms |
| 数字人链路优化后首音频 P50 / P95 | **2682.6 / 3108.6 ms** | < 5000 ms |
| 数字人链路优化后首音频最大值 | **4040.4 ms** | - |
| 数字人语音请求成功 | 30 / 30（优化后一次尝试） | 30 / 30 |

本轮使用真实 DashScope 在线调用和 `qwen3.5-omni-flash`；首音频测试走真实
16 kHz WAV 转写链路，没有使用 `--text` 冒烟模式。100 题由 97/100 提升到 100/100。

需要区分两条链路：知识代理的 2884.8 ms 只覆盖 Omni 原生音频流；数字人优化前
走 `omni_asr + 文本回答 + Edge TTS`，P95 为 6237.3 ms。接入原生音频桥接后，
服务端首个可播放 WAV 的 P95 为 3108.6 ms，已达到 5 秒目标；浏览器文本框提交口径的
实声抽测已完成 10/10，P95 4953.7 ms（与 `scenic-guide/README.md` 和
`docs/02_requirements_fit.md` 同批记录一致）。完整结果、阶段拆分和复现命令见
[`reports/REPORT.md`](reports/REPORT.md)。

## 100 题事实集

`questions.jsonl` 由 `build_question_bank.py` 生成，题目依据 `知识库/示范景区公开资料包` 中的灵山胜境结构化资料与历史文化指南整理。每题包含：

- `question`：游客问法；
- `category`：数字事实、历史文化、景点事实、运营信息或游览建议；
- `expected_groups`：答案必须命中的关键事实组；
- `source_fact`：对应事实来源标识。

当前包含 100 题，其中前 25 个事实各有两个同义/口语化问法，用于检查表达变化下的稳定性。

重建题库：

```powershell
scenic-guide\backend\.venv\Scripts\python.exe scenic-guide\eval\build_question_bank.py
```

## 运行真实问答评测

先配置 `DASHSCOPE_API_KEY` 并启动后端，然后把知识文档上传到管理端知识库。
Dify 是可选检索后端；未配置时使用本地 SQLite 知识索引。本轮实测知识库为
3 份文档、29 个分块、7 条 FAQ。

```powershell
scenic-guide\backend\.venv\Scripts\python.exe scenic-guide\eval\run_eval.py `
  --base-url http://127.0.0.1:8000 `
  --output scenic-guide\eval\reports\eval-real.json `
  --delay 2 --retries 4
```

脚本逐题调用 `POST /api/chat`，按 `expected_groups` 做关键事实命中判定，并输出：

- 总体准确率；
- 各分类准确率；
- 每题回答、引用、耗时和失败原因；
- 文本问答 P50/P95 延迟。

只有 `accuracy >= 0.90` 时退出码为 0。该判定是自动事实命中，不替代专家组对自然度、讲解质量和情感表达的评审。

## 运行知识代理首音频延迟

准备一段 16 kHz 单声道 WAV 游客提问，然后执行 30 次：

```powershell
scenic-guide\backend\.venv\Scripts\python.exe scenic-guide\eval\run_latency.py `
  --base-url http://127.0.0.1:8000 `
  --audio .\question.wav `
  --runs 30 `
  --output scenic-guide\eval\reports\latency-real.json `
  --delay 1.5 --retries 4
```

计时从发起单次 WAV 语音请求开始，到收到第一个 `audio.chunk` 结束，覆盖转写、
检索和首段音频生成。该测试对应半双工一问一答，不代表全双工或持续收音。
本轮 30 次实测 P95 为 2884.8 ms，低于 `--target-ms` 默认的 5000 ms。

不要在正式报告中混用 `--text` 冒烟结果和真实转写结果。`--text` 只用于在转写服务异常时定位链路，报告中必须注明。

## 运行全栈功能自检

`fullstack_test.py` 覆盖全部 39 条 HTTP 接口 + 1 条 WebSocket（`/ws/session`）与两个前端的构建，用于一次跑通整个系统的功能面：

```powershell
scenic-guide\backend\.venv\Scripts\python.exe scenic-guide\eval\fullstack_test.py
```

测试分组为基础设施、游客端 API、语音链路、管理端 API、管理端内容级断言、游客分析、
OpenAI 兼容、WebSocket、数字人 E2E、前端、前端构建和回归幂等。管理端只读接口除状态码外
还会校验业务内容（KPI 数值、文档与 FAQ 字段、Dify 绑定状态、公开与内部形象一致性等），
避免仅凭 HTTP 200 判定通过。

脚本会自行写入并清理测试数据：上传一个临时文档并在结束时删除、新增的 FAQ 在结束时删除、
形象配置写回读取到的原值。它不会修改景区知识库与正式 FAQ 内容。报告写入
`reports/fullstack-test-<时间戳>.json`，音频只记录字节数而不保留 base64，避免报告体积膨胀。

`--skip-build` 可跳过两个前端的 `npm run build`，只跑运行时断言。Dify 未启动时检索会回退到
本地索引，报告中 `source` 字段会体现实际使用的检索来源。

## 验证浏览器麦克风链路

`mic_e2e.py` 按前端真实协议（`mic-audio-data` → `mic-audio-end`）把一段真实人声投喂给数字人，
用于复核浏览器录音从采集、转写、检索、生成到回放和落库的完整路径：

```powershell
digital-human\.venv\Scripts\python.exe scenic-guide\eval\mic_e2e.py `
  --wav scenic-guide\eval\p0_audio\q001.wav --keep-open 3
```

脚本会打印转写文本、字幕增量、首音频到达时刻与 `display_text`，并把该轮写入 `guide.db` 的
`conversation_turn`（`input_mode=voice`）。`--keep-open` 用于在收到首包后继续保持连接，避免
服务端把该轮记为 `interrupted=1`。链路口径与实测结果见 `技术文档/02_语音交互与Live2D专项设计.md` §4.7。

### 逐包解码与整轮收尾（`mic_e2e_probe.py`）

`mic_e2e_probe.py` 在 `mic_e2e.py` 协议的基础上多打印两件事：每个 `audio` 包解出的 WAV 头
（采样率 / 声道 / 位宽 / 帧数 / 时长），以及整轮的时间线。它不会在收到首包后立刻断开，
而是等「静默 N 秒」后收尾，让网关侧那一轮正常走完并落库（`interrupted=0`）：

```powershell
digital-human\.venv\Scripts\python.exe scenic-guide\eval\mic_e2e_probe.py `
  --wav scenic-guide\eval\p0_audio\q001.wav --idle-seconds 5
```

首包 b64len=19260 表示桥接首批 300 ms（24 kHz 单声道 16 bit），后续批 32060（500 ms）、
尾包 6460（100 ms）；回退链路的 Edge TTS 则是整段 WAV，体积与前者完全不同。

### 直连网关量语音桥接时间线（`guide_stream_probe.py`）

绕过数字人外壳，直接 POST 网关 `/api/chat/audio/stream`，逐条打印 SSE 事件的到达时刻，
用于把首音频耗时拆成转写 / 检索 / 首文本 / 首音频四段：

```powershell
scenic-guide\backend\.venv\Scripts\python.exe scenic-guide\eval\guide_stream_probe.py `
  --url http://127.0.0.1:8000/api/chat/audio/stream `
  --wav scenic-guide\eval\p0_audio\q001.wav
```

两个探针的实测结果与口径澄清见 `技术文档/02_语音交互与Live2D专项设计.md` §4.7.5。

## 运行数字人完整链路延迟

该测试使用 `digital-human` 的真实 WebSocket 链路，必须同时启动 `scenic-guide/backend`
和 `digital-human`：

```powershell
digital-human\.venv\Scripts\python.exe digital-human\scripts\run_avatar_latency.py `
  --audio .\logs\demo\asr_test_16k.wav `
  --runs 30 --warmup 1 --delay 1.5 --retries 4 --retry-base 10 `
  --target-ms 5000 --save-first-audio `
  --output scenic-guide\eval\reports\avatar-latency-real.json
```

计时从发送第一个 WAV 分片开始，到收到第一个合法 RIFF/WAVE 音频载荷结束，
覆盖 `mic-audio-data -> omni_asr -> 文本回答 -> Edge TTS -> WebSocket audio`。
脚本会同时记录“从 `mic-audio-end` 起算”的耗时，并保存首个音频样本
`avatar-first-audio.wav` 供试听验证。

优化前基线 30/30 成功，P50 5183.3 ms、P95 6237.3 ms、最大 6433.0 ms，未达到 5 秒。
阶段拆分显示 ASR 约 1.9 秒、LLM 首句约 0.9 秒、Edge TTS 首段约 2.2 秒。
不要把知识代理的 2884.8 ms 当作数字人页面的延迟。

### 原生音频桥接优化后

`digital-human` 默认启用 `GUIDE_AUDIO_STREAM_ENABLED=1`。正式验收应关闭重试，
避免慢请求被重试掩盖：

```powershell
digital-human\.venv\Scripts\python.exe digital-human\scripts\run_avatar_latency.py `
  --audio .\logs\demo\asr_test_16k.wav `
  --runs 30 --warmup 1 --delay 1.5 --retries 0 `
  --target-ms 5000 --save-first-audio --chain-profile guide `
  --output scenic-guide\eval\reports\avatar-latency-optimized.json
```

本轮 30/30 成功，P50 2682.6 ms、P95 3108.6 ms、最大 4040.4 ms，全部为一次
尝试。首音频样本保存为 `avatar-first-audio-optimized.wav`，不会覆盖旧基线。
`--chain-profile` 只写报告标签，不会切换服务端链路。需要复跑旧链路时，必须先
设置 `GUIDE_AUDIO_STREAM_ENABLED=0` 并重启 `digital-human`，再用
`--chain-profile legacy` 标注，同时确认日志里没有
`Guide audio first WAV sent`。否则报告标签可能与真实链路不一致。

## DashScope 限流与复现

首次完整评测在第 55 题附近收到 `HTTP 429 insufficient_quota`。随后用最小文本请求
确认 Key 和账户可用，单个请求返回 200；问题定位为连续请求触发的额度/速率限制，
不是 Key 失效，也没有替换主模型。

- `--delay` 控制请求间隔：100 题评测默认 2 秒，延迟测试默认 1.5 秒；
- `--retries` 和 `--retry-base` 对 429、500、502、503、504 做指数退避重试；
- 最终 100 题和 30 次延迟测试均未再被 429 中断；
- 首次受限时的 71% 记录保留在 `reports/eval-real-quota-limited.json`，不作为最终成绩。
