# 数字人控制台

`数字人控制台.exe` 是项目根目录下的 Windows 桌面程序，用来替代手动执行多个启动命令。
完整的设计、启停流程、日志与排障说明见
[`../技术文档/05_演示启动器与运行控制.md`](../技术文档/05_演示启动器与运行控制.md)。

## 使用

只想直接打开数字人时，双击项目根目录的 `打开数字人.lnk`。它会自动启动所需服务并打开页面。

需要分别控制服务时：

1. 双击项目根目录的 `数字人控制台.exe`。
2. 点击“数字人服务”右侧开关，程序会自动启动知识服务和数字人。
3. 数字人就绪后会自动打开 `http://127.0.0.1:12393`。
4. “Dify 知识库”卡片会检测 `http://127.0.0.1`；点击“启动”时，必要时自动启动
   Docker Desktop、执行 `docker compose up -d` 并等待 Web 就绪。
5. “启动全部”会同时拉起知识服务、数字人、管理后台和 Dify 知识库。
6. 关闭控制台窗口只会关闭程序本身，不会停止已经启动的服务。

## 状态说明

- 绿色“运行中”表示端口正在监听。
- 点击“打开”直接访问对应页面。
- 点击“停止”会结束对应端口上的演示服务。
- Dify 的“停止”执行 `docker compose stop`，只停止知识库容器，不删除
  Weaviate、PostgreSQL 数据卷，也不会退出 Docker Desktop。
- 日志位于 `logs\demo\console-backend.log`、`console-avatar.log`、
  `console-admin.log` 和 `console-dify.log`。

## Dify 运行要求

- Docker Desktop 已安装；启动器优先从 `PATH` 查找 `docker.exe`，找不到时使用
  `C:\Program Files\Docker\Docker\resources\bin\docker.exe`。
- Dify Compose 目录存在：`scenic-guide\infra\dify\docker\docker-compose.yaml`。
- Dify 首次部署、模型配置和 Dataset Key 见
  [`../技术文档/12_Dify知识库部署与验证.md`](../技术文档/12_Dify知识库部署与验证.md)。
- Docker 引擎最多等待 180 秒，Dify Web 最多等待 180 秒。冷启动期间控制台会
  显示当前阶段，不应重复点击。

## 重新构建

源码在 `demo-launcher\Program.cs`。修改后运行：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\demo-launcher\build.ps1
```

构建只使用 Windows 自带的 .NET Framework，不需要安装额外依赖。

## 图标

启动器图标取自 `digital-human/avatars/deepfish.png`，生成时移除与边缘连通的白色背景，
并输出 16、20、24、32、40、48、64、128、256 像素的多尺寸 ICO。图标会嵌入
`数字人控制台.exe`，同时用于窗口标题栏、任务栏和 `打开数字人.lnk`。

只重建图标：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\demo-launcher\make-icon.ps1
```

再运行 `build.ps1` 将图标嵌入 EXE。`build.ps1` 在源图更新或 ICO 不存在时也会自动生成图标。
图标仅用于课程设计演示，继续遵循 DeepFish 模型的非商业使用限制。

## 启动失败排查

1. 确认 `digital-human\.venv\Scripts\python.exe` 和 `scenic-guide\backend\.venv\Scripts\python.exe` 存在。
2. 确认 `scenic-guide\admin\node_modules` 已安装。
3. 点击“查看日志”，查看最近一次启动输出。
4. 如果提示端口被占用，可先用“停止全部”释放 `8000`、`12393`、`5174`、`80`。
5. 如果程序被 Windows 安全策略拦截，右键 `数字人控制台.exe`，打开“属性”，勾选“解除锁定”后再运行。
6. Dify 启动失败时，检查 `console-dify.log`、Docker Desktop 是否正常启动，
   以及在 Dify Compose 目录执行 `docker compose ps` 的结果。
