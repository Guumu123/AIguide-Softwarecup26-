# Dify 知识库部署与验证

> 验证日期：2026-11-20
>
> 适用项目：AI 景区数字人向导课程设计演示版
>
> Dify 版本：1.20.0
>
> 本地控制台：`http://127.0.0.1`

## 1. 结论

Dify 已在本地完成真实部署和业务接入，不再是只有适配器、实际回退 SQLite 的
占位能力。当前闭环包括：

- 3 份灵山胜境精选资料上传、解析、分块和向量化；
- 通义 `text-embedding-v4` Embedding；
- 混合检索 + 通义 `gte-rerank-v2` 重排；
- 管理端 Top-K 检索返回 `source=dify`；
- `/api/chat` 返回 `retrieval_source=dify` 和知识来源引用；
- Dataset 文档上传、远端存在性检查、删除和本地元数据同步；
- 桌面应用（`scenic-guide/desktop`）检测 Dify 并按需执行 Compose；**当前未实现停止容器**（Compose 路径 `scenic-guide/infra/dify/docker/docker-compose.yaml`）；
- Dify 故障时保留 SQLite 关键词检索回退。

2026-11-20 最终验证时，Dify Compose 的 15 个容器均在运行，API、PostgreSQL、
Redis、Weaviate 和 Sandbox 等关键服务通过健康检查；后端自动化测试为
`18 passed`（2026-12-11 起为 **29 项通过**，新增鉴权、锁定与审计用例）。

## 2. Dify 在本项目中的作用

Dify 是项目的 **RAG 知识层**，不是数字人、语音或答案生成层：

```text
DOCX / Markdown
  → Dify 文件解析
  → 自动分块
  → text-embedding-v4 向量化
  → Weaviate 向量存储
  → 向量 + 关键词混合检索
  → gte-rerank-v2 重排
  → FastAPI 知识网关
  → Qwen3-Omni 生成回答
  → 回答携带来源引用
```

Dify 当前负责：

- 景区资料的上传、解析、分块、索引与删除；
- Embedding 和向量存储；
- 语义召回、混合检索和重排；
- 返回可展示给游客或后台的来源片段。

本项目自己负责：

- 半双工录音、ASR、TTS、Live2D 和手动打断；
- 会话轮次、OpenAI 兼容接口和后台业务元数据；
- 引用格式、提示词和 Qwen3-Omni 回答生成；
- Dify 失败时的本地回退与来源标识。

### 2.1 与纯 SQLite 检索的差异

| 维度 | Dify RAG | SQLite 本地回退 |
|---|---|---|
| 召回方式 | 向量语义 + 关键词混合 | 字符/关键词匹配 |
| 同义表达 | 可召回“大佛多高”“佛像高度”等不同表述 | 主要依赖字面重合 |
| 长文档 | 自动分块并按语义选段 | 依赖本地简单分块 |
| 重排 | 通义 Rerank 按问题相关性重排 | 无独立重排模型 |
| 引用 | 保留文档名和片段 | 保留本地文档名和片段 |
| 运维 | 多 15 个容器及 Embedding/Rerank 调用 | 单进程 SQLite，离线简单 |
| 延迟与成本 | 多一次检索和可选模型调用 | 本地计算，开销低 |

因此，答辩时应把 Dify 描述为“提高语义召回和引用质量的知识层”，不能描述成
数字人渲染器或语音模型；也不能把本地回退结果说成 Dify 检索。

## 3. 部署

### 3.1 目录与版本

| 项目 | 路径/值 |
|---|---|
| 官方源码 | `scenic-guide/infra/dify/` |
| Compose 目录 | `scenic-guide/infra/dify/docker/` |
| 版本 | 1.20.0 |
| 控制台 | `http://127.0.0.1` |
| API 前缀 | `http://127.0.0.1/v1` |

上游源码只作为本机运行依赖，已由根目录 `.gitignore` 忽略，不提交仓库。

首次部署：

```powershell
git clone --depth 1 --branch 1.20.0 `
https://github.com/langgenius/dify.git scenic-guide/infra/dify
cd scenic-guide/infra/dify/docker
Copy-Item .env.example .env
docker compose up -d
docker compose ps
```

本地实例包含 API、Worker、Web、PostgreSQL、Redis、Weaviate、Nginx、插件守护
进程、Sandbox 等容器。它是单机课程演示部署，不提供高可用、多节点或公网 SLA。

### 3.2 模型提供商

1. 打开 Dify 控制台并完成管理员初始化；
2. 在 Marketplace 安装通义插件；
3. Provider 标识为 `langgenius/tongyi/tongyi`；
4. 使用项目已有的 DashScope API Key 配置凭据；
5. 在工作区把默认 Embedding 设为 `text-embedding-v4`。

若未设置默认 Embedding 就创建高质量知识库，Dify 会返回：

```json
{"code":"invalid_param","message":"Default model not found for text-embedding","status":400}
```

先在“设置 → 模型提供商”设置默认 Embedding，再创建 Dataset。

### 3.3 知识库参数

| 参数 | 当前值 |
|---|---|
| Dataset 名称 | `灵山胜境知识库` |
| Dataset ID | `a1516dbb-34dd-402e-9edb-dc12a2489353` |
| 索引方式 | `high_quality` |
| Embedding Provider | `langgenius/tongyi/tongyi` |
| Embedding 模型 | `text-embedding-v4` |
| 检索方式 | `hybrid_search` |
| Rerank 模型 | `gte-rerank-v2` |
| Rerank 模式 | `reranking_model` |
| Top-K | 4 |
| 分数阈值 | 关闭 |

资料范围：

- `灵山胜境：历史、文化、景点特色与个性化游览指南.docx`
- `灵山胜境 景点结构化数据集.docx`
- `灵山胜境运营信息补充.md`

16.7 MB 的游客行为明细 Excel 不进入 RAG。该文件由独立 ETL 写入游客分析
SQLite，避免把行级明细、重复景点长文本和无关运营字段灌入知识库。

### 3.4 业务环境变量

在 Dify 中为 Dataset 创建仅限该知识库的 API Key，然后写入
`scenic-guide/.env`：

```text
DIFY_BASE_URL=http://127.0.0.1/v1
DIFY_API_KEY=<Dataset API Key>
DIFY_DATASET_ID=<Dataset UUID>
DIFY_RERANK_PROVIDER=langgenius/tongyi/tongyi
DIFY_RERANK_MODEL=gte-rerank-v2
```

禁止提交 `.env`、Dataset Key、DashScope Key 或 Dify 管理员密码。

## 4. 代码接入

### 4.1 检索

`scenic-guide/backend/app/services/dify.py` 使用：

```text
POST /v1/datasets/{dataset_id}/retrieve
```

请求显式包含：

```json
{
  "search_method": "hybrid_search",
  "reranking_enable": true,
  "reranking_mode": "reranking_model",
  "reranking_model": {
    "reranking_provider_name": "langgenius/tongyi/tongyi",
    "reranking_model_name": "gte-rerank-v2"
  },
  "top_k": 4,
  "score_threshold_enabled": false
}
```

此前只打开 `reranking_enable` 而未传 `reranking_mode` 和模型，属于无效组合。
现在三项一起传入，并可通过环境变量替换 Provider/模型。

### 4.2 上传

Dify 1.20 的正确路由是单数：

```text
POST /v1/datasets/{dataset_id}/document/create-by-file
```

旧实现误写为 `/documents/create-by-file`，会返回 404 或参数错误。上传参数同时
声明中文文档 `doc_language=Chinese`。该路由行为已加入回归测试。

### 4.3 列表与删除

```text
GET    /v1/datasets/{dataset_id}/documents
DELETE /v1/datasets/{dataset_id}/documents/{document_id}
```

后端在上传成功后把 Dify 文档 ID 写入本地 SQLite 文档元数据；删除时先删 Dify
文档，再删本地记录，避免出现“后台已删除、远端仍可召回”的不一致。

### 4.4 启动器自动管理

`数字人控制台.exe`（历史版本，现已改名 `景区导览数字人后台.exe` 并瘦身为只拉起本地桌面应用）增加“Dify 知识库”卡片：

- 状态检测使用本机 `80` 端口，与其余三个服务一致；
- 点击“启动”时先请求 `http://127.0.0.1/`，未就绪则检查 Docker/Compose；
- Docker 引擎停止时，启动 Docker Desktop，最多等待 180 秒；
- 在 `scenic-guide/infra/dify/docker` 执行 `docker compose up -d`，最多等待 300 秒；
- 轮询 Dify Web，最多等待 180 秒；成功后卡片显示“运行中”；
- 点击“停止”执行 `docker compose stop`，不删除数据卷，也不退出 Docker Desktop；
- “启动全部”包含 Dify，“停止全部”会先停止 Dify 再停止业务进程。

**当前实现（2026-12-11）**：Dify 的检测与启动已迁入本地桌面应用的运行控制页（`scenic-guide/desktop/main.cjs`），端口探测使用 `net.connect` 连本机 `80` 端口，Compose 路径为 `scenic-guide/infra/dify/docker/docker-compose.yaml`；当前**只实现了“启动”**（`docker compose up -d`），**未实现停止 Dify 容器**——停止路径只按端口 kill 进程，不会执行 `docker compose stop`，Dify 容器会继续运行。上面“停止时执行 `docker compose stop`”是历史启动器行为。

命令行入口 `start-demo.ps1` 默认执行相同步骤；用 `-SkipDify` 可跳过 Dify。
Docker 输出和退出码写入 `logs/demo/console-dify.log`。Dify 不是知识代理的硬依赖，
启动失败时核心服务仍继续运行，但管理后台会显示本地索引回退，不能把它当成 Dify。

### 4.5 回退与诊断

`scenic-guide/backend/app/services/retrieval.py` 优先请求 Dify。以下情况记录警告并
回退本地索引：

- Dify 未配置；
- 网络超时或连接失败；
- Dataset/Key 鉴权失败；
- Embedding 或 Rerank 模型不可用；
- Dify 返回空结果。

Dify 非 2xx 响应现在会保留截断后的响应体，例如：

```text
Dify API 400: {"code":"invalid_param","message":"","status":400}
```

这样管理端能看到真实上游原因，而不是只有 `Client error '400 BAD REQUEST'`。

## 5. 实测证据

### 5.1 服务健康

```text
GET http://127.0.0.1:8000/api/health
dify_configured = true
```

Dify Compose 结果：

```text
api                Up (healthy)
db_postgres        Up (healthy)
redis              Up (healthy)
weaviate           Up
worker             Up
web                Up
nginx              Up
plugin_daemon      Up
15 个容器均在运行
```

### 5.2 文档索引

3 份资料全部为 `indexing_status=completed`：

| 文档 | 状态 |
|---|---|
| 灵山胜境运营信息补充.md | completed |
| 灵山胜境 景点结构化数据集.docx | completed |
| 灵山胜境：历史、文化、景点特色与个性化游览指南.docx | completed |

### 5.3 检索

请求：

```json
{"query":"灵山大佛有多高？","top_k":4}
```

管理端返回 `source=dify`。首条结果：

```text
score: 0.9345737504506001
source: 灵山胜境运营信息补充.md
content: 通高（不含台基）88 米，佛体 79 米、莲花瓣 9 米；
         含台基总高 101.5 米。
```

后续引用分别来自历史文化指南和结构化景点数据集，三份资料均有有效命中。

### 5.4 聊天引用

请求：

```json
{
  "session_id": "dify-verify-20261120",
  "turn_id": "dify-chat-2",
  "text": "灵山大佛有多高？请说明通高和含台基总高。",
  "scenic_area": "灵山胜境"
}
```

结果：

```text
retrieval_source = dify
citations = 3
answer = 灵山大佛的通高是 88 米，其中佛体 79 米、莲花瓣 9 米。
         如果含台基，总高是 101.5 米。
```

首条引用包含“88”，第二条引用也包含高度口径，说明回答确实使用了 Dify 证据。

### 5.5 上传删除闭环

临时文本文件通过管理接口上传后：

```text
source = dify+local-db
Dify 远端存在 = true
```

调用本地删除接口后：

```text
本地记录存在 = false
Dify 远端存在 = false
剩余正式文档 = 3
```

### 5.6 自动化测试

```powershell
cd D:\Desktop\softwarecup\scenic-guide\backend
.\.venv\Scripts\python.exe -m pytest -q
```

结果：

```text
18 passed, 1 warning
```

（2026-12-11 起为 `29 passed`，新增管理员鉴权、登录锁定与审计用例。）

新增测试覆盖：

- Dify 上传必须使用单数 `document/create-by-file`；
- 上传请求包含中文文档语言；
- 检索请求包含完整的混合检索、Rerank 模式和模型参数；
- 测试环境清空 Dify Key/Dataset，避免自动化测试误写真实知识库。

## 6. 运维与排障

### 6.1 常用命令

```powershell
cd scenic-guide/infra/dify/docker
docker compose ps
docker compose logs -f api
docker compose logs -f worker
docker compose restart api worker
```

停止但保留数据：

```powershell
docker compose stop
```

不要在日常排障时执行 `docker compose down -v`，它会删除 PostgreSQL、Redis 和
Weaviate 数据卷，导致知识库内容丢失。

### 6.2 常见问题

| 现象 | 排查 |
|---|---|
| `dify_configured=false` | 检查 `DIFY_API_KEY`、`DIFY_DATASET_ID` 是否为空以及后端是否重启 |
| `All connection attempts failed` | Dify 未运行或 `127.0.0.1:80` 不可达；用启动器 Dify 卡片启动，查看 `console-dify.log` |
| 检索回退 `local` | 查看后端日志中的 Dify 错误体，确认 Dify、Embedding、Rerank 和 Key |
| `Default model not found for text-embedding` | 在 Dify 工作区设置默认 Embedding 后再建库 |
| `No Rerank Model available` | 检查通义 Rerank 模型是否启用及凭据是否有效 |
| 上传返回 400 且错误消息为空 | 检查 multipart 文件名是否保留 `.docx/.md` 扩展名，避免被编码成 RFC2047 字符串 |
| Dify 正常但无命中 | 等待索引完成；检查文档状态、Top-K、查询语言和检索模式 |
| `localhost` 连接异常 | 改用 `http://127.0.0.1/v1`，避免 IPv6/代理解析差异 |

PowerShell 的 `Invoke-RestMethod -Form` 在部分中文 `.docx` 文件名场景会把文件名
编码成 `=?utf-8?B?...?=`，Dify 因无法识别扩展名而拒绝。浏览器上传或标准 UTF-8
multipart 客户端不受影响；排障时应先查看实际 multipart `filename`。

## 7. 边界

- 当前仅使用 Dify 的 Dataset/检索能力，没有把数字人对话编排迁移到 Dify App；
- 当前是单机 Docker Compose，不是高可用、多租户或公网生产方案；
- Rerank 和 Embedding 依赖 DashScope，外网不可用时只能回退本地索引；
- Dify 不负责 Live2D、ASR、TTS、语音打断和会话状态；
- 游客行为明细不进入 RAG，不能把分析库的数据规模说成知识库文档规模；
- Dataset Key 仅为本地演示密钥，应限制访问，不写入前端或提交仓库。

## 8. 相关文件

- 部署说明：`scenic-guide/infra/README.md`
- 启动器：`demo-launcher/Program.cs`、`景区导览数字人后台.exe`（现仅拉起本地桌面应用；Dify 启停已迁入应用内运行控制页）
- 命令行启动：`start-demo.ps1`
- 启动器文档：`技术文档/05_演示启动器与运行控制.md`
- 适配器：`scenic-guide/backend/app/services/dify.py`
- 检索回退：`scenic-guide/backend/app/services/retrieval.py`
- 管理接口：`scenic-guide/backend/app/api/admin.py`
- 配置：`scenic-guide/backend/app/config.py`
- 回归测试：`scenic-guide/backend/tests/test_dify_adapter.py`
- 环境变量模板：`scenic-guide/.env.example`
