# 基础设施

当前 Compose 只启动 PostgreSQL 和 Redis。Dify 单独部署，推荐使用其官方 Docker Compose，不要与这里的数据库复用同一个 PostgreSQL 实例。

```powershell
docker compose -f guide-pwa/infra/docker-compose.yml up -d
```

启动后执行健康检查：

```powershell
Invoke-RestMethod http://127.0.0.1:8000/api/health
```

Dify 部署完成后，把 `DIFY_BASE_URL`、`DIFY_API_KEY`、`DIFY_DATASET_ID` 写入 `guide-pwa/.env`。

数据库初始化脚本只在 PostgreSQL 数据卷第一次创建时执行。如果修改了 `db/001_init.sql`，开发环境需要删除对应 volume 后重建，或手工执行新增 DDL；不要在有真实数据的卷上直接删除。

Dify 侧需要预先创建知识库 dataset，并把 dataset 的 API Key 和 ID 填入环境变量。网关通过 Dify 的 dataset/document/retrieve API 操作知识库，不直接连接 Dify 内部数据库。
