# 景区导览数字人后台（启动器）

`景区导览数字人后台.exe` 是项目根目录下的 Windows 桌面程序，也是整个演示环境的**唯一入口**：
它只负责把本地桌面应用 `scenic-guide/desktop` 拉起来，不再管理任何服务。

服务启停、端口状态、日志查看和“用 Edge 打开数字人页面”都已迁入桌面应用内的
「运行控制」页；管理员身份校验也由应用完成。完整设计见
[`../技术文档/17_本地桌面应用改造需求.md`](../技术文档/17_本地桌面应用改造需求.md)。

## 使用

1. 双击项目根目录的 `景区导览数字人后台.exe`（或 `打开数字人.lnk`）。
2. 窗口出现后会**自动拉起本地桌面应用**；若未成功，窗口里的“打开后台”按钮可重试。
3. 在桌面应用中完成管理员账号初始化与登录，之后即可进入看板。

窗口状态说明：

- “已找到本地应用（打包版）”：使用 `scenic-guide/desktop/dist/win-unpacked` 下的成品；
- “已找到本地应用（开发模式）”：直接调用 `node_modules/electron` 运行；
- “未找到本地应用”：先在 `scenic-guide/desktop` 执行 `npm install`，再执行
  `npm run dist`（electron-builder --dir 打包）或 `npm start`（开发）。

## 构建

源码在 `demo-launcher\Program.cs`，用 Windows 自带的 .NET Framework 编译器构建：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\demo-launcher\build.ps1
```

产物输出到项目根目录的 `景区导览数字人后台.exe`，图标沿用
`demo-launcher/digital-human.ico`（同时用于窗口标题栏、任务栏和 `打开数字人.lnk`）。

> 注意：`build.ps1` 必须是 **UTF-8 with BOM**，否则 Windows PowerShell 5.1 会按 ANSI
> 读取脚本，导致中文注释被读坏、脚本解析异常。

## 排障

1. 双击后没有窗口：任务管理器里是否已有同名进程（启动器带单实例互斥），
   结束残留进程后重试。
2. 提示“未找到本地应用”：在 `scenic-guide/desktop` 目录执行 `npm install`。
3. 提示“Access denied”：右键 EXE →“属性”→ 勾选“解除锁定”后再运行。
4. 桌面应用启动后白屏：查看 `logs/console-electron.log` 与
   `scenic-guide/admin/dist` 是否存在。
