# 灵山胜境 Qwen3-Omni 问答与首音频延迟实测报告

> 实测日期：2026-11-19
>
> 实测环境：本地 Windows，`guide-pwa/backend`，SQLite 本地知识库
>
> 主模型：`qwen3.5-omni-flash`

## 1. 结论

| 指标 | 实测结果 | 目标 | 结论 |
|---|---:|---:|---|
| 100 题事实问答准确率 | **97 / 100（97%）** | ≥ 90% | 达标 |
| 文本问答 P50 | 1084.0 ms | - | - |
| 文本问答 P95 | 1382.7 ms | - | - |
| 首音频延迟 P50（30 次） | 2632.5 ms | - | - |
| 首音频延迟 P95（30 次） | **2884.8 ms** | < 5000 ms | 达标 |
| 首音频延迟最大值 | 2993.9 ms | - | - |
| 语音请求成功数 | 30 / 30 | 30 / 30 | 全部成功 |

本轮结果使用真实 DashScope 在线调用，不是本地模板回退结果。

## 2. 评测方法

- 题目：`guide-pwa/eval/questions.jsonl`，共 100 题。
- 文本链路：逐题调用 `POST /api/chat`。
- 语音链路：使用 `logs/demo/asr_test_16k.wav`（16 kHz、单声道、2.54 秒）
  调用 `POST /api/chat/audio/stream`，计时到收到第一个 `audio.chunk`。
- 知识库：SQLite 中 2 份灵山资料、28 个文档分块、4 条演示 FAQ；Dify 未配置。
- 判定方式：按 `expected_groups` 做关键事实字符串命中，并对“㎡ / 平方米”“万”等
  常见单位写法做归一化；不替代人工对自然度、讲解质量和情感表达的评审。

## 3. 100 题分类结果

| 分类 | 正确 / 总数 | 准确率 |
|---|---:|---:|
| 历史文化 | 17 / 17 | 100% |
| 数字事实 | 50 / 51 | 98.04% |
| 景点事实 | 10 / 10 | 100% |
| 游览建议 | 1 / 1 | 100% |
| 运营信息 | 19 / 21 | 90.48% |
| **合计** | **97 / 100** | **97%** |

## 4. 未通过题目分析

| 题号 | 问题 | 实测回答摘要 | 原因 |
|---|---|---|---|
| q002 | 大佛总高度是多少呀 | 回答 101.5 米，并说明佛体 79 米、莲花瓣 9 米 | 问题中的“总高度”存在歧义：资料中通高 88 米、含台基总高 101.5 米；本题按 88 米判定 |
| q073 | 哪些人可以免票游览灵山胜境？ | 回答未找到免票政策，建议咨询工作人员 | 本地检索未召回到免票条件，属于知识覆盖/召回缺口 |
| q074 | 拈花湾禅意小镇正常开放时间是什么？ | 回答 9:00–17:00 | 错把灵山胜境开放时间用于拈花湾，漏掉 21:30 闭园信息 |

这 3 题没有用 429 或 502 错误掩盖，均为真实回答内容问题。

## 5. DashScope 账户与限流处理

首次完整评测在第 55 题附近收到 DashScope `HTTP 429 insufficient_quota`。
随后直接探测确认 Key 和账户可用，单个请求返回 200；判定为连续请求触发的
额度/速率限制，而不是 Key 失效。

评测脚本已增加：

- `--delay`：题目之间默认等待 2 秒，语音延迟测试默认等待 1.5 秒；
- `--retries` / `--retry-base`：对 429、500、502、503、504 做指数退避重试。

最终 100 题评测和 30 次延迟测试均未再出现 429 中断。首次受限的 71% 报告保留在
`eval-real-quota-limited.json`，仅作为问题定位记录，不作为最终成绩。

另外测试过 `qwen3.8-omni-flash`：文本请求可用，但该模型拒绝
`modalities: ["text", "audio"]`，不支持当前语音播报链路，因此主链路仍使用
`qwen3.5-omni-flash`。

## 6. 报告文件

- `eval-real.json`：最终 100 题评测明细。
- `latency-real.json`：最终 30 次首音频延迟明细。
- `eval-smoke.json`、`latency-smoke.json`：冒烟测试记录。
- `eval-real-95pct-before-normalize.json`、`eval-real-quota-limited.json`：
  评测口径修正前和首次限流时的历史记录。

## 7. 复现命令

```powershell
# 100 题事实评测
.\guide-pwa\backend\.venv\Scripts\python.exe .\guide-pwa\eval\run_eval.py `
  --base-url http://127.0.0.1:8000 `
  --output .\guide-pwa\eval\reports\eval-real.json `
  --delay 2 --retries 4

# 30 次首音频延迟
.\guide-pwa\backend\.venv\Scripts\python.exe .\guide-pwa\eval\run_latency.py `
  --base-url http://127.0.0.1:8000 `
  --audio .\logs\demo\asr_test_16k.wav `
  --runs 30 `
  --output .\guide-pwa\eval\reports\latency-real.json `
  --delay 1.5 --retries 4
```
