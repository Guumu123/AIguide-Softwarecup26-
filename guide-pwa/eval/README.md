# 评测与延迟报告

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

先配置 `DASHSCOPE_API_KEY`、Dify 并启动后端，然后把知识文档上传到管理端知识库。

```powershell
guide-pwa\backend\.venv\Scripts\python.exe guide-pwa\eval\run_eval.py `
  --base-url http://127.0.0.1:8000 `
  --output guide-pwa\eval\reports\eval-real.json
```

脚本逐题调用 `POST /api/chat`，按 `expected_groups` 做关键事实命中判定，并输出：

- 总体准确率；
- 各分类准确率；
- 每题回答、引用、耗时和失败原因；
- 文本问答 P50/P95 延迟。

只有 `accuracy >= 0.90` 时退出码为 0。该判定是自动事实命中，不替代专家组对自然度、讲解质量和情感表达的评审。

## 运行首音频延迟

准备一段 16 kHz 单声道 WAV 游客提问，然后执行 30 次：

```powershell
guide-pwa\backend\.venv\Scripts\python.exe guide-pwa\eval\run_latency.py `
  --base-url http://127.0.0.1:8000 `
  --audio .\question.wav `
  --runs 30 `
  --output guide-pwa\eval\reports\latency-real.json
```

计时从发起流式语音请求开始，到收到第一个 `audio.chunk` 结束，覆盖转写、检索和模型首段音频生成。默认要求 P95 小于 5000 ms。

不要在正式报告中混用 `--text` 冒烟结果和真实转写结果。`--text` 只用于在转写服务异常时定位链路，报告中必须注明。
