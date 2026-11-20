# 游客行为数据分析执行记录

## 1. 执行结论

本轮在 Windows 宿主机完成了游客行为数据的本地执行链路：

```text
Excel
  → 流式 ETL
  → tourism-analysis.db
  → ADS / 质量报告
  → FastAPI /api/admin/tourism/*
  → Vue 游客运营分析页面
```

本地 ETL、SQLite 查询、8 个只读接口、前端构建和页面交互均已实际执行。
CentOS 7 + Hadoop/Hive 是可选证据链，本轮未能进入虚拟机执行，不能声称
Hadoop/Hive 已跑通。

## 2. 环境与数据源

| 项目 | 值 |
|---|---|
| 宿主机 | Windows，PowerShell |
| Python | `3.11.9`，`guide-pwa/backend/.venv` |
| 数据源 | `知识库/示范景区公开资料包/景点景区旅游数据行为分析数据.xlsx` |
| 数据性质 | 2025 年教学样例数据，不是实时经营数据 |
| 分析库 | `guide-pwa/var/tourism-analysis.db` |
| 质量报告 | `guide-pwa/var/tourism_quality.json` |
| Hive CSV | `guide-pwa/var/tourism-hive/` |

## 3. ETL 实测

执行命令：

```powershell
cd D:\Desktop\softwarecup\guide-pwa\backend
.\.venv\Scripts\python.exe .\scripts\import_tourism.py `
  --excel "D:\Desktop\softwarecup\知识库\示范景区公开资料包\景点景区旅游数据行为分析数据.xlsx" `
  --db "D:\Desktop\softwarecup\guide-pwa\var\tourism-analysis.db" `
  --report "D:\Desktop\softwarecup\guide-pwa\var\tourism_quality.json" `
  --hive-dir "D:\Desktop\softwarecup\guide-pwa\var\tourism-hive"
```

| 指标 | 实测值 |
|---|---:|
| 原始记录 | 140,447 |
| 事实记录 | 140,447 |
| 游客数 | 50,000 |
| 景点数 | 152 |
| 日期范围 | 2025-01-01 至 2025-12-31 |
| 平均满意度 | 3.72 / 5 |
| 次均消费 | 692.89 元 |
| 平均停留 | 4.23 小时 |
| 精确重复行 | 0 |
| 重复访问键 | 62 组 / 124 条 |
| 景点-文本变体 | 194 |
| 全局唯一文本 | 153 |
| 本次 ETL 耗时 | 25.9 秒 |
| 批次 | `e4b395c3b917e7fb` |

源工作簿实际有 153 条全局唯一介绍文本；原设计文档中的 154 条是前置估算，
本轮已按实测修正。事实表没有 `attraction_content` 和 `user_nickname` 列，
长文本只保留在景点维表和文本变体表。

ETL JSON 聚合阶段记录 14/14 项通过；维表构建阶段另写入
`ATT-COUNT` 和 `CORE-VALIDATION` 两项，因此数据库/API 的质量报告为
16 个检查项全部通过，其中包括消费勾稽、精确重复、重复访问键、日期范围、
外键完整性、文本变体和“留园”类型冲突。

## 4. 接口实测

以下接口均返回 HTTP 200，且返回
`source=tourism_sample_db`、`is_sample=true`、
`data_basis=historical_sample`、数据范围和样本量：

| 接口 | 结果 |
|---|---|
| `GET /api/admin/tourism/meta` | 筛选选项、152 个景点 |
| `GET /api/admin/tourism/overview` | 140,447 条 / 50,000 人；满意度 3.72；次均消费 692.89 元 |
| `GET /api/admin/tourism/trends` | 2025-01 至 2025-12 共 12 个点 |
| `GET /api/admin/tourism/attractions` | 152 个景点，支持排序和分页 |
| `GET /api/admin/tourism/spending` | 门票、餐饮、购物、交通、娱乐金额与占比 |
| `GET /api/admin/tourism/profiles` | 年龄、性别、同行人数分群 |
| `GET /api/admin/tourism/quality` | 16 个检查项，批次状态 `ready` |
| `GET /api/admin/tourism/route-candidates` | 历史候选排序，带样例和限制说明 |

### 筛选校验

选择“灵山胜境”后：

| 指标 | 实测值 |
|---|---:|
| 记录数 | 236 |
| 游客数 | 233 |
| 平均满意度 | 3.04 / 5 |
| 次均消费 | 927.16 元 |
| 平均停留 | 3.99 小时 |

无条件、景点、日期、年龄、性别、同行人数筛选均可传参；非法日期返回 400；
无匹配记录返回 `sample_sufficient=false` 和明确 `warning`，不伪造 KPI。

### 性能

对常用接口各执行 30 次（预热后统计，单位为毫秒）：

| 接口 | P50 | P95 |
|---|---:|---:|
| `overview` | 1.5 | 2.2 |
| `trends?granularity=month` | 1.6 | 15.5 |
| `attractions?limit=50` | 2.6 | 25.3 |
| `spending` | 1.5 | 2.4 |
| `profiles` | 1.7 | 21.2 |
| `quality` | 38.5 | 58.7 |
| `route-candidates?available_minutes=180` | 2.4 | 23.3 |

常用无筛选接口已切到 `ads_tourism_overview`、月度、景点、分群和消费 ADS；
筛选后的灵山总览 P50 约 3 ms。原先 700–980 ms 的全表扫描路径不再作为页面
默认路径。

## 5. 页面验收

- `npm run build` 通过。
- 页面显示“历史样例数据”，默认显示 2025 年数据范围和 140,447 / 50,000。
- 4 个 KPI、4 个图表、景点明细表和质量报告弹窗均可渲染。
- 浏览器筛选“灵山胜境”后，页面实际显示 236 条 / 233 人 / 3.04 / 927.16 元。
- 质量报告弹窗显示 16 个检查项、62 组 / 124 条重复键、153 / 194 文本统计，
  以及“留园”类型冲突。

## 6. CentOS 7 / Hive 路径

本轮尝试检查三台 VMware 虚拟机：

- `192.168.74.129`、`.130`、`.131` 的 ping 可达；
- 但 `node1` 的 TCP `22`（SSH）、`10000`（Hive）、`8088`（YARN）、
  `9870`（HDFS）均不可达；
- 当前没有可用的 SSH 密码或密钥，无法进入 guest 执行
  `doctor.sh`、`hdfs dfsadmin -report`、`yarn node -list` 或 `hive`；
- 因此 Path B 未执行，不能把虚拟机开机或 ping 成功写成 Hadoop/Hive 已启动。

参考包 `module3-centos7-kit/docs/CLUSTER_RUN_20261119.md` 记录的是其自身的
2026-11-19 苹果模块运行结果，只能作为流程参考，不能替代本轮游客项目的 Hive
证据。等 SSH 和四个服务端口恢复后，再按设计文档 4.4 的健康门槛执行。

## 7. 已知边界

- 数据是 2025 年历史样例，不能表述为实时客流或真实市场份额。
- 满意度只有 2–5 分，页面明确标注“2–5 分口径”。
- 消费口径是次均消费，不是标准人均消费。
- 路线候选没有真实同行关系字段，`companion_affinity` 使用 0.5 占位；
  `available_minutes` 只过滤单个候选的平均停留时长，不是完整路线排程。
- 页面目前没有统一登录/RBAC，仍只适合本地演示，不应暴露到公网。

## 8. 复现入口

本地分析：

```powershell
cd D:\Desktop\softwarecup
.\start-demo.ps1
```

默认数据分析库由 `TOURISM_DB_PATH` 指定；未设置时使用
`guide-pwa/var/tourism-analysis.db`。前端入口为
`http://127.0.0.1:5174/`，选择“游客运营分析”。
