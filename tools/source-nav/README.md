# 源码展示导航

双击项目根目录的 `打开源码展示导航.cmd`。

## 功能

- 点击源码按钮：用 VS Code 打开对应文件并跳到指定行。
- 点击数据库按钮：新开 PowerShell 窗口，直接运行 `demo_db.ps1`。
- `F5`：运行数据库 Fast 模拟。
- `Esc`：关闭导航窗口。

## 分区

| 分区 | 时间 | 内容 |
|---|---|---|
| 1 启动与请求入口 | 0:15–0:45 | `start-demo.ps1`、`main.py` |
| 2 知识检索主链路 | 0:45–1:25 | `openai_compat.py`、`retrieval.py`、`dify.py` |
| 3 数字人与语音接入 | 1:25–1:50 | `conf.yaml`、`guide_speech.py`、`chat.py` |
| 4 数据库源码 | 2:25–3:05 | `store.py` 建表、主键、物理外键、唯一键、幂等；`001_init.sql` 目标库 |
| 5 收尾资料与指标 | 3:55–4:40 | 15 号路线图、16 号导览、13 号验收报告 |
| 6 桌面应用与管理员鉴权 | 15 分钟版补充 | `main.cjs` 自持网关、`auth.py` 登录与锁定、管理端三表 |

第 1–5 分区对应 [五分钟源码展示路线图](../../技术文档/15_五分钟源码展示路线图.md)；
第 6 分区只在 [15 分钟版](../../技术文档/14_源码展示路线图.md) 讲解，五分钟版不点。

## 维护约定

- 跳转点全部写在 `nav-items.json`，脚本只读这个文件，不硬编码路径和行号。
- 行号是**写死**的：改动 `store.py`、`main.py`、`auth.py` 等被引用文件后，必须重新核对
  `nav-items.json` 与 `技术文档/14、15、16` 中的行号。
- 右侧「当前 SQLite 事实」必须与 `demo_db.ps1 -Fast` 的实际输出保持一致。

## 自检

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -STA `
  -File .\tools\source-nav\Show-SourceNavigator.ps1 -SelfTest
```

自检会检查每个跳转点的文件是否存在、行号是否落在文件范围内，并确认本机能否找到 VS Code。
导航器与演示脚本都只读源库，不会修改真实业务数据库。
