# 02 语音交互与Live2D专项设计 v5.0

> **v5.0 范围降级（2026-11-19）**
>
> 本期语音交互按 **半双工** 交付：用户手动开始/结束录音，整段音频先转写，再生成回答并播报；播报期间可手动停止/打断。
> **不实现持续收音、自动 VAD 和自动语音插话；“全双工”不作为本期目标、验收项或宣传口径。**
> 本文涉及的持续 PCM、自动 VAD、AEC、WebRTC 和 barge-in 细节只作为后续可选演进参考，不代表当前实现。

> **v5.0 架构覆盖（2026-11-18）**
>
> 本文的 Flutter、Android Native、`AudioRecord`/`AudioTrack` 与 Cubism Native 章节只保留为移动端后续演进参考，不再是本期实现基线。当前采用 **Open-LLM-VTuber Web 前端 + Web Audio 半双工录音 + Live2D**，见 [`scenic-guide/`](../scenic-guide/README.md) 与 [`00_cleanroom_architecture.md`](../scenic-guide/docs/00_cleanroom_architecture.md)。

> 目标：把现有“文档型 RAG + 半双工录音上传 + 文档中的 Live2D”改造成可演示、可验收的“主流向量化知识库 + 可手动打断的半双工语音问答 + 端侧 Live2D 数字人”。
>
> 约束：Excel 只是原始数据格式；知识库优先使用 Dify/RAGFlow 等主流向量化平台；数字人使用 Live2D；用户可在数字人播报时手动停止并重新提问。
>
> 硬件假设：32 GB 内存 + RTX 4060 Laptop 8 GB 显存；硬件不同只调整本地模型档位。
>
> **2026-11-18 修订**：知识库部分以 `01_目标架构与开源技术栈选型.md` 为准。Excel 仅作为原始数据格式，优先接入 Dify/RAGFlow 等主流向量化知识库；本文第 3.5–3.7 节的自建 `kb_release`/`kb_item` 发布系统降级为“平台能力不足时”的可选方案。
>
> **实现方式**：本文保留语音交互、Live2D、接口和验收细节，不作为“从零搭建”的计划；实际落地优先复用 Open-LLM-VTuber、Qwen3-Omni、Dify、FunASR、CosyVoice2 等开源项目或 API，项目组合与选型见 [`01_目标架构与开源技术栈选型.md`](01_目标架构与开源技术栈选型.md)。
>
> **v4.2 范围确认（2026-11-18）**：
> - 核心多模态模型明确为 **Qwen3-Omni**，负责音频理解与对话决策；当前语音播报用 Edge TTS，原生语音输出作为后续可选；FunASR + Qwen3 文本 + CosyVoice2 级联作为降级。
> - 数字人本期只使用**开源 Live2D 皮套**，不做服装/换装系统。
> - 本期**不做 GPS/室内定位**。
> - 管理后台页面、接口、数据表和统计口径见 [`04_管理后台详细设计.md`](04_管理后台详细设计.md)。
>
> **v4.3 修订（2026-11-18）**：
> - 游客端 `/avatar/config` 改为只读，形象写入统一走管理端接口。
> - 明确现有 `conversations` 需迁移为 `conversation_session` / `conversation_turn`，便于按轮次记录；不再在单表上叠加复杂语音状态字段。
> - 验收补充连续对话稳定性、断线重连和异常提示。

---

## 0. 结论先行

| 决策 | 结论 | 理由 |
|---|---|---|
| Excel 如何进入知识库 | Excel 只是原始格式，优先上传 Dify/RAGFlow 完成解析、分块和向量化 | 保留运营表格工作流，不把精力花在自建知识库基础设施 |
| 是否继续用 ChromaDB + LangChain | 不继续用 | 知识规模小，独立向量库和框架抽象增加部署与排障成本 |
| 语音交互怎么做 | **Qwen3-Omni 半双工语音问答 + 手动停止/打断** | 先保证稳定演示；全双工难度高，不作为本期目标 |
| 语音链路 | 手动录音 → WAV → Qwen3-Omni 转写/回答 → 生成后播报；播报时可手动停止 | 半双工链路简单可控，避免自动 VAD 误触发和回声问题 |
| Live2D 放在哪里 | 渲染、音频播放和口型驱动全部放在浏览器，沿用 Open-LLM-VTuber Web 前端的 Live2D 实现 | 桌面浏览器直接演示，不依赖 Flutter 桥接 |
| 口型怎么驱动 | 优先 viseme/音素时间戳；无时间戳时退回音频包络特征 | 音量只能让嘴“动”，viseme 才能让嘴“像在说话” |
| 模型接入 | **Qwen3-Omni 为主**，Qwen3 文本 + FunASR + CosyVoice2 为降级 | DashScope OpenAI 兼容 Chat Completions；音频输入用 `input_audio`，输出按可播放音频适配 |
| 数字人形象 | **只用开源 Live2D 皮套** | 课设不投入服装建模；管理端只配置皮套、音色、讲解风格 |
| 是否必须 GPU 云 | 不需要 | 8 GB 显存可跑 8B 级量化模型；实时性优先时用云端 API |

一句话方案：

> Excel/DOCX 上传到 Dify/RAGFlow，FastAPI 做会话编排，浏览器完成录音、音频播放和 Live2D 渲染，Qwen3-Omni 提供多模态核心能力。

---

## 1. 现状审计

### 1.1 可以保留

- Open-LLM-VTuber Web 游客端、Vue 3 管理端、FastAPI 后端骨架。
- PostgreSQL、Redis、Alembic、Docker 的基础选型。
- 管理端的知识库、数字人、报告、大屏页面入口。
- Live2D 参数体系与情感表情方向。

### 1.2 必须改

| 现状 | 位置 | 问题 | 处理 |
|---|---|---|---|
| 语音录完整段再上传 | `backend/app/api/voice.py` | 与本期半双工方案一致；不追求边说边识别 | 保留分段录音，补手动停止、超时和错误提示；持续音频流不作为本期目标 |
| `speech_to_text` + 长按说话 | 旧 Flutter 工程 | 已不在本期实现基线 | 当前使用 Web 前端麦克风 + WAV 转写；不要求端侧 VAD |
| 先等完整回答再按 3 字切片 | `backend/app/api/chat.py` | 旧实现为假流式 | 当前允许生成后播报；真实 token 流只作为体验优化，不是验收项 |
| RAG 是关键词查内置列表 | `backend/app/services/ai_services.py` | 与真实知识库无关，无法召回/引用 | 接入 Dify/RAGFlow 检索 |
| RAG 服务是占位 | `AI/src/services/rag_service.py` | Embedder、Chroma 都是 Mock | 删除占位链路，统一到后端知识库服务 |
| Excel 只导入行为数据 | `backend/scripts/import_data.py` | 没有知识库上传与索引 | 管理端上传到 Dify/RAGFlow |
| Live2D 尚未落地 | 现有 Flutter 工程 | 没有真实 PlatformView、音频引擎和口型代码 | 新增 Native 渲染与音频引擎 |
| 纯文本 Qwen2.5 冒充多模态 | `backend/app/services/ai_services.py` | 无法支撑端到端语音，也不满足赛题多模态模型要求 | 核心改为 **Qwen3-Omni**，级联链路只作降级 |

---

## 2. 目标架构（历史演进参考）

> 当前实际交付见第 4.2 节：浏览器半双工录音 + WAV 转写 + 文本问答 + TTS 播报。下面的 Flutter/Android、持续 PCM、VAD、AEC 图仅用于说明“如果以后升级全双工需要哪些组件”，不代表当前实现或本期验收基线。

```text
Flutter 游客端
  ├─ 对话/路线/设置 UI
  ├─ SessionClient：WebSocket 或 WebRTC 控制通道
  └─ Android Native
      ├─ AudioRecord：16 kHz / 16 bit / 单声道 PCM
      ├─ AudioTrack：低延迟播放下行 PCM/Opus
      ├─ AEC/NS/AGC：回声消除、降噪、自动增益
      ├─ VAD：快速检测“用户开始说话”
      └─ Live2D：Cubism SDK + 口型/表情/Idle/物理
                 │ 二进制音频 + JSON 事件
FastAPI 会话与知识网关
  ├─ Session / TurnManager：会话、轮次、手动停止/取消
  ├─ Multimodal Core：Qwen3-Omni（音频理解 + 对话 + 语音生成）
  ├─ Fallback：FunASR + Qwen3 文本 + CosyVoice2
  ├─ Agent Orchestrator
  │   ├─ 意图路由：事实问答 / FAQ / 路线 / 闲聊 / 兜底
  │   ├─ 工具：实体链接、字段查询、知识检索、路线规划
  │   └─ LLM Gateway：Qwen3-Omni / Qwen3 文本，本地/云端可切
  └─ Viseme / Emotion：与音频分片对齐
                 │
Dify / RAGFlow + PostgreSQL + Redis
  ├─ Excel/DOCX/CSV 上传 → 分块 → Embedding → 向量检索
  ├─ 会话、情感、路线、形象配置、报告
  └─ 检索引用与业务元数据
```

关键原则：

1. Excel 只是入口格式，不是运行时直接读取的文件。
2. 本期语音走短音频 HTTP 上传；只有后续做持续双工时才需要 WebSocket/WebRTC。
3. Live2D 不要服务端渲染。
4. 模型不要写死在业务代码里。

---

## 3. 知识库（Excel 作为入口格式）

> 本节保留“自建行级知识库”的详细方案，但它只在 Dify/RAGFlow 无法满足格式解析、过滤或引用要求时使用。默认实施路径见 `01_目标架构与开源技术栈选型.md`：Excel/CSV 直接上传平台，由平台完成分块、Embedding 和向量检索。

### 3.1 总体流程

```text
Excel 工作簿
  → 原始行快照 staging
  → 字段校验与标准化
  → 行级知识卡片
  → 结构化字段 + 检索文本 + 向量
  → 发布版本 release
  → 线上只读当前发布版本
```

这样能做到：

- 同一份表重复上传不产生重复数据；
- 只重新嵌入发生变化的行；
- 发布前能看到差异和错误；
- 出问题可回滚；
- 每条回答可追溯到工作表、行号和 `record_id`。

### 3.2 推荐工作簿结构

| Sheet | 用途 | 关键列 |
|---|---|---|
| `景点` | 景点事实、介绍、讲解素材 | `record_id`, `name`, `aliases`, `category`, `location`, `facts`, `summary`, `detail`, `highlights`, `performance`, `tags` |
| `FAQ` | 高频问题与标准答案 | `faq_id`, `question`, `answer`, `aliases`, `attraction_id`, `category`, `priority` |
| `讲解词` | 不同人群/风格的讲解稿 | `script_id`, `attraction_id`, `style`, `audience`, `content`, `tags` |
| `路线规则` | 兴趣与景点组合规则 | `rule_id`, `interest`, `attraction_ids`, `duration`, `notes` |
| `字典` | 别名、单位、分类映射 | `dict_type`, `key`, `value`, `remark` |

如果现有表不方便拆 Sheet，最小可用结构：

| 列 | 必填 | 说明 |
|---|---|---|
| `id` | 是 | 全局唯一，如 `LS-ATTR-006` |
| `type` | 是 | `attraction` / `faq` / `script` / `route_rule` |
| `name` | 是 | 景点名、问题主题或规则名 |
| `aliases` | 否 | 别名，多个用 `|` 分隔 |
| `content` | 是 | 该行最重要的文本内容 |
| `facts` | 否 | `key:value` 或 JSON，如 `{"height":"88米"}` |
| `metadata` | 否 | 景区、分类、标签、来源、版本 |
| `enabled` | 是 | `true/false`，用于下架而不是删除 |

高度、票价、开放时间、表演场次等高频事实，尽量放独立字段或 `facts` 键值，不要只埋在长文本里。事实问答的准确率主要靠字段直查，不靠向量相似度。

### 3.3 行级知识卡片

不要把整张表拼成一个大字符串。每一行编译成一个知识卡片：

```json
{
  "record_id": "LS-ATTR-006",
  "record_type": "attraction",
  "name": "九龙灌浴",
  "aliases": ["九龙灌浴", "九龙吐水"],
  "scenic_area": "灵山胜境",
  "category": "动态景观",
  "search_text": "九龙灌浴；动态景观；灵山胜境；表演时间；佛祖诞生",
  "facts": {
    "performance_times": ["10:00", "11:30", "13:00", "14:45", "16:40"],
    "duration_minutes": 20
  },
  "content": "九龙灌浴是灵山胜境的标志性动态景观……",
  "source": {"file": "灵山胜境知识库.xlsx", "sheet": "景点", "row": 7}
}
```

`search_text` 只用于召回；回答时使用结构化 `facts` 和 `content`，避免表头、空列、备注混进上下文。

### 3.4 解析与校验

建议用 `openpyxl` 读原始单元格，`pandas` 只做批量分析：

- 合并单元格按业务规则向下填充；
- 公式优先读缓存值，读不到标记“未计算”；
- 隐藏 Sheet 默认不导入，管理端明确提示；
- 统一全角/半角、空白、换行、单位；
- 日期、数字、价格保留原始值和标准化值；
- 识别空行、重复 `record_id`、重复别名、断开的 `attraction_id`；
- 长文本按段落/标题切分，保留 `parent_id`，不要从句子中间硬切。

发布阻断项：必填为空、ID 重复、别名冲突、FAQ 引用不存在、价格/时间/高度无法解析、表头缺失。

### 3.5 存储模型

```sql
CREATE TABLE kb_release (
    id              BIGSERIAL PRIMARY KEY,
    scenic_area     VARCHAR(64) NOT NULL,
    source_file     VARCHAR(255) NOT NULL,
    file_hash       CHAR(64) NOT NULL,
    status          VARCHAR(16) NOT NULL,
    published_at    TIMESTAMPTZ,
    created_at      TIMESTAMPTZ DEFAULT NOW()
);

CREATE TABLE kb_item (
    id              BIGSERIAL PRIMARY KEY,
    release_id      BIGINT NOT NULL REFERENCES kb_release(id),
    record_id       VARCHAR(64) NOT NULL,
    record_type     VARCHAR(24) NOT NULL,
    name            VARCHAR(200) NOT NULL,
    aliases         TEXT[],
    scenic_area     VARCHAR(64),
    category        VARCHAR(64),
    search_text     TEXT NOT NULL,
    content         TEXT,
    facts           JSONB DEFAULT '{}'::jsonb,
    metadata        JSONB DEFAULT '{}'::jsonb,
    source_sheet    VARCHAR(64),
    source_row      INTEGER,
    row_hash        CHAR(64) NOT NULL,
    embedding       VECTOR(1024),
    search_tsv      TSVECTOR,
    enabled         BOOLEAN DEFAULT TRUE,
    UNIQUE (release_id, record_id)
);

CREATE INDEX kb_item_embedding_idx
    ON kb_item USING hnsw (embedding vector_cosine_ops);

CREATE INDEX kb_item_search_tsv_idx
    ON kb_item USING gin (search_tsv);
```

说明：

- `embedding` 维度按最终嵌入模型决定；BGE-M3、Qwen3-Embedding-0.6B 通常为 1024 维。
- 中文全文检索可装 `pg_jieba`/`zhparser`；不允许扩展时用“别名精确匹配 + trigram + 向量召回”兜底。
- 线上只查最新 `published` release；staging 用于预览和对比。

### 3.6 混合检索

```text
1. 实体链接：景点名/别名/record_id
2. 精确字段：票价、开放时间、高度、表演场次
3. FAQ：标准问法精确/高相似匹配
4. 关键词/全文：别名、分类、标签、trigram
5. 向量召回：语义补充
6. 重排：reranker 或规则分
7. 上下文组装：只放 Top 3–5 条知识卡片
```

| 问题类型 | 首选路径 | 是否调用 LLM |
|---|---|---|
| 大佛多高/门票多少/几点表演 | 实体链接 + `facts` 直查 + 模板回答 | 可选，仅润色 |
| 九龙灌浴有什么故事 | 实体链接 + `content` + 向量补充 | 是 |
| 附近有什么吃的 | FAQ + 分类过滤 + 向量召回 | 是 |
| 我带孩子怎么玩 | 路线工具 + 标签 + 规则 | 是，路线由工具返回结构化结果 |
| 知识库没有 | 明确“暂无资料”，引导人工服务 | 否 |

准确率策略：数字题不要交给模型自由生成。先查出 `height=88米`，再让模型组织语言；回答必须带 `record_id`，前端可展示来源。

### 3.7 生命周期

管理后台四个动作：

1. 上传/替换 Excel：计算文件哈希，创建 staging release。
2. 预览与校验：显示新增、修改、删除、错误行。
3. 发布：只对 `row_hash` 变化的行重新嵌入，切换 active release。
4. 回滚：把 active release 指回上一个已发布版本。

---

## 4. 语音交互（半双工）

> 本节是本期语音能力的验收口径。全双工只作为后续可选方向，不作为承诺。

### 4.1 本期范围

当前演示采用半双工语音问答：

- 用户手动点击麦克风开始收音；收音开启后由浏览器侧 Silero VAD 自动检测说话结束并提交本轮
  （具体行为与 §4.7 一致；此处「手动开始/结束」指收音开关，而非逐句手动提交）；
- 浏览器把这一段录音编码为 16 kHz、16-bit、单声道 WAV；
- 后端把整段音频提交给知识网关的 `/api/chat/audio/stream`，由网关依次完成转写、检索与生成
  （v5.0 基线为「先调 `/api/transcribe` 再走文本问答」，实际实现见 §4.7）；
- 回答文本按 SSE 流式返回，语音由同一次 Omni 调用生成后分片回传播放；
- 数字人播报时，用户可以点击停止/打断，客户端停止播放并开始新一轮录音。

本期明确不做：

- 麦克风持续收音；
- 数字人播报时自动检测插话并取消；
- 同一时刻双向音频流（真正的全双工）；
- 基于 AEC/WebRTC 的公网实时音频；
- 首音频 P50/P95 的硬性承诺。

> **2026-12-11 勘误**：原列表中的「自动 VAD 判定用户开口/结束」已不成立。当前实现由浏览器侧 Silero VAD
> 检测说话结束并自动提交本轮（见 §4.7）；**持续收音**与**播报中自动插话取消**仍然不做。

除已实现项外，这些能力实现难度高、现场回声和误触发风险大，收益不足以支撑本期课程设计目标。

### 4.2 当前链路

> 下图是 2026-11-19 v5.0 的原始设计口径。**实际实现已演进为浏览器 VAD 自动断句 + 单一 HTTP 流式接口**，
> 详见 §4.7「浏览器人声数据的流动路径与实测」。§4.2 保留作为设计基线对照。

```text
用户点击录音
  → 浏览器采集一段语音
  → 16 kHz / 16-bit / mono WAV
  → POST /api/transcribe（Qwen3-Omni；失败时本地回退）
  → 转写文本
  → Open-LLM-VTuber 文本会话 / FastAPI 知识代理
  → Agent：实体链接 + 知识检索 + 工具调用
  → 回答文本
  → Edge TTS（当前）/ Qwen3-Omni 语音（可选）
  → 浏览器播放
  → Live2D 用播放音频的能量/口型参数驱动
```

手动停止：

```text
用户点击停止/打断
  → 客户端立即停止当前播放
  → 可选发送 turn.cancel（reason=user_stop）
  → 服务端尽力取消当前生成/TTS
  → 用户重新点击录音，开始下一轮
```

“尽力取消”表示服务端不保证供应商已经计费的请求被追回；当前验收只看客户端停止播放和旧事件不再影响 UI。

### 4.3 会话与取消

当前使用 Open-LLM-VTuber 自带的 WebSocket 文本轮次；音频不通过该 WebSocket 传输，而是走 `/api/transcribe` 的 HTTP 上传。管理后台联调可使用以下简化事件：

| 事件 | 方向 | 作用 |
|---|---|---|
| `session.start` | 客户端 → 服务端 | 建立会话，携带用户/景区/形象配置 |
| `user.text` | 客户端 → 服务端 | 用户问题文本（可由语音转写得到） |
| `turn.cancel` | 客户端 → 服务端 | 用户手动停止/打断，`reason=user_stop` |
| `session.ready` | 服务端 → 客户端 | 会话就绪 |
| `turn.started` | 服务端 → 客户端 | 开始处理当前轮 |
| `assistant.text.delta` | 服务端 → 客户端 | 文本增量 |
| `turn.done` | 服务端 → 客户端 | 当前轮完成 |
| `turn.cancelled` | 服务端 → 客户端 | 当前轮已取消 |
| `error` | 服务端 → 客户端 | 可恢复错误与降级提示 |

所有轮次级事件必须带 `session_id`、`turn_id` 和单调递增的 `seq`。客户端只更新当前 `turn_id` 的消息，旧轮事件不得进入播放队列。

`vad.*`、`audio.chunk`、`assistant.audio.chunk` 等持续音频事件不在本期实现范围；如后续尝试全双工，再单独立项设计。

### 4.4 手动打断与旧轮隔离

```text
用户点击停止/打断
  → 客户端停止播放并清空播放队列
  → 发送 turn.cancel（reason=user_stop）
  → 服务端取消当前 turn 的生成/TTS（尽力）
  → 旧 turn_id 的后续事件不再进入 UI
  → 新问题重新录音
```

约束：

- 取消必须幂等；
- 旧 `turn_id` 的文本/音频/表情不能影响新一轮；
- 客户端停止播放要立即生效，不要求固定毫秒指标；
- 服务端取消失败时向前端返回可提示错误，不静默吞掉。

### 4.5 回声与误触发

本期不持续收音，数字人播报时麦克风默认不采集，因此不把 AEC、自动插话抗误触发作为验收项。

如果后续尝试全双工，需要单独立项并解决：

- 外放回声消除（AEC/NS/AGC 或 WebRTC 音频处理链）；
- 自动 VAD 阈值与 backchannel 过滤；
- 供应商请求取消与计费；
- 旧轮音频/字幕/表情隔离。

在这些问题没有实测通过前，文档、演示和答辩都不使用“全双工”描述当前能力。

### 4.6 传输与延迟

| 场景 | 当前方案 | 说明 |
|---|---|---|
| 课堂/单机演示 | 浏览器录音 → HTTP WAV → `/api/transcribe`；文本走 WebSocket/HTTP | 简单、可排障、无持续连接音频 |
| 文本问答/后台 | 普通 HTTP / SSE | 与语音解耦 |
| 后续可选 | WebRTC/LiveKit 实时音频 | 全双工演进时再评估，不是本期目标 |

本期记录实测延迟用于说明体验，但不设 P50/P95 验收门槛：

- 录音结束 → 转写返回；
- 转写返回 → 回答首字/首段文本；
- TTS 开始 → 浏览器实际播放。

报告里应写“实测值”和测试条件；没有测试就不写指标。

### 4.7 浏览器人声数据的流动路径与实测

> 本节记录 2026-12-11 实测的当前实现：浏览器麦克风采集的人声从采集到落库的完整路径，
> 以及每一步的承载组件与实测数据。§4.2 是 v5.0 的设计基线，本节是实际落地口径，
> 两者在「谁负责断句」和「音频走几跳」上有实质差异。

#### 4.7.1 全链路

```text
① 采集    浏览器 12393   getUserMedia + AudioContext + AudioWorklet
                     浏览器侧 Silero VAD（silero_vad_v5.onnx）检测说话起止
                     按 4096 采样点分片，[-1,1] 浮点数组
                     WebSocket  ws://127.0.0.1:12393/client-ws
                       {type: mic-audio-data, audio: [...] }   逐片
                       {type: mic-audio-end, images: [...]}     结束（可带截图）
② 缓冲    数字人 12393   websocket_handler.py:_handle_audio_data
                     每片转 np.float32 追加进 received_data_buffers[client_uid]
                     仅驻留内存，不落盘
③ 封装    数字人 12393   guide_speech.py:stream_guide_audio
                     累积数组统一转 16 kHz / 16-bit / mono WAV
④ 转写    网关 8000      POST /api/chat/audio/stream（multipart: audio=question.wav）
                     chat.py:chat_audio_stream → omni.transcribe_audio(wav)
                     DashScope qwen3.5-omni-flash（OpenAI 兼容 chat/completions）
⑤ 检索    网关 8000      retrieve(question) → Dify 向量库（dataset a1516dbb…）
⑥ 生成    网关 8000      omni.stream_speech(question, 引用片段)
                     同一次调用同时产出文本增量 delta.text 与 24 kHz PCM delta.audio_pcm
⑦ 下发    网关 8000      SSE 事件流
                     transcript → retrieval → text.delta×N → audio.chunk×N → done
⑧ 回放    数字人 12393   guide_speech.py 解码 base64 PCM
                     重新按首批 300 ms / 后续每批 500 ms 封装成 WAV，base64 后经 WebSocket
                       {type: audio, audio: <WAV base64>, volumes: [...], display_text: {...}}
                     转写文本另以 user-input-transcription、累积答案以 full-text 推送，供字幕
⑨ 落库    网关 8000      store.record_turn() → SQLite guide.db 的 conversation_turn
                     问题、答案、引用 JSON、检索来源、模型、首音频/总耗时、打断标记
```

#### 4.7.2 数据最终去向

| 数据 | 去向 | 是否持久化 |
|---|---|---|
| 麦克风 PCM | 12393 进程内存缓冲 → WAV → HTTP 送 8000 | 否，用完即弃 |
| 转写文本 | `conversation_turn.user_text`；WebSocket 字幕 | 是（文本） |
| 回答文本 | `conversation_turn.answer_text`；WebSocket 字幕 | 是（文本） |
| 引用片段 | `conversation_turn.citations_json`；后台知识库与对话管理页 | 是（文本） |
| 检索来源/模型/延迟 | `retrieval_source`、`model`、`first_audio_ms`、`total_ms` | 是 |
| 合成音频 | 24 kHz PCM → WAV → WebSocket → 浏览器扬声器 | 否，不落盘 |

**人声录音本身既不入库也不落盘**，系统内只保留文本、引用与耗时指标；后台「对话管理」能看到语音轮次的
问题、回答、首音频延迟与打断标记，但看不到也存不下录音。

#### 4.7.3 实测结果

按前端真实协议（`mic-audio-data` → `mic-audio-end`）投喂真实人声样本
`scenic-guide/eval/p0_audio/q001.wav`（16 kHz 单声道），经数字人 WebSocket 走完整条链路。
复现命令：

```powershell
digital-human\.venv\Scripts\python.exe scenic-guide\eval\mic_e2e.py `
  --wav scenic-guide\eval\p0_audio\q001.wav --keep-open 3
```

实测输出：

```text
sent mic-audio-data chunks=26 pcm_bytes=82176 rate=16000 in 2783ms
recv user-input-transcription: 灵山大佛通高多少米？
recv full-text: 灵山大佛通高 88 米，其中佛体 79 米、莲花瓣 9 米。如果算上台基，总高度是 101.5 米。…
recv audio #1 b64len=19260 FIRST_AUDIO_AT=8571ms
RESULT transcript='灵山大佛通高多少米？' audio_chunks=1 first_audio_ms=8571
```

对应轮次在 `guide.db` 的 `conversation_turn` 落库结果：

```text
session_id=d044ae64-…  input_mode=voice
user_text=灵山大佛通高多少米？  answer=灵山大佛通高 88 米，其中佛体 79 米、莲花瓣 9 米。
retrieval_source=dify  first_audio_ms=5643  total_ms=7806  interrupted=0
```

| 观测项 | 实测值 | 说明 |
|---|---|---|
| 转写准确 | 「灵山大佛通高多少米？」 | 与样本原话一致 |
| 检索来源 | `dify` | 走真实向量库，非本地回退 |
| 网关侧首音频 | 5643 ms | `conversation_turn.first_audio_ms`，只统计网关从收音频到出音频 |
| 端到端首音频 | 8571 ms | 客户端观测值，含约 2783 ms 喂音频时间；用户说话时长本身即首音频延迟的一部分 |
| 落库完整性 | `input_mode=voice`、`interrupted=0`、含引用与耗时 | 客户端提前断开时置 `interrupted=1` |

上述延迟为单次实测值，同一命令复跑存在正常波动（复跑实测喂音频 2746 ms、首包 7744 ms，与上表同量级），
不作为 P50/P95 指标引用。首音频的正式验收口径与分布见 `09` 与 `10` 两份文档。

补充：截至 2026-12-12 快照，`conversation_turn` 现存 553 条 `text` 与 168 条 `voice` 轮次，
其中 152 条语音轮次带引用，说明语音链路是长期在用的既有路径，而非新搭通路。
（以上为快照时点数值，随演示使用持续增长；引用本节时须一并标注快照时点。）

两处首音频口径不同：网关 `first_audio_ms` 从收到整段 WAV 起算（5643 ms），客户端观测值从投喂第一片起算，
因此包含约 2783 ms 的说话时间（8571 ms）。答辩引用延迟时必须写明用哪个口径，两者不可直接比较。
首音频验收的正式口径与分布见 `09_数字人5秒延迟验收优化方案.md` 与 `10_数字人5秒验收实施报告.md`。

#### 4.7.4 两点实现差异

1. **断句责任在浏览器**。前端 bundle 只发 `mic-audio-data` / `mic-audio-end`，说话起止由浏览器侧 Silero VAD
   （`onSpeechStart` / `onSpeechRealStart` / `onSpeechEnd`）判定，`onSpeechEnd` 回调里调用 `sendAudioPartition`
   把整段音频发出；VAD 判定为误触发时走 `onVADMisfire`，只提示「检测到语音但过于简短」而不发包。
   用户点麦克风按钮是**开启收音**的动作（`handleMicToggle` → `startMic`），开启后由 VAD 自动断句提交；
   `autoStopMic` 默认关闭，即 AI 播报结束不自动复开收音，仍需手动点麦。
   后端另有 `_handle_raw_audio_data` 支持 `raw-audio-data` 消息并用服务端 Silero VAD 判断、回报 `control: interrupt`，
   但当前前端未使用该消息类型，服务端 VAD 是为其他客户端预留的分支。
2. **ASR 有离线兜底**。`asr/omni_asr.py` 在 Omni 失败时回退 Windows 原生离线识别（`scripts/asr_windows.ps1`），
   保证断网演示不因转写服务不可用而中断。

#### 4.7.5 改进版复核（2026-12-12）

> 本小节是 2026-12-12 按 §4.7 同一套方法，在**改进版桌面副本**（`D:\Desktop\AI景区导览数字人-改进版`）
> 上复做的实测。§4.7.1–§4.7.4 是 2026-12-11 在本仓库上的记录，正文不改写；
> 本小节只补充改进版数据、口径澄清与两条新增发现。

复核对象与本仓库的关系：副本与本仓库同为提交 `484efdd`，`scenic-guide/.env` 的 19 项配置逐项一致
（密钥按指纹比对），业务源码无差异；差异只在运行态——副本自带 venv、Dify 数据卷和独立的 `guide.db` 历史。
因此本小节测的是**同一份代码在改进版运行态上的行为**。

复核环境：副本内源码导航器自检 `Nav items 21 / Problems 0 / SELF-TEST OK`，锚点
`guide_speech.py:334`、`chat.py:158`、`store.py:291` 在副本中同样命中；Dify 15 个容器全部 Up，
nginx 访问 `http://127.0.0.1/` 返回 200；网关 8000 与数字人 12393 由副本自带 venv 启动。

**复现脚本**

| 脚本 | 作用 |
|---|---|
| `scenic-guide/eval/mic_e2e.py` | 浏览器协议级投喂（§4.7.3 口径，原样保留） |
| `scenic-guide/eval/mic_e2e_probe.py` | 增强版：逐包解码 WAV 头、等整轮收尾，区分桥接分批与回退整段 |
| `scenic-guide/eval/guide_stream_probe.py` | 绕过数字人外壳，直连网关 `/api/chat/audio/stream` 量时间线 |
| `digital-human/scripts/run_avatar_latency.py` | 首音频正式验收口径（30 次，见 `10_数字人5秒验收实施报告.md`） |

##### 实测一：浏览器侧（`mic_e2e_probe.py`，样本 `scenic-guide/eval/p0_audio/q001.wav`）

下表时刻均从**投喂第一片**起算，与 §4.7.3 的客户端口径一致：

| 事件 | 时刻 | 说明 |
|---|---:|---|
| 投喂完成 | 2792 ms | 26 片 / 82176 B / 16 kHz，按前端 100 ms 分片节奏 |
| `user-input-transcription` | 5008 ms | 「灵山大佛通高多少米？」 |
| 首个 `full-text` 增量 | 5956 ms | 「灵」 |
| 首个 `audio` 包 | 8363 ms | b64len=19260，WAV 24 kHz / 单声道 / 16 bit，7200 帧 = 300 ms（首批） |
| 后续 24 个 `audio` 包 | 8450–8716 ms | b64len=32060，12000 帧 = 500 ms（后续批） |
| 尾包 | 8786 ms | b64len=6460，2400 帧 = 100 ms |
| `backend-synth-complete` | 8787 ms | 整轮收尾 |

合计 26 个音频包 / 12400 ms 音频。完整答案：「灵山大佛通高是 88 米，其中佛体 79 米、莲花瓣 9 米。
如果您问的是含台基的总高度，则是 101.5 米。需要我帮您介绍其他景点吗？」

##### 实测二：网关侧直连（`guide_stream_probe.py`，同一 WAV 两次）

| 事件 | 第 1 次 | 第 2 次 |
|---|---:|---:|
| `transcript` | 1835 ms | 1934 ms |
| `retrieval`（source=dify，3 条引用） | 2199 ms | 2280 ms |
| 首个 `text.delta` | 2806 ms | — |
| 首个 `audio.chunk`（PCM 24 kHz，b64len=20480） | 5074 ms | 5808 ms |
| `done.first_audio_ms` / `done.total_ms` | 4878 / 5220 ms | 5612 / 5979 ms |

##### 落库与检索证据

改进版 `scenic-guide/var/guide.db` 的 `conversation_turn`：

| id | turn_id | input_mode | retrieval_source | first_audio_ms | total_ms | interrupted | citations |
|---|---|---|---|---:|---:|---:|---|
| 732 | probe-turn-… | voice | dify | 4878 | 5220 | 0 | 1298 字符 |
| 733 | avatar-2f6c90a5ad8d | voice | dify | 4987 | 5233 | 0 | 1298 字符 |
| 734 | avatar-24df4acd3082 | voice | dify | 5421 | 5839 | 0 | 1298 字符 |

`model` 均为 `qwen3.5-omni-flash`，引用首条为「灵山大佛高度口径 …」。Dify nginx 访问日志同步出现
`POST /v1/datasets/a1516dbb-34dd-402e-9edb-dc12a2489353/retrieve` 200 7818（02:42:57 / 02:43:30 / 02:44:43 三次），
说明检索确实落到向量库而非本地回退。

**不落盘复核**：2026-12-12 10:30 之后整个副本没有新增任何 `.wav` / `.pcm` / `.mp3` 文件；
`scenic-guide/var/` 下只有 `guide.db`（+ WAL）与知识库文件；`conversation_turn` 没有音频列
（只有整数 `first_audio_ms`），`avatar_profile.voice_id` / `voice_speed` 是 TTS 音色参数。与 §4.7.2 一致。

##### 首音频的三种口径

同一轮里三个起算点给出的数不同，引用时必须写明口径：

| 口径 | 本次实测 | 起算点 |
|---|---|---|
| 网关 `conversation_turn.first_audio_ms` | 4878 / 4987 / 5421 ms | 收到整段 WAV |
| 网关 SSE 首个 `audio.chunk` | 5074 / 5808 ms | 同一请求起点 |
| 客户端观测（`mic_e2e_probe.py`） | 8363 ms | 投喂第一片（含约 2792 ms 说话时间） |

正式验收用的是第四种口径：`digital-human/scripts/run_avatar_latency.py` 以
「发送第一个 WAV 分片 → 收到第一个合法 RIFF/WAVE」计时。

##### 正式验收口径复测（改进版，2026-12-12）

同一脚本、同一参数（30 次、预热 1 次、间隔 1.5 s、`--retries 0`）、输入 `logs/demo/asr_test_16k.wav`：

| 指标 | 2026-11-20 源仓库（`10` 文档） | 2026-12-12 改进版 |
|---|---:|---:|
| 成功 | 30 / 30 | 30 / 30（无重试、无失败） |
| P50 | 2682.6 ms | **4915.7 ms** |
| P95 | 3108.6 ms | **6043.7 ms** |
| 最大 | 4040.4 ms | 6095.5 ms |
| 平均 | 2752.6 ms | 4860.0 ms |
| 低于 5000 ms | 是（`meets_target=true`） | **否**（`meets_target=false`） |

报告见 [`avatar-latency-improved-20261212.json`](../scenic-guide/eval/reports/avatar-latency-improved-20261212.json)，
首个 WAV 见 [`avatar-first-audio-improved-20261212.wav`](../scenic-guide/eval/reports/avatar-first-audio-improved-20261212.wav)。

两次数据同脚本、同参数、同口径且代码同源，差异来自上游时延：本次 30 次里有 3 次落在 2893–2990 ms，
与 11-20 水平一致，其余 27 次落在 4501–6096 ms。因此**5 秒验收结论必须以答辩当天的实测数据陈述**，
不能直接沿用 11-20 的 P95。

##### 新增发现 1：8 秒首音频窗口是硬超时，命中即降级

`guide_speech.py` 的 `GuideSpeechSettings.first_audio_timeout` 默认 8.0 s（环境变量
`GUIDE_AUDIO_FIRST_AUDIO_TIMEOUT`），从桥接发起时开始计时，窗口内没有可播放音频就抛错。
改进版第一轮实测正好命中这个超时：

```text
10:38:19  桥接发起（mic-audio-end 之后）
10:38:27  WARNING guide_speech.stream_guide_audio:523 | Guide audio stream failed: TimeoutError:
10:38:27  WARNING single_conversation.process_single_conversation:112 | Guide bridge did not produce audio, using staged fallback: TimeoutError:
10:38:27  INFO    single_conversation:210 | User input: 灵山大佛通高多少米？
```

该轮在网关侧落库为 `interrupted=1`、`answer_text` 为空、`retrieval_source=none`（id=730），
Dify nginx 侧对应 `499`（客户端提前断开检索请求）；随后由回退链路（本地 ASR + 网关文本问答 + Edge TTS）接管，
答案改以 **text 轮次**落库（id=731，`session_id=open-llm-vtuber`）。触发原因是网关首轮 ASR 约 7 s 才返回，
而热态复测为 1.8–1.9 s。

**结论：首轮演示前必须先预热一次**，否则用户第一次开口就会走降级路径，首音频也变成整段 TTS 一次性下发。
本小节其余数据均取自预热后的热态轮次。

##### 新增发现 2：两个首包 b64len 不是同一来源

- `19260` = 桥接首批 300 ms（24 kHz / 单声道 / 16 bit，7200 帧 + 44 字节 WAV 头），热态轮次与
  2026-12-11 源仓库实测一致，后续批 32060、尾包 6460；
- `198204` = 回退链路 Edge TTS 的整段 WAV，出现在 10:38 那一轮降级中。

两者不构成「改进版行为变化」，引用前必须先说明走的是哪条链路。

##### 本轮限制

1. 用协议级脚本模拟浏览器麦克风（协议与前端真实协议一致），未在真实浏览器里复跑；
2. 数字人前端为构建产物（`frontend/assets/`），第一跳「浏览器侧 Silero VAD 断句」沿用 §4.7.4 的既有结论，
   本轮未重新核对 bundle；
3. 每轮只采样 1–2 次，未做多次分布统计（正式分布见上表 30 次口径）。

---

## 5. Live2D

> 本节保留 Android Native/Cubism 方案作为历史参考；当前实现使用浏览器 PixiJS + `pixi-live2d-display`，见 [`scenic-guide`](../scenic-guide/README.md) 与当前架构文档。

### 5.1 渲染位置

Android Native 层负责：

- Cubism SDK 模型加载与 OpenGL 渲染；
- 音频播放（AudioTrack/低延迟输出）；
- 口型参数计算；
- 表情插值；
- 呼吸、眨眼、头部微动、物理飘动；
- 与 Flutter 的少量控制通道。

Flutter 只负责：

- 页面布局、对话框、路线卡片；
- 发送 `loadModel`、`setEmotion`、`startSpeak`、`stopSpeak`；
- 接收 `avatarState`、`speakProgress` 等低频状态。

不要每帧通过 MethodChannel 传 `ParamMouthOpenY`。高频参数应在 Native 内部由音频线程/渲染线程直接消费。

### 5.2 口型同步三级方案

| 优先级 | 方案 | 适用条件 | 效果 |
|---|---|---|---|
| 1 | Qwen3-Omni/TTS 返回音素/viseme 时间戳，Native 按时间线驱动 | 模型支持时间戳 | 最自然，推荐 |
| 2 | 服务端用回答文本 + 音频做轻量对齐，生成 viseme 时间线 | 模型不返回时间戳 | 较好，需额外对齐步骤 |
| 3 | 端侧实时音频包络 + 频谱特征 | 兜底 | 嘴会动，但无法准确区分 a/i/u/e/o |

如果模型支持 `ParamMouthA/I/U/E/O`，直接映射五类口型；如果只有 `ParamMouthOpenY` + `ParamMouthForm`：

- `ParamMouthOpenY`：由音频能量/viseme 的开合度驱动；
- `ParamMouthForm`：由 viseme 类别映射（圆嘴/咧嘴/中性）；
- 两者都做 30–60 ms 平滑，避免抖动。

### 5.3 情感与表情

情感事件不要只传一个字符串：

```json
{
  "emotion": "happy",
  "intensity": 0.8,
  "duration_ms": 1200,
  "source": "text+voice"
}
```

Native 层用 300–500 ms Lerp 过渡到目标表情；播报结束回到 `neutral` 或 idle。不要把情感标签直接等同于“换一张贴图”。

### 5.4 模型与授权

模型至少要具备：

- `ParamMouthOpenY`；
- `ParamMouthForm` 或五元口型参数；
- `ParamEyeLOpen` / `ParamEyeROpen`；
- `ParamBrowLY` / `ParamBrowRY`；
- `ParamAngleX` / `ParamAngleY`；
- `ParamBreath`；
- 可选：头发/衣服物理。

**本期范围**：只使用开源 Live2D 皮套，不建设服装/换装系统。管理端只保存皮套资源标识、预览图、音色和讲解风格；皮套自带的头发/衣服物理可以作为模型效果保留，但不做换装配置。

交付前检查 `model3.json` 参数 ID，不要假设所有模型都叫同一套名字。Cubism SDK 和样例模型不是同一套授权；仓库代码开源不等于模型可商用。

---

## 6. 技术栈取舍

> 本节保留 v4.x 的实时化技术取舍，仅作后续演进参考；当前实现见第 4.2 节，不要求 PCM、自动 VAD 或流式 TTS。

| 层 | 保留 | 替换/新增 | 删除 | 原因 |
|---|---|---|---|---|
| 游客端 | Flutter、Dio、Provider | `record`/WebRTC 音频、WebSocket、Native Live2D | `speech_to_text` 长按流程、`audioplayers` 整段 URL 播放 | 需要 PCM、VAD、打断、低延迟 |
| 数字人 | Cubism SDK Native | Native AudioEngine + LipSync + ExpressionController | Flutter 每帧驱动参数 | 降低桥接抖动 |
| 后端 | FastAPI、Pydantic、SQLAlchemy、Alembic | WebSocket 网关、TurnManager、Agent Orchestrator | 伪流式 `/chat/stream` | 真实流式与可取消 |
| 知识库 | PostgreSQL、Redis | Dify/RAGFlow；`openpyxl`/pgvector 仅作备选 | ChromaDB、LangChain 占位链路 | 用平台标准能力，少造轮子 |
| ASR | FunASR | 流式 Paraformer / 云端流式 ASR | 整段文件上传 | 支持 partial 与 endpoint |
| 多模态核心 | Qwen3-Omni | 原生音频协议适配，云端/本地可切 | 纯文本 LLM 充当多模态 | 满足赛题多模态模型要求 |
| 文本降级 | Qwen3 系列 | 云端/本地可切 | 写死 `qwen2.5-14b-instruct` | 工具编排与级联降级 |
| TTS | 云端流式 TTS | CosyVoice2/IndexTTS2 作为离线备份 | 返回整段 MP3 URL | 首包与打断 |
| 管理端 | Vue 3、Element Plus、ECharts | 文档上传、检索测试、引用查看 | 自建知识库发布/回滚系统 | 对齐赛题基本功能 |
| 部署 | Docker、Nginx | 可选 LiveKit/coturn | 三套存储并列 | 降低排障成本 |

### 6.1 模型档位

| 档位 | 多模态/ASR | LLM | TTS | 适用 |
|---|---|---|---|---|
| 云端优先（推荐演示） | **Qwen3-Omni** | Qwen3-Omni | Qwen3-Omni 原生音频 | 低延迟、多模态、网络可靠 |
| 本地优先（断网兜底） | FunASR CPU | Qwen3-8B Q4（GPU） | CosyVoice2/IndexTTS2（CPU 或分时 GPU） | 隐私、离线、成本低 |
| 降级链路 | FunASR + Qwen3 文本 | Qwen3 文本 | CosyVoice2 | Qwen3-Omni 不可用时的可控链路 |

8 GB 显存下不要让“8B LLM + 大 TTS + 大 ASR”同时常驻 GPU：

- GPU 只常驻一个主模型；
- CPU 承担 VAD、Embedding、Reranker、FunASR；
- TTS 云端优先；本地 TTS 单独进程，必要时分时加载；
- 如果 TTS 与主模型抢显存，优先保主模型。

---

## 7. 接口与数据

### 7.1 语音与文本会话

当前实现：

- `POST /api/transcribe`：WAV → 文本；
- `POST /v1/chat/completions` 或 Open-LLM-VTuber WebSocket：文本问答；
- 播报停止/打断：客户端停止播放，可选发送 `turn.cancel`（`reason=user_stop`）。

`WS /realtime`、持续音频帧和自动 VAD 属于后续可选设计，不在本期接口范围。

### 7.2 文本与知识库

| 接口 | 方法 | 说明 |
|---|---|---|
| `/chat` | POST | 保留，文本问答；内部走同一 Agent |
| `/chat/stream` | POST | 改为真实 token SSE，不再假切片 |
| `/admin/kb/bindings` | GET/POST | 景区与 Dify/RAGFlow dataset 绑定 |
| `/admin/kb/documents` | POST | 上传/更新知识文档 |
| `/admin/kb/documents/{id}` | DELETE | 删除知识文档 |
| `/admin/kb/retrieve` | POST | 检索测试/统一代理 |
| `/admin/kb/datasets` | GET | 列出可用知识库 |
| `/avatar/config` | GET | 游客端读取已发布的开源皮套、音色、讲解风格；写入走 `/admin/avatar/*` |
| `/admin/*` | - | 管理后台接口见 `04_管理后台详细设计.md` |

### 7.3 Agent 工具

```text
search_kb(query, dataset_id, top_k) -> [{content, score, source}]
get_attraction(name) -> {name, category, tags, source}
plan_route(profile, interests, duration) -> {route, highlights}
```

事实题优先走 `resolve_entity` + `lookup_fact`；开放题走 `search_kb`；路线走 `plan_route`。不要把“查票价”交给 LLM 自由发挥。

### 7.4 会话记录补充字段

以下为**目标字段清单**（历史设计），不是当前 SQLite 的实际列。早期 `conversations` 是“一问一答”表，不能直接支撑会话级手动停止、轮次追踪和大屏统计；目标结构应拆成 `conversation_session` 与 `conversation_turn`，并补充：

- `session_id`、`turn_id`；
- `asr_text`、`asr_confidence`；
- `retrieved_record_ids`；
- `llm_model`、`tts_voice`；
- `first_audio_ms`、`total_ms`；
- `interrupted`、`interrupt_reason`；
- `error_code`、`fallback_path`。

这些字段用于体验分析和问题排查；本期不据此宣称全双工。`first_audio_ms` 如无法稳定采集可留空，不作为验收门槛。

当前 SQLite `conversation_turn` 的实际列为：`id`、`session_id`、`turn_id`、`input_mode`、`user_text`、`answer_text`、`citations_json`、`retrieval_source`、`final_emotion`、`emotion_score`、`model`、`first_audio_ms`、`total_ms`、`interrupted`、`error_code`、`created_at`。
即：目标清单中的 `asr_text`、`asr_confidence`、`retrieved_record_ids`、`llm_model`、`tts_voice`、`interrupt_reason`、`fallback_path` **尚未落地**——语音转写文本写入 `user_text`，模型名写入 `model`，引用写入 `citations_json`，打断只置 `interrupted`。

---

## 8. 落地顺序

### P0：先让主链路成立

| 顺序 | 任务 | 产出 | 预估 |
|---|---|---|---|
| 1 | 接入 Qwen3-Omni API | 音频输入 → 转写文本 → 回答/播报可跑通 | 1–2 天 |
| 2 | 部署 Dify/RAGFlow 并创建景区知识库 | 可上传文档的向量化知识库 | 0.5–1 天 |
| 3 | Excel/CSV 上传、分块、Embedding 调通 | 可检索、可引用的知识库 | 1–2 天 |
| 4 | 检索测试 + 事实题评测 | 票价/高度/时间等问题可追溯 | 1–2 天 |
| 5 | 统一模型网关 + 级联降级 | Qwen3-Omni 不可用时自动切换 | 2–3 天 |
| 6 | 手动录音 + 转写 + 播报 + 手动停止/打断 | 可演示半双工一问一答和播报中手动打断 | 1–2 天 |
| 7 | Web Live2D（PixiJS）+ 开源皮套 + 口型/表情 | 数字人可播报、可手动停止 | 4–6 天 |

### P1：自然度与稳定性

- viseme 时间戳/TTS 对齐；
- 后续可选：AEC 参数调优与回声测试（仅在全双工单独立项后）；
- reranker；
- 云端/本地自动降级；
- 对话摘要与用户画像记忆；
- 检索质量评测与引用展示。

### P2：可选增强

- 后续可选：WebRTC/LiveKit 公网部署（全双工立项后）；
- 多套开源 Live2D 皮套切换（不含服装系统）；
- 多景区工作簿；
- 离线全本地演示包。

---

## 9. 验收标准

### 9.1 知识库

- [ ] Excel/CSV 可以上传并在 Dify/RAGFlow 中完成解析、分块和向量化；
- [ ] 文档更新后能重新索引，不需要重建整套系统；
- [ ] 知识库可按景区/文档类型过滤；
- [ ] 每条回答能显示文档名、chunk 或引用片段；
- [ ] 100 条景区事实问题准确率 ≥ 90%，数字类问题优先做到 100%。

### 9.2 语音交互（半双工）

- [ ] 核心语音链路明确使用 Qwen3-Omni，并能展示音频输入、回答文本和语音输出；
- [ ] 手动开始/结束录音可完成一问一答，不要求持续收音；
- [ ] 数字人播报时可以手动停止/打断，旧音频停止；
- [ ] 旧轮文本/音频/表情不会继续污染新轮；
- [ ] 记录实测转写和播放延迟，不作未验证的 P50/P95 承诺；
- [ ] 本期不持续收音，因此不把回声自激作为验收项；
- [ ] 网络断开后能提示并切文本/云端兜底；
- [ ] 文档、演示和答辩不使用“全双工”描述当前能力；如提及，只说明为后续可选方向。

### 9.3 Live2D

- [ ] 模型加载后呼吸、眨眼、Idle 正常；
- [ ] 播报时口型与音频同步，停止播报时嘴闭合；
- [ ] 情感切换 300–500 ms 平滑过渡；
- [ ] 渲染稳定在 30 FPS 以上；
- [ ] Flutter 页面切换不黑屏、不丢模型状态；
- [ ] 使用开源 Live2D 皮套，不依赖服装/换装系统；
- [ ] 模型/SDK 授权文件可说明。

### 9.4 范围

- [ ] 本期不包含 GPS/室内定位相关页面、接口或验收项；
- [ ] 本期不包含全双工、持续收音、自动 VAD 或自动语音插话的验收项；
- [ ] 管理后台四个必选模块按 `04_管理后台详细设计.md` 验收。
- [ ] 连续对话 10 分钟不崩溃、不出现持续无响应；WebSocket 断开后 30 秒内重连或明确提示降级；
- [ ] 语音链路错误、知识库超时、模型超时均有可恢复提示，不把异常静默吞掉。

---

## 10. 风险

| 风险 | 影响 | 缓解 |
|---|---|---|
| 后续全双工的回声/误触发 | 若未来启用持续收音，可能自问自答或误打断 | 本期不持续收音；全双工单独立项后再做 AEC 与阈值实测 |
| 把半双工宣传成全双工 | 答辩被追问、可信度受损 | 统一使用“半双工语音问答 + 手动打断”，只把全双工写成后续可选 |
| Excel 质量差 | 实体链接失败、答案冲突 | 发布前校验 + 别名表 + 人工确认差异 |
| 多 worker 状态不一致 | 手动停止失效、旧音频继续 | 单 worker 起步；多 worker 用粘滞会话/Redis |
| 8 GB 显存争抢 | OOM、降频、响应变慢 | GPU 只常驻一个主模型；ASR/Embedding 放 CPU；TTS 云端优先 |
| 云端网络不稳 | 演示中断 | 本地级联兜底 + 预生成演示音频 |
| Qwen3-Omni 幻觉 | 事实错误、无法引用 | 事实题强制走知识库工具与字段直查；回答带引用 |
| Live2D 授权 | 答辩/商用风险 | 提前核对 SDK 与模型许可 |

---

## 11. 待确认

1. 演示现场是否允许联网？默认按“云端优先 + 本地兜底”设计。
2. Excel 的实际表头和 Sheet 结构？默认提供适配器，不要求改表。
3. Qwen3-Omni 使用云端 API 还是本地部署？默认云端优先，本地作为降级评估。
4. 开源 Live2D 皮套是否已有可演示授权？默认使用官方样例，交付前核对。

---

## 12. 最终建议

不要把这次优化做成“换一个更大的模型”。真正决定体验的是三件事：

1. Excel 知识是否被编译成可精确查询的事实；
2. 语音是否能在半双工链路下稳定完成录音、转写、回答和手动打断；
3. Live2D 的口型是否由同一份音频/viseme 驱动。

模型只是链路上的一个环节。Qwen3-Omni 负责多模态主链路，级联链路只负责降级；先把这三件事做通，再考虑 Reranker、WebRTC 公网和多皮套，投入产出比最高。
