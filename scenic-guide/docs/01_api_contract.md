# 01 网关与前端接口契约

## 1. 游客端 HTTP

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/health` | 运行环境、Omni 模型、SQLite 状态、本地文档/轮次数量及 Dify 配置状态 |
| POST | `/api/chat` | 文本问答，返回完整文本和引用 |
| POST | `/api/chat/audio` | WAV 音频问答，返回问题、文本、引用和 PCM |
| POST | `/api/chat/audio/stream` | WAV 音频问答，SSE 流式返回转写、文本、引用和 PCM 块 |
| POST | `/api/transcribe` | 仅做 Qwen3-Omni 音频转写 |
| GET | `/api/avatar/config` | 读取当前保存的皮套、音色和讲解风格；`published` 仅为状态字段，当前未做发布过滤 |
| POST | `/api/routes/recommend` | 按兴趣、时长和同行类型生成路线 |
| POST | `/api/routes/{route_id}/adopt` | 标记游客采用该路线 |

### 1.1 文本问答

```json
{
  "session_id": "s_001",
  "turn_id": "t_001",
  "text": "灵山大佛有多高？",
  "scenic_area": "灵山胜境"
}
```

响应：

```json
{
  "question": null,
  "answer": "灵山大佛通高88米。",
  "citations": [
    {"content": "灵山大佛通高88米……", "score": 0.96, "source": "景点事实表"}
  ],
  "retrieval_source": "dify",
  "model": "qwen3.5-omni-flash",
  "audio_base64": null,
  "audio_format": "pcm_s16le",
  "audio_sample_rate": 24000
}
```

### 1.2 音频问答

请求：`multipart/form-data`

```text
audio: question.wav   # 16 kHz, mono, 16-bit PCM WAV
session_id: s_001
turn_id: t_001
text:                 # 可选；有文本时跳过转写
```

响应在文本问答的基础上：

- `question` 为转写出的游客问题；
- `audio_base64` 为 24 kHz 单声道 16-bit PCM；
- `audio_format` 固定为 `pcm_s16le`。

音频原始文件上限由 `MAX_AUDIO_BYTES` 控制，默认 8 MiB。

### 1.3 流式音频问答

`POST /api/chat/audio/stream` 使用相同的 multipart 字段，响应为
`text/event-stream`。每个 `data:` 是一个 JSON 事件：

```text
{"type":"transcript","session_id":"s_001","turn_id":"t_001","text":"灵山大佛有多高？"}
{"type":"retrieval","session_id":"s_001","turn_id":"t_001","source":"local","citations":[]}
{"type":"text.delta","session_id":"s_001","turn_id":"t_001","seq":1,"text":"灵山大佛"}
{"type":"audio.chunk","session_id":"s_001","turn_id":"t_001","audio":"<base64 PCM>","sample_rate":24000,"format":"pcm_s16le"}
{"type":"done","session_id":"s_001","turn_id":"t_001","first_audio_ms":1820,"total_ms":4360}
```

浏览器收到首个 `audio.chunk` 即开始排队播放，不再等待完整回答。
`first_audio_ms` 从服务端收到请求计到首个音频块生成，正式验收应使用
`eval/run_latency.py` 从请求发起到首个音频块到达计时。

### 1.4 路线推荐

```json
{
  "interests": ["历史文化", "建筑艺术"],
  "available_minutes": 180,
  "companions": "elderly"
}
```

`companions` 可取 `general`、`elderly`、`children`。路线不使用 GPS。
响应中的 `route_id` 可用于标记采用：

```json
{
  "route_id": 12,
  "summary": {"total_minutes": 180, "remaining_minutes": 0, "pace": "..."},
  "route": []
}
```

## 2. 管理端 HTTP

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/admin/auth/status` | 管理员是否已初始化，前端据此切换“创建账号/登录”表单 |
| POST | `/api/admin/auth/init` | 首次运行创建管理员账号 |
| POST | `/api/admin/login` | 账号密码换取不透明会话令牌 |
| POST | `/api/admin/logout` | 注销当前会话令牌 |
| GET | `/api/admin/me` | 返回当前登录管理员的账号与角色 |
| POST | `/api/admin/audit` | 写入一条管理端审计记录 |
| GET | `/api/admin/audit` | 读取最近的审计记录 |
| GET | `/api/admin/overview` | 关键指标、趋势、热门问题和最近对话 |
| GET | `/api/admin/knowledge` | Dify 绑定、文档、FAQ |
| POST | `/api/admin/knowledge/retrieve` | Top-K 检索测试 |
| POST | `/api/admin/knowledge/upload` | 保存本地索引；配置 Dify 时同时提交解析 |
| DELETE | `/api/admin/knowledge/documents/{id}` | 删除本地文档、知识分块；存在 `provider_doc_id` 时同时删除 Dify 文档 |
| POST | `/api/admin/knowledge/faqs` | 新增本地 FAQ |
| PUT | `/api/admin/knowledge/faqs/{id}` | 更新本地 FAQ |
| DELETE | `/api/admin/knowledge/faqs/{id}` | 删除本地 FAQ |
| GET | `/api/admin/avatar` | 读取形象配置 |
| PUT | `/api/admin/avatar` | 保存形象配置 |
| GET | `/api/admin/avatar/public` | 兼容别名，返回当前已保存的形象配置 |
| GET | `/api/admin/sentiment` | 关注点、情感趋势、服务建议 |
| GET | `/api/admin/dashboard` | 大屏指标与实时对话 |
| GET | `/api/admin/conversations` | 对话轮次 |
| GET | `/api/admin/routes/analytics` | 路线生成、采纳、完成和评分 |

### 2.0 管理端鉴权

整个网关当前共 39 条 HTTP 接口 + 1 条 WebSocket（`/ws/session`，见第 3 节）。

管理端鉴权已实现：scrypt 加盐密码 + 不透明 Bearer 令牌（默认 8 小时有效），
连续登录失败 5 次锁定 10 分钟，并写入审计日志。当前未使用 JWT，
也未实现 operator / viewer 角色分级。

除 `POST /api/admin/login`、`POST /api/admin/logout`、`GET /api/admin/auth/status`、
`POST /api/admin/auth/init` 外，`/api/admin/*` 与 `/api/admin/tourism/*` 下的全部接口
都要求请求头 `Authorization: Bearer <token>`；缺失、过期或已注销的令牌返回 401。

### 2.1 游客运营分析（已实现）

以下接口用于 2025 年历史游客行为样例数据，已挂载在
`scenic-guide/backend/app/api/tourism.py`，查询独立的
`scenic-guide/var/tourism-analysis.db`，不能改动 `/api/admin/dashboard` 的实时指标契约。

| 方法 | 路径 | 优先级 | 说明 |
|---|---|---|---|
| GET | `/api/admin/tourism/meta` | P0 | 筛选选项、日期范围、景点和类别 |
| GET | `/api/admin/tourism/overview` | P0 | 游客数、记录数、平均满意度、次均消费 |
| GET | `/api/admin/tourism/trends` | P0 | 日/月客流、游客数、满意度和消费趋势 |
| GET | `/api/admin/tourism/attractions` | P0 | 景点排名、样本量、满意度、停留和消费 |
| GET | `/api/admin/tourism/spending` | P0 | 门票、餐饮、购物、交通、娱乐金额与占比 |
| GET | `/api/admin/tourism/profiles` | P1 | 年龄、性别、同行人数画像 |
| GET | `/api/admin/tourism/quality` | P0 | 活动批次、重复键、文本变体和数据质量 |
| GET | `/api/admin/tourism/route-candidates` | P1 | 基于历史样本的路线候选排序和解释 |

通用查询参数：

```text
date_from=2025-01-01
date_to=2025-12-31
attraction_id=
attraction_type=
age_band=18-25|26-35|36-45|46-55|56-65|66+
gender=
group_size=1..20（当前样例实际取值 1..5）
```

所有响应必须包含：

```json
{
  "source": "tourism_sample_db",
  "is_sample": true,
  "data_basis": "historical_sample",
  "data_period": "2025-01-01~2025-12-31",
  "record_count": 236,
  "tourist_count": 233,
  "sample_sufficient": true,
  "warning": null
}
```

- 历史分析接口不返回 `user_nickname` 或游客级明细；
- `record_count` 和 `tourist_count` 是当前筛选样本，不是全表固定值；
- 少于 30 条时返回 `sample_sufficient=false`，前端显示“样本不足，仅供参考”；
- 无活动批次时返回空数据和 `warning`，不得返回伪造 KPI；
- 路线候选接口失败或样本不足时，现有静态路线继续可用。

本地演示环境中，知识库和实时对话使用 `GUIDE_DB_PATH` 指向的 SQLite，默认
`scenic-guide/var/guide.db`；游客运营分析使用 `TOURISM_DB_PATH`，默认
`scenic-guide/var/tourism-analysis.db`，两者不会互相回退。没有 Dify 时，上传文档
进入本地索引并使用字符级关键词检索；配置 Dify 后优先使用 Dify 检索，失败时
回退本地索引。

数据来源必须显式标注：

```json
{"source": "sample"}
```

本地持久化或真实聚合数据返回：

```json
{"source": "local-db"}
```

同时使用 Dify 和本地持久化时：

```json
{"source": "dify+local-db"}
```

游客运营分析使用独立来源标识：

```json
{"source": "tourism_sample_db", "is_sample": true, "data_basis": "historical_sample"}
```

不得将样例数据返回为真实数据；前端必须根据 `source` 显示“样例数据”或
“真实数据”标签。游客运营分析还必须根据 `is_sample` 显示“历史样例数据”，
不能把 `tourism_sample_db` 写成 `local-db` 或“实时数据”。

## 3. WebSocket 文本轮次

连接：`/ws/session`

### 客户端事件

```json
{"type":"session.start","session_id":"s_001","scenic_area":"灵山胜境"}
{"type":"user.text","session_id":"s_001","turn_id":"t_001","text":"灵山大佛有多高？"}
{"type":"turn.cancel","session_id":"s_001","turn_id":"t_001","reason":"user_stop"}
```

### 服务端事件

```json
{"type":"session.ready","session_id":"s_001"}
{"type":"turn.started","session_id":"s_001","turn_id":"t_001","citations":[]}
{"type":"assistant.text.delta","session_id":"s_001","turn_id":"t_001","seq":1,"text":"灵山大佛"}
{"type":"turn.done","session_id":"s_001","turn_id":"t_001"}
{"type":"turn.cancelled","session_id":"s_001","turn_id":"t_001"}
{"type":"error","session_id":"s_001","turn_id":"t_001","code":"OMNI_ERROR","message":"..."}
```

轮次级事件必须带 `session_id`、`turn_id` 和单调递增的 `seq`。客户端只更新当前 `turn_id` 的消息，旧轮事件不得进入播放队列。

当前 WebSocket 不传音频；音频走 HTTP 上传与转写。`turn.cancel` 由用户点击停止/打断触发，不表示自动语音插话。持续音频流、自动 VAD 和 `assistant.audio.chunk` 属于后续可选方向，不是本期目标或验收项。

## 4. Qwen3-Omni 配置

```text
DASHSCOPE_API_KEY=
QWEN_OMNI_BASE_URL=https://dashscope.aliyuncs.com/compatible-mode/v1
QWEN_OMNI_MODEL=qwen3.5-omni-flash
QWEN_OMNI_VOICE=Tina
QWEN_OMNI_AUDIO_FORMAT=pcm
MAX_AUDIO_BYTES=8388608
```

API Key 只在后端使用，不得进入浏览器构建产物或前端配置。

## 5. Dify 配置

```text
DIFY_BASE_URL=http://127.0.0.1/v1
DIFY_API_KEY=
DIFY_DATASET_ID=
DIFY_RERANK_PROVIDER=langgenius/tongyi/tongyi
DIFY_RERANK_MODEL=gte-rerank-v2
```

网关只调用 Dify 的 dataset/document/retrieve API，不直接访问 Dify 内部表。
上传使用 `POST /datasets/{dataset_id}/document/create-by-file`；检索使用
`POST /datasets/{dataset_id}/retrieve`，请求为混合检索并显式传入通义
Rerank 模型。`DIFY_API_KEY` 是只绑定景区 Dataset 的密钥，不得提交仓库或下发
到浏览器。

Dify 成功返回时，检索来源为 `dify`；Dify 超时、鉴权失败、重排模型不可用或
返回空结果时，网关记录原始错误并回退 SQLite 本地索引，来源为 `local`。Dify
错误响应体只保留截断后的诊断信息，不返回 API Key。

## 6. 本地持久化配置

```text
GUIDE_DB_PATH=
LOCAL_KNOWLEDGE_DIR=
```

留空时使用 `scenic-guide/var/`。SQLite 保存形象配置、会话轮次、路线推荐和
本地知识片段；Dify 仍是文档解析与语义检索的首选。PostgreSQL 表结构保留
用于后续生产仓储层，不在当前演示路径中自动连接。
