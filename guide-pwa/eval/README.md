# 评测与延迟报告

## 最新实测结果（2026-11-19）

| 指标 | 结果 | 目标 |
|---|---:|---:|
| 100 题事实问答 | 100 / 100（100%） | ≥ 90% |
| 文本问答 P50 / P95 | 1082.2 / 1336.8 ms | - |
| 知识代理首音频 P50 / P95 | 2632.5 / 2884.8 ms | < 5000 ms |
| 知识代理首音频最大值 | 2993.9 ms | - |
| 数字人完整链路首音频 P50 / P95 | 5183.3 / 6237.3 ms | < 5000 ms |
| 数字人完整链路首音频最大值 | 6433.0 ms | - |
| 数字人语音请求成功 | 30 / 30 | 30 / 30 |

本轮使用真实 DashScope 在线调用和 `qwen3.5-omni-flash`；首音频测试走真实
16 kHz WAV 转写链路，没有使用 `--text` 冒烟模式。100 题由 97/100 提升到 100/100。

需要区分两条链路：知识代理的 2884.8 ms 只覆盖 Omni 原生音频流；数字人页面实际
走 `omni_asr + 文本回答 + Edge TTS`，P95 为 6237.3 ms，**未达到 5 秒目标**。
完整结果、阶段拆分和复现命令见 [`reports/REPORT.md`](reports/REPORT.md)。

## 100 题事实集

`questions.jsonl` 由 `build_question_bank.py` 生成，题目依据 `知识库/示范景区公开资料包` 中的灵山胜境结构化资料与历史文化指南整理。每题包含：

- `question`：游客问法；
- `category`：数字事实、历史文化、景点事实、运营信息或游览建议；
- `expected_groups`：答案必须命中的关键事实组；
- `source_fact`：对应事实来源标识。

当前包含 100 题，其中前 25 个事实各有两个同义/口语化问法，用于检查表达变化下的稳定性。

重建题库：

```powershell
guide-pwa\backend\.venv\Scripts\python.exe guide-pwa\eval\build_question_bank.py
```

## 运行真实问答评测

先配置 `DASHSCOPE_API_KEY` 并启动后端，然后把知识文档上传到管理端知识库。
Dify 是可选检索后端；未配置时使用本地 SQLite 知识索引。本轮实测知识库为
3 份文档、29 个分块、7 条 FAQ。

```powershell
guide-pwa\backend\.venv\Scripts\python.exe guide-pwa\eval\run_eval.py `
  --base-url http://127.0.0.1:8000 `
  --output guide-pwa\eval\reports\eval-real.json `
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
guide-pwa\backend\.venv\Scripts\python.exe guide-pwa\eval\run_latency.py `
  --base-url http://127.0.0.1:8000 `
  --audio .\question.wav `
  --runs 30 `
  --output guide-pwa\eval\reports\latency-real.json `
  --delay 1.5 --retries 4
```

计时从发起单次 WAV 语音请求开始，到收到第一个 `audio.chunk` 结束，覆盖转写、
检索和首段音频生成。该测试对应半双工一问一答，不代表全双工或持续收音。
本轮 30 次实测 P95 为 2884.8 ms，低于 `--target-ms` 默认的 5000 ms。

不要在正式报告中混用 `--text` 冒烟结果和真实转写结果。`--text` 只用于在转写服务异常时定位链路，报告中必须注明。

## 运行数字人完整链路延迟

该测试使用 `app-v2` 的真实 WebSocket 链路，必须同时启动 `guide-pwa/backend`
和 `app-v2`：

```powershell
app-v2\.venv\Scripts\python.exe app-v2\scripts\run_avatar_latency.py `
  --audio .\logs\demo\asr_test_16k.wav `
  --runs 30 --warmup 1 --delay 1.5 --retries 4 --retry-base 10 `
  --target-ms 5000 --save-first-audio `
  --output guide-pwa\eval\reports\avatar-latency-real.json
```

计时从发送第一个 WAV 分片开始，到收到第一个合法 RIFF/WAVE 音频载荷结束，
覆盖 `mic-audio-data -> omni_asr -> 文本回答 -> Edge TTS -> WebSocket audio`。
脚本会同时记录“从 `mic-audio-end` 起算”的耗时，并保存首个音频样本
`avatar-first-audio.wav` 供试听验证。

本轮 30/30 成功，P50 5183.3 ms、P95 6237.3 ms、最大 6433.0 ms，未达到 5 秒。
阶段拆分显示 ASR 约 1.9 秒、LLM 首句约 0.9 秒、Edge TTS 首段约 2.2 秒。
不要把知识代理的 2884.8 ms 当作数字人页面的延迟。

## DashScope 限流与复现

首次完整评测在第 55 题附近收到 `HTTP 429 insufficient_quota`。随后用最小文本请求
确认 Key 和账户可用，单个请求返回 200；问题定位为连续请求触发的额度/速率限制，
不是 Key 失效，也没有替换主模型。

- `--delay` 控制请求间隔：100 题评测默认 2 秒，延迟测试默认 1.5 秒；
- `--retries` 和 `--retry-base` 对 429、500、502、503、504 做指数退避重试；
- 最终 100 题和 30 次延迟测试均未再被 429 中断；
- 首次受限时的 71% 记录保留在 `reports/eval-real-quota-limited.json`，不作为最终成绩。
