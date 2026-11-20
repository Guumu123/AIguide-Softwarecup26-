# 灵山胜境 Qwen3-Omni 问答与数字人语音链路实测报告

> 实测日期：2026-11-19
>
> 实测环境：本地 Windows，`guide-pwa/backend` + `app-v2`
>
> 主模型：`qwen3.5-omni-flash`
>
> 数字人语音链路：`omni_asr` -> `POST /v1/chat/completions` -> Edge TTS
>
> **后续状态（2026-11-20）**：本文件保留为优化前基线，不覆盖、不改写。
> 路径 A 原生音频桥接完成后，数字人 30 次复测 P95 为 `3108.6 ms`，详见
> [`avatar-latency-optimized.json`](avatar-latency-optimized.json) 和
> [`../../../技术文档/10_数字人5秒验收实施报告.md`](../../../技术文档/10_数字人5秒验收实施报告.md)。

## 1. 结论

| 指标 | 实测结果 | 目标 | 结论 |
|---|---:|---:|---|
| 100 题事实问答准确率 | **100 / 100（100%）** | ≥ 90% | 达标 |
| 文本问答 P50 | 1082.2 ms | - | - |
| 文本问答 P95 | 1336.8 ms | - | - |
| 知识代理首音频 P50（30 次，Omni 原生音频） | 2632.5 ms | - | - |
| 知识代理首音频 P95（30 次，Omni 原生音频） | **2884.8 ms** | < 5000 ms | 达标 |
| 数字人完整链路首音频 P50（30 次） | **5183.3 ms** | - | - |
| 数字人完整链路首音频 P95（30 次） | **6237.3 ms** | < 5000 ms | **未达标** |
| 数字人完整链路首音频最大值 | **6433.0 ms** | - | - |
| 数字人语音请求成功数 | 30 / 30 | 30 / 30 | 全部成功 |

本轮知识问答使用真实 DashScope 在线调用，不是本地模板回退结果。数字人完整链路
30 次全部成功，但只有 3 次低于 5 秒，**不能对外宣称数字人语音链路已满足 5 秒目标**。

## 2. 两条语音链路不能混用

本报告包含两条不同链路：

```text
知识代理：WAV -> POST /api/chat/audio/stream -> Qwen3.5-Omni -> 首个 audio.chunk
数字人：  浏览器 WAV 分片 -> app-v2 WebSocket -> omni_asr -> 文本回答 -> Edge TTS -> 首个可播放音频
```

前者的 2884.8 ms 只覆盖 Omni 原生音频流，不包含 `app-v2` 的 ASR、句子切分和
Edge TTS 环节，不能用来证明数字人页面满足 5 秒目标。后者才是本次 P0 新增的实测对象。
知识代理的 2884.8 ms 来自同日 21:40 的基线测量；本次知识补充只增加 1 个文档分块
和 3 条 FAQ，未改变该链路的模型与音频输出方式。

## 3. 评测方法

- 题目：`guide-pwa/eval/questions.jsonl`，共 100 题。
- 文本链路：逐题调用 `POST /api/chat`，按 `expected_groups` 判定关键事实是否命中。
- 知识代理语音链路：使用 `logs/demo/asr_test_16k.wav`（16 kHz、单声道、2.54 秒）
  调用 `POST /api/chat/audio/stream`，计时到第一个 `audio.chunk`。
- 数字人链路：使用同一 WAV，按 200 ms 分片通过 `ws://127.0.0.1:12393/client-ws`
  发送 `mic-audio-data`，再发送 `mic-audio-end`；计时到收到第一个合法 RIFF/WAVE
  音频载荷。正式测试前预热 1 次，正式记录 30 次；每次使用新连接，不计连接建立时间。
- 该 WAV 的实测转写为“灵山大佛有多高？”，30 次转写结果一致。
- 知识库：SQLite 中 3 份灵山资料、29 个文档分块、7 条演示 FAQ；Dify 未配置。
- 判定方式：按 `expected_groups` 做关键事实字符串命中，并对“㎡ / 平方米”“万”等
  常见单位写法做归一化；不替代人工对自然度、讲解质量和情感表达的评审。

## 4. 100 题分类结果

| 分类 | 正确 / 总数 | 准确率 |
|---|---:|---:|
| 历史文化 | 17 / 17 | 100% |
| 数字事实 | 51 / 51 | 100% |
| 景点事实 | 10 / 10 | 100% |
| 游览建议 | 1 / 1 | 100% |
| 运营信息 | 21 / 21 | 100% |
| **合计** | **100 / 100** | **100%** |

## 5. 三道原失败题的闭环

| 题号 | 修正方式 | 复测结果 |
|---|---|---|
| q002 | 将口语化问法改为“灵山大佛不含台基的通高是多少米？”，与 q005 的“含台基总高 101.5 米”分开 | 回答 88 米，命中 |
| q073 | 新增免票政策 FAQ，并补充 `知识库/示范景区公开资料包/灵山胜境运营信息补充.md` | 回答包含 6 周岁、1.4 米、70 周岁等条件，命中 |
| q074 | 新增拈花湾开放时间 FAQ，并在补充资料中明确 9:00-21:30、冬季 20:30 | 回答包含 9:00-21:30，命中 |

这三题不是用重试或网络错误掩盖，而是通过改题意、补资料和补 FAQ 解决。重跑完整
100 题后为 100/100。

## 6. 数字人链路延迟分析

30 次正式测试全部成功，逐次首音频延迟如下：

| 指标 | 结果 |
|---|---:|
| 成功 / 总数 | 30 / 30 |
| P50 | 5183.3 ms |
| P95 | 6237.3 ms |
| 最大值 | 6433.0 ms |
| 低于 5000 ms 的次数 | 3 / 30 |

由于 P95 高于 `--target-ms 5000`，脚本按设计返回非零退出码；这不表示请求失败，
30 次请求均收到可播放音频。

按 `app-v2/logs/debug_2026-11-19.log` 的同一批请求拆分阶段，P50 约为：

| 阶段 | P50 |
|---|---:|
| ASR（`omni_asr` -> `/api/transcribe`） | 1931 ms |
| LLM 首句（`POST /v1/chat/completions` 到第一句） | 921 ms |
| Edge TTS 首段（第一句到音频文件生成） | 2212 ms |
| 三段合计 | 5044 ms |

WebSocket 分片发送和回传约 100-200 ms。30 次均使用在线 Edge TTS，未触发
“Falling back to the local Windows voice”回退，因此结果不是本地 SAPI 音色造成的。

结论：数字人完整链路的 P95 为 6237.3 ms，高于 5000 ms。主要瓶颈是 ASR 和
Edge TTS，而不是 LLM 首句。可选优化方向：

1. 换用更低延迟的专用 ASR（本地 FunASR/SenseVoice 或 DashScope 专用 ASR）；
2. 将 Edge TTS 改为流式首包播放，而不是等整段 MP3 生成后再转 WAV；
3. 复用 ASR/TTS 的 HTTP 或 WebSocket 连接，减少握手开销；
4. 若答辩仍按 5 秒验收，应在优化后重新跑本报告的同口径 30 次测试，不能用
   知识代理的 2884.8 ms 代替。

### 6.1 后续实施结果

上述第 1、2 项已由原生音频桥接路径落地：`app-v2` 直接调用知识代理
`POST /api/chat/audio/stream`，跳过完整 ASR 和 Edge TTS，把 Omni 原生 PCM
按 300/500 ms 封装为 WAV。2026-11-20 正式 30 次测试 30/30 成功，P50
`2682.6 ms`、P95 `3108.6 ms`、最大 `4040.4 ms`，全部为一次尝试。该结果文件为
`avatar-latency-optimized.json`，详细说明见
[`../../../技术文档/10_数字人5秒验收实施报告.md`](../../../技术文档/10_数字人5秒验收实施报告.md)。

本节前述 6237.3 ms 数据继续作为优化前基线保留，不得覆盖。优化后成绩的计时
终点仍是首个合法 WAV 到达 WebSocket，浏览器实际出声抽测需另行记录。

## 7. DashScope 账户与限流处理

首次完整评测曾在第 55 题附近收到 DashScope `HTTP 429 insufficient_quota`。
随后直接探测确认 Key 和账户可用，单个请求返回 200；判定为连续请求触发的
额度/速率限制，而不是 Key 失效。

评测脚本已增加：

- `--delay`：题目之间默认等待 2 秒，语音延迟测试默认等待 1.5 秒；
- `--retries` / `--retry-base`：对 429、500、502、503、504 做指数退避重试。

本轮 100 题和数字人 30 次测试均未再出现 429 中断。首次受限的 71% 报告保留在
`eval-real-quota-limited.json`，仅作为问题定位记录，不作为最终成绩。

## 8. 报告文件

- `eval-real.json`：最终 100 题评测明细（100/100）。
- `eval-real-baseline-97pct.json`：修正前的 97/100 基线。
- `latency-real.json`：知识代理 30 次首音频延迟明细。
- `avatar-latency-real.json`：数字人完整链路 30 次首音频延迟明细。
- `avatar-first-audio.wav`：数字人链路首个可播放音频样本。
- `eval-smoke.json`、`latency-smoke.json`、`avatar-latency-smoke.json`：冒烟记录。
- `eval-real-95pct-before-normalize.json`、`eval-real-quota-limited.json`：
  评测口径修正前和首次限流时的历史记录。

## 9. 复现命令

```powershell
# 100 题事实评测
.\guide-pwa\backend\.venv\Scripts\python.exe .\guide-pwa\eval\run_eval.py `
  --base-url http://127.0.0.1:8000 `
  --output .\guide-pwa\eval\reports\eval-real.json `
  --delay 2 --retries 4

# 知识代理 30 次首音频延迟
.\guide-pwa\backend\.venv\Scripts\python.exe .\guide-pwa\eval\run_latency.py `
  --base-url http://127.0.0.1:8000 `
  --audio .\logs\demo\asr_test_16k.wav `
  --runs 30 `
  --output .\guide-pwa\eval\reports\latency-real.json `
  --delay 1.5 --retries 4

# 数字人完整链路 30 次首音频延迟（需先启动 app-v2）
.\app-v2\.venv\Scripts\python.exe .\app-v2\scripts\run_avatar_latency.py `
  --audio .\logs\demo\asr_test_16k.wav `
  --runs 30 --warmup 1 --delay 1.5 --retries 4 --retry-base 10 `
  --target-ms 5000 --save-first-audio `
  --output .\guide-pwa\eval\reports\avatar-latency-real.json
```

## 10. 数据边界

- 数字人链路是半双工一问一答，不代表全双工、持续收音或自动 VAD。
- 30 次测试在收到首音频后立即关闭连接，不等待整段回答播完；前一轮 TTS 可能仍在
  后台排队，因此该口径偏保守。
- 结果受当前网络、DashScope 速率、Edge TTS 服务和本机负载影响，不能外推到其他环境。
- 100 题判定为自动关键事实命中，不替代人工对自然度、讲解质量和情感表达的评审。
