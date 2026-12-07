# 基础设施

## 1. 项目 PostgreSQL / Redis

`docker-compose.yml` 中的 PostgreSQL 和 Redis 只服务后续业务仓储目标，不复用给
Dify。

```powershell
docker compose -f scenic-guide/infra/docker-compose.yml up -d
```

数据库初始化脚本只在 PostgreSQL 数据卷第一次创建时执行。修改 `db/001_init.sql`
后，开发环境需重建 volume 或手工执行新增 DDL；不要删除含真实数据的卷。

## 2. Dify 本地知识库

本项目使用 **Dify 1.20.0**，通过官方 Docker Compose 独立部署。官方源码位于
`scenic-guide/infra/dify/`，Compose 工作目录为
`scenic-guide/infra/dify/docker`。该目录只作为本机运行依赖，已加入根目录
`.gitignore`，不提交上游约 1.6 万个文件。

首次部署：

```powershell
git clone --depth 1 --branch 1.20.0 `
  https://github.com/langgenius/dify.git scenic-guide/infra/dify
cd scenic-guide/infra/dify/docker
Copy-Item .env.example .env
docker compose up -d
```

启动后访问 Dify 控制台：

```text
http://127.0.0.1
```

当前本地实例包含 API、Worker、Web、PostgreSQL、Redis、Weaviate、Nginx、插件
守护进程等 15 个容器。它是单机课程演示部署，不是高可用或公网生产部署。

## 3. 项目知识库绑定

当前 Dataset：

| 配置 | 值 |
|---|---|
| 名称 | `灵山胜境知识库` |
| 类型 | 高质量索引 |
| Embedding | 通义 `text-embedding-v4` |
| 检索 | 混合检索 |
| Rerank | 通义 `gte-rerank-v2` |
| Top-K | 4 |

知识库包含 3 份精选资料：

- `灵山胜境：历史、文化、景点特色与个性化游览指南.docx`
- `灵山胜境 景点结构化数据集.docx`
- `灵山胜境运营信息补充.md`

16.7 MB 的游客行为明细 Excel 不进入 RAG；它由独立 ETL 进入游客分析库。

在 Dify 控制台为该 Dataset 创建仅限该知识库的 API Key，然后把地址、Key 和
Dataset ID 写入 `scenic-guide/.env`：

```text
DIFY_BASE_URL=http://127.0.0.1/v1
DIFY_API_KEY=<Dataset API Key>
DIFY_DATASET_ID=<Dataset UUID>
DIFY_RERANK_PROVIDER=langgenius/tongyi/tongyi
DIFY_RERANK_MODEL=gte-rerank-v2
```

不要把 Dataset API Key 提交到仓库。业务网关只调用 Dify 的
`dataset/document/retrieve` API，不直接连接 Dify 内部数据库。

## 4. 启动与验证

先确认 Dify 容器正常：

```powershell
cd scenic-guide/infra/dify/docker
docker compose ps
```

再启动业务后端并检查绑定：

```powershell
Invoke-RestMethod http://127.0.0.1:8000/api/health
```

`dify_configured` 应为 `true`。检索测试返回 `source=dify`，失败时网关自动回退
SQLite 本地索引，并在响应或日志中显示回退原因。

完整部署、接口核对和实测证据见
[`技术文档/12_Dify知识库部署与验证.md`](../../技术文档/12_Dify知识库部署与验证.md)。

## 5. 运维注意

```powershell
docker compose logs -f api
docker compose restart api worker
docker compose stop
```

`docker compose down -v` 会删除 Dify 的 PostgreSQL、Redis、Weaviate 数据卷和
知识库内容，只应在确认无需保留数据时执行。
