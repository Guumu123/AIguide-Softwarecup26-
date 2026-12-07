# 源码展示导航

双击项目根目录的 `打开源码展示导航.cmd`。

## 功能

- 点击源码按钮：用 VS Code 打开对应文件并跳到指定行。
- 点击数据库按钮：新开 PowerShell 窗口，直接运行 `demo_db.ps1`。
- `F5`：运行数据库 Fast 模拟。
- `Esc`：关闭导航窗口。

## 自检

```powershell
pwsh -NoProfile -File .\tools\source-nav\Show-SourceNavigator.ps1 -SelfTest
```

脚本只读 `nav-items.json`，不会修改真实业务数据库。
