using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.IO;
using System.Net;
using System.Net.NetworkInformation;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Threading.Tasks;
using System.Windows.Forms;

namespace ScenicGuideLauncher
{
    // 桌面控制台入口：保证单实例运行，并托管服务管理主窗体。
    internal static class Program
    {
        [STAThread]
        private static void Main(string[] args)
        {
            bool autoOpen = args != null && args.Length > 0 &&
                string.Equals(args[0], "--auto", StringComparison.OrdinalIgnoreCase);
            bool createdNew;
            using (Mutex mutex = new Mutex(true, "ScenicGuide.DigitalHumanConsole", out createdNew))
            {
                if (!createdNew)
                {
                    if (autoOpen)
                        OpenDigitalHumanPage();
                    else
                        MessageBox.Show(
                            "数字人控制台已经在运行，请查看任务栏。",
                            "数字人控制台",
                            MessageBoxButtons.OK,
                            MessageBoxIcon.Information
                        );
                    return;
                }

                Application.EnableVisualStyles();
                Application.SetCompatibleTextRenderingDefault(false);
                Application.ThreadException += delegate(object sender, ThreadExceptionEventArgs e)
                {
                    MessageBox.Show(e.Exception.Message, "程序错误", MessageBoxButtons.OK, MessageBoxIcon.Error);
                };

                Application.Run(new MainForm(args));
                GC.KeepAlive(mutex);
            }
        }

        private static void OpenDigitalHumanPage()
        {
            try
            {
                ProcessStartInfo info = new ProcessStartInfo();
                info.FileName = "http://127.0.0.1:12393";
                info.UseShellExecute = true;
                Process.Start(info);
            }
            catch
            {
            }
        }
    }

    // 服务管理主窗体：统一管理知识网关、数字人、管理后台和 Dify。
    internal sealed class MainForm : Form
    {
        private readonly string _root;
        private readonly string _logDir;
        private readonly string _backendRoot;
        private readonly string _backendPython;
        private readonly string _avatarRoot;
        private readonly string _avatarPython;
        private readonly string _adminRoot;
        private readonly string _difyComposeRoot;
        private readonly string _dockerExe;
        private readonly string _dockerDesktopExe;

        private readonly System.Windows.Forms.Timer _statusTimer;
        private readonly SwitchControl _avatarSwitch;
        private readonly Label _avatarState;
        private readonly Label _footerStatus;
        private readonly Label _busyLabel;
        private readonly ServiceRow _backendRow;
        private readonly ServiceRow _avatarRow;
        private readonly ServiceRow _adminRow;
        private readonly ServiceRow _difyRow;
        private readonly Button _startAllButton;
        private readonly Button _stopAllButton;
        private readonly Dictionary<int, Process> _launched;
        private readonly object _launchLock;

        private bool _busy;
        private string _lastError;

        public MainForm(string[] args)
        {
            _root = ResolveProjectRoot();
            _logDir = Path.Combine(_root, "logs", "demo");
            _backendRoot = Path.Combine(_root, "scenic-guide", "backend");
            _backendPython = Path.Combine(_backendRoot, ".venv", "Scripts", "python.exe");
            _avatarRoot = Path.Combine(_root, "digital-human");
            _avatarPython = Path.Combine(_avatarRoot, ".venv", "Scripts", "python.exe");
            _adminRoot = Path.Combine(_root, "scenic-guide", "admin");
            _difyComposeRoot = Path.Combine(
                _root,
                "scenic-guide",
                "infra",
                "dify",
                "docker"
            );
            _dockerExe = FindDockerExecutable();
            _dockerDesktopExe = FindDockerDesktopExecutable(_dockerExe);
            _launched = new Dictionary<int, Process>();
            _launchLock = new object();
            _lastError = string.Empty;

            Directory.CreateDirectory(_logDir);

            Text = "数字人控制台";
            ClientSize = new Size(820, 792);
            StartPosition = FormStartPosition.CenterScreen;
            FormBorderStyle = FormBorderStyle.FixedSingle;
            MaximizeBox = false;
            BackColor = Color.FromArgb(244, 247, 251);
            Font = new Font("Microsoft YaHei UI", 9F, FontStyle.Regular, GraphicsUnit.Point);
            AutoScaleMode = AutoScaleMode.Dpi;
            Icon = LoadWindowIcon();

            GradientHeader header = new GradientHeader();
            header.Location = new Point(0, 0);
            header.Size = new Size(ClientSize.Width, 120);
            Controls.Add(header);

            Label title = MakeLabel("数字人控制台", 24F, FontStyle.Bold, Color.White);
            title.SetBounds(30, 22, 520, 44);
            header.Controls.Add(title);

            Label subtitle = MakeLabel("灵山小向导 · 一键启动、关闭并打开演示页面", 10.5F, FontStyle.Regular, Color.FromArgb(224, 242, 254));
            subtitle.SetBounds(32, 68, 560, 26);
            header.Controls.Add(subtitle);

            Label localTag = MakeLabel("LOCAL DEMO", 8.5F, FontStyle.Bold, Color.White);
            localTag.TextAlign = ContentAlignment.MiddleCenter;
            localTag.BackColor = Color.FromArgb(42, 160, 151);
            localTag.SetBounds(684, 30, 106, 28);
            header.Controls.Add(localTag);

            Label sectionAvatar = MakeLabel("数字人服务", 10.5F, FontStyle.Bold, Color.FromArgb(51, 65, 85));
            sectionAvatar.SetBounds(30, 140, 180, 24);
            Controls.Add(sectionAvatar);

            RoundedPanel avatarCard = new RoundedPanel();
            avatarCard.SetBounds(28, 168, 764, 108);
            avatarCard.BackColor = Color.White;
            avatarCard.BorderColor = Color.FromArgb(220, 231, 240);
            avatarCard.Radius = 16;
            Controls.Add(avatarCard);

            Label avatarName = MakeLabel("灵山小向导", 14F, FontStyle.Bold, Color.FromArgb(30, 41, 59));
            avatarName.SetBounds(24, 16, 420, 28);
            avatarCard.Controls.Add(avatarName);

            Label avatarDescription = MakeLabel(
                "开启时自动检查知识服务；关闭只停数字人，后台服务仍可继续使用。",
                9F,
                FontStyle.Regular,
                Color.FromArgb(100, 116, 139)
            );
            avatarDescription.SetBounds(24, 46, 520, 22);
            avatarCard.Controls.Add(avatarDescription);

            _avatarState = MakeLabel("正在检测服务状态...", 9.5F, FontStyle.Bold, Color.FromArgb(100, 116, 139));
            _avatarState.SetBounds(24, 74, 500, 22);
            avatarCard.Controls.Add(_avatarState);

            _avatarSwitch = new SwitchControl();
            _avatarSwitch.SetBounds(636, 24, 94, 44);
            _avatarSwitch.CheckedChanged += async delegate
            {
                await ToggleAvatarAsync();
            };
            avatarCard.Controls.Add(_avatarSwitch);

            Label switchHint = MakeLabel("点击切换", 8.5F, FontStyle.Regular, Color.FromArgb(148, 163, 184));
            switchHint.TextAlign = ContentAlignment.MiddleCenter;
            switchHint.SetBounds(636, 72, 94, 20);
            avatarCard.Controls.Add(switchHint);

            Label sectionServices = MakeLabel("服务组件", 10.5F, FontStyle.Bold, Color.FromArgb(51, 65, 85));
            sectionServices.SetBounds(30, 294, 180, 24);
            Controls.Add(sectionServices);

            _backendRow = new ServiceRow(
                "知识服务",
                "景区知识检索与 OpenAI 兼容接口 · 127.0.0.1:8000",
                8000,
                Color.FromArgb(59, 130, 246)
            );
            _backendRow.SetBounds(28, 322, 764, 78);
            _backendRow.ActionClicked += async delegate
            {
                if (PortHelper.IsListening(8000))
                    await StopOneAsync(8000, "知识服务");
                else
                    await StartBackendOnlyAsync();
            };
            _backendRow.OpenClicked += delegate { OpenUrl("http://127.0.0.1:8000/docs"); };
            Controls.Add(_backendRow);

            _avatarRow = new ServiceRow(
                "数字人",
                "Live2D 皮套、语音对话与字幕 · 127.0.0.1:12393",
                12393,
                Color.FromArgb(16, 185, 129)
            );
            _avatarRow.SetBounds(28, 410, 764, 78);
            _avatarRow.ActionClicked += async delegate
            {
                if (PortHelper.IsListening(12393))
                    await StopOneAsync(12393, "数字人");
                else
                    await StartDigitalHumanAsync(true);
            };
            _avatarRow.OpenClicked += delegate { OpenUrl("http://127.0.0.1:12393"); };
            Controls.Add(_avatarRow);

            _adminRow = new ServiceRow(
                "管理后台",
                "知识库、形象配置、感受度与数据大屏 · 127.0.0.1:5174",
                5174,
                Color.FromArgb(139, 92, 246)
            );
            _adminRow.SetBounds(28, 498, 764, 78);
            _adminRow.ActionClicked += async delegate
            {
                if (PortHelper.IsListening(5174))
                    await StopOneAsync(5174, "管理后台");
                else
                    await StartAdminAsync(true);
            };
            _adminRow.OpenClicked += delegate { OpenUrl("http://127.0.0.1:5174"); };
            Controls.Add(_adminRow);

            _difyRow = new ServiceRow(
                "Dify 知识库",
                "文档解析、混合检索与引用 · 127.0.0.1:80",
                80,
                Color.FromArgb(14, 116, 144)
            );
            _difyRow.SetBounds(28, 586, 764, 78);
            _difyRow.ActionClicked += async delegate
            {
                if (PortHelper.IsListening(80))
                    await StopDifyAsync();
                else
                    await StartDifyOnlyAsync();
            };
            _difyRow.OpenClicked += delegate { OpenUrl("http://127.0.0.1"); };
            Controls.Add(_difyRow);

            _startAllButton = MakeActionButton("启动全部", Color.FromArgb(13, 148, 136), Color.White);
            _startAllButton.SetBounds(28, 682, 150, 42);
            _startAllButton.Click += async delegate { await StartAllAsync(true); };
            Controls.Add(_startAllButton);

            _stopAllButton = MakeActionButton("停止全部", Color.White, Color.FromArgb(190, 18, 60));
            _stopAllButton.FlatAppearance.BorderSize = 1;
            _stopAllButton.FlatAppearance.BorderColor = Color.FromArgb(251, 113, 133);
            _stopAllButton.SetBounds(190, 682, 150, 42);
            _stopAllButton.Click += async delegate { await StopAllAsync(); };
            Controls.Add(_stopAllButton);

            Button logsButton = MakeActionButton("查看日志", Color.FromArgb(241, 245, 249), Color.FromArgb(51, 65, 85));
            logsButton.SetBounds(352, 682, 118, 42);
            logsButton.Click += delegate { OpenLogs(); };
            Controls.Add(logsButton);

            Label closeTip = MakeLabel("关闭控制台窗口不会停止服务", 8.7F, FontStyle.Regular, Color.FromArgb(100, 116, 139));
            closeTip.SetBounds(486, 691, 306, 22);
            Controls.Add(closeTip);

            _footerStatus = MakeLabel("就绪", 8.5F, FontStyle.Regular, Color.FromArgb(100, 116, 139));
            _footerStatus.SetBounds(30, 742, 470, 20);
            Controls.Add(_footerStatus);

            _busyLabel = MakeLabel(string.Empty, 8.5F, FontStyle.Bold, Color.FromArgb(13, 148, 136));
            _busyLabel.TextAlign = ContentAlignment.MiddleRight;
            _busyLabel.SetBounds(520, 742, 272, 20);
            Controls.Add(_busyLabel);

            _statusTimer = new System.Windows.Forms.Timer();
            _statusTimer.Interval = 1500;
            _statusTimer.Tick += delegate { RefreshStatus(false); };
            _statusTimer.Start();

            Shown += async delegate
            {
                RefreshStatus(true);
                if (args.Length > 0 && string.Equals(args[0], "--auto", StringComparison.OrdinalIgnoreCase))
                    await StartDigitalHumanAsync(true);
            };
            FormClosed += delegate
            {
                _statusTimer.Stop();
                _statusTimer.Dispose();
            };
        }

        private static string ResolveProjectRoot()
        {
            string current = AppDomain.CurrentDomain.BaseDirectory.TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar);
            for (int i = 0; i < 4 && !string.IsNullOrEmpty(current); i++)
            {
                if (File.Exists(Path.Combine(current, "digital-human", "run_server.py")))
                    return current;

                DirectoryInfo parent = Directory.GetParent(current);
                if (parent == null)
                    break;
                current = parent.FullName;
            }
            return AppDomain.CurrentDomain.BaseDirectory;
        }

        private static Icon LoadWindowIcon()
        {
            try
            {
                Icon embedded = Icon.ExtractAssociatedIcon(Application.ExecutablePath);
                if (embedded != null)
                    return embedded;
            }
            catch
            {
            }

            try
            {
                string iconPath = Path.Combine(ResolveProjectRoot(), "demo-launcher", "digital-human.ico");
                if (File.Exists(iconPath))
                    return new Icon(iconPath);
            }
            catch
            {
            }
            return null;
        }

        private static Label MakeLabel(string text, float size, FontStyle style, Color color)
        {
            Label label = new Label();
            label.Text = text;
            label.AutoSize = false;
            label.Font = new Font("Microsoft YaHei UI", size, style, GraphicsUnit.Point);
            label.ForeColor = color;
            label.BackColor = Color.Transparent;
            return label;
        }

        private static Button MakeActionButton(string text, Color backColor, Color foreColor)
        {
            Button button = new Button();
            button.Text = text;
            button.BackColor = backColor;
            button.ForeColor = foreColor;
            button.FlatStyle = FlatStyle.Flat;
            button.FlatAppearance.BorderSize = 0;
            button.Font = new Font("Microsoft YaHei UI", 9.5F, FontStyle.Bold, GraphicsUnit.Point);
            button.Cursor = Cursors.Hand;
            button.UseVisualStyleBackColor = false;
            return button;
        }

        private async Task ToggleAvatarAsync()
        {
            if (_busy)
                return;

            if (PortHelper.IsListening(12393))
                await StopOneAsync(12393, "数字人");
            else
                await StartDigitalHumanAsync(true);
        }

        private async Task StartDigitalHumanAsync(bool openPage)
        {
            // 数字人依赖知识网关，因此先确保 8000 端口可用，再启动 12393。
            if (_busy)
                return;

            SetBusy(true, "正在检查知识服务...");
            bool backendReady = await Task.Run(() => EnsureBackend(out _lastError));
            if (!backendReady)
            {
                SetBusy(false, "知识服务启动失败");
                ShowFailure("知识服务启动失败", _lastError, Path.Combine(_logDir, "console-backend.log"));
                return;
            }

            SetBusy(true, "正在启动数字人...");
            bool avatarReady = await Task.Run(() => EnsureAvatar(out _lastError));
            if (!avatarReady)
            {
                SetBusy(false, "数字人启动失败");
                ShowFailure("数字人启动失败", _lastError, Path.Combine(_logDir, "console-avatar.log"));
                return;
            }

            SetBusy(false, "数字人已就绪");
            RefreshStatus(true);
            if (openPage)
                OpenUrl("http://127.0.0.1:12393");
        }

        private async Task StartBackendOnlyAsync()
        {
            // 单独启动知识网关，供只做接口验证或后台联调时使用。
            if (_busy)
                return;
            SetBusy(true, "正在启动知识服务...");
            bool ready = await Task.Run(() => EnsureBackend(out _lastError));
            if (!ready)
            {
                SetBusy(false, "知识服务启动失败");
                ShowFailure("知识服务启动失败", _lastError, Path.Combine(_logDir, "console-backend.log"));
                return;
            }
            SetBusy(false, "知识服务已就绪");
            RefreshStatus(true);
        }

        private async Task StartAdminAsync(bool openPage)
        {
            // 管理后台依赖知识接口，启动前先确保 8000 服务就绪。
            if (_busy)
                return;

            SetBusy(true, "正在检查知识服务...");
            bool backendReady = await Task.Run(() => EnsureBackend(out _lastError));
            if (!backendReady)
            {
                SetBusy(false, "知识服务启动失败");
                ShowFailure("知识服务启动失败", _lastError, Path.Combine(_logDir, "console-backend.log"));
                return;
            }

            SetBusy(true, "正在启动管理后台...");
            bool adminReady = await Task.Run(() => EnsureAdmin(out _lastError));
            if (!adminReady)
            {
                SetBusy(false, "管理后台启动失败");
                ShowFailure("管理后台启动失败", _lastError, Path.Combine(_logDir, "console-admin.log"));
                return;
            }

            SetBusy(false, "管理后台已就绪");
            RefreshStatus(true);
            if (openPage)
                OpenUrl("http://127.0.0.1:5174");
        }

        private async Task StartDifyOnlyAsync()
        {
            // 单独启动 Dify；失败不会影响已经运行的三个业务服务。
            if (_busy)
                return;
            SetBusy(true, "正在启动 Dify 知识库...");
            bool ready = await Task.Run(() => EnsureDify(out _lastError));
            if (!ready)
            {
                SetBusy(false, "Dify 知识库启动失败");
                ShowFailure("Dify 知识库启动失败", _lastError, Path.Combine(_logDir, "console-dify.log"));
                return;
            }
            SetBusy(false, "Dify 知识库已就绪");
            RefreshStatus(true);
        }

        private async Task StopDifyAsync()
        {
            // 停止 Dify 容器，但不由控制台删除数据卷。
            if (_busy)
                return;

            string error = string.Empty;
            SetBusy(true, "正在停止 Dify 知识库...");
            bool stopped = await Task.Run(() => StopDify(out error));
            if (!stopped)
            {
                SetBusy(false, "Dify 知识库未能停止");
                ShowFailure("Dify 知识库停止失败", error, Path.Combine(_logDir, "console-dify.log"));
                return;
            }
            SetBusy(false, "Dify 知识库已停止");
            RefreshStatus(true);
        }

        private async Task StartAllAsync(bool openPages)
        {
            // 按依赖顺序启动：知识网关 -> 数字人 -> 管理后台 -> Dify。
            if (_busy)
                return;

            SetBusy(true, "正在启动知识服务...");
            bool ok = await Task.Run(() => EnsureBackend(out _lastError));
            if (!ok)
            {
                SetBusy(false, "知识服务启动失败");
                ShowFailure("知识服务启动失败", _lastError, Path.Combine(_logDir, "console-backend.log"));
                return;
            }

            SetBusy(true, "正在启动数字人...");
            ok = await Task.Run(() => EnsureAvatar(out _lastError));
            if (!ok)
            {
                SetBusy(false, "数字人启动失败");
                ShowFailure("数字人启动失败", _lastError, Path.Combine(_logDir, "console-avatar.log"));
                return;
            }

            SetBusy(true, "正在启动管理后台...");
            ok = await Task.Run(() => EnsureAdmin(out _lastError));
            if (!ok)
            {
                SetBusy(false, "管理后台启动失败");
                ShowFailure("管理后台启动失败", _lastError, Path.Combine(_logDir, "console-admin.log"));
                return;
            }

            SetBusy(true, "正在启动 Dify 知识库...");
            bool difyReady = await Task.Run(() => EnsureDify(out _lastError));
            SetBusy(false, difyReady ? "全部服务已就绪" : "核心服务已就绪，Dify 未就绪");
            RefreshStatus(true);
            if (openPages)
            {
                OpenUrl("http://127.0.0.1:12393");
                await Task.Delay(250);
                OpenUrl("http://127.0.0.1:5174");
            }
            if (!difyReady)
                ShowFailure("Dify 知识库启动失败", _lastError, Path.Combine(_logDir, "console-dify.log"));
        }

        private async Task StopAllAsync()
        {
            // 与启动顺序相反停止服务，并尽量保证每个组件都执行停止动作。
            if (_busy)
                return;

            string difyError = string.Empty;
            SetBusy(true, "正在停止 Dify 知识库...");
            bool difyStopped = await Task.Run(() => StopDify(out difyError));
            SetBusy(true, "正在停止数字人...");
            bool avatarStopped = await Task.Run(() => StopPort(12393));
            SetBusy(true, "正在停止管理后台...");
            bool adminStopped = await Task.Run(() => StopPort(5174));
            SetBusy(true, "正在停止知识服务...");
            bool backendStopped = await Task.Run(() => StopPort(8000));

            if (difyStopped && avatarStopped && adminStopped && backendStopped)
                SetBusy(false, "全部服务已停止");
            else
                SetBusy(false, "部分服务未能停止，请查看日志");
            RefreshStatus(true);
        }

        private async Task StopOneAsync(int port, string name)
        {
            if (_busy)
                return;

            SetBusy(true, "正在停止" + name + "...");
            bool stopped = await Task.Run(() => StopPort(port));
            SetBusy(false, stopped ? name + "已停止" : name + "未能停止");
            RefreshStatus(true);
            if (!stopped)
                MessageBox.Show(
                    "未能停止" + name + "。请在任务管理器中检查占用端口的进程，或查看 logs\\demo。",
                    "停止失败",
                    MessageBoxButtons.OK,
                    MessageBoxIcon.Warning
                );
        }

        private bool EnsureBackend(out string error)
        {
            // 端口已监听时直接复用；否则用 uvicorn 启动 FastAPI 网关。
            if (PortHelper.IsListening(8000))
            {
                error = string.Empty;
                return true;
            }
            if (!File.Exists(_backendPython))
            {
                error = "缺少知识服务虚拟环境：\r\n" + _backendPython;
                return false;
            }
            if (!File.Exists(Path.Combine(_backendRoot, "app", "main.py")))
            {
                error = "缺少知识服务代码：\r\n" + Path.Combine(_backendRoot, "app", "main.py");
                return false;
            }

            string args =
                "-m uvicorn app.main:app --app-dir " + Quote(_backendRoot) +
                " --host 127.0.0.1 --port 8000";
            Process process = LaunchService("backend", _backendPython, args, _backendRoot, out error);
            if (process == null)
                return false;
            return WaitForPort(8000, process, 60, out error);
        }

        private bool EnsureAvatar(out string error)
        {
            // 启动 Open-LLM-VTuber 数字人服务，并等待 12393 就绪。
            if (PortHelper.IsListening(12393))
            {
                error = string.Empty;
                return true;
            }
            if (!File.Exists(_avatarPython))
            {
                error = "缺少数字人虚拟环境：\r\n" + _avatarPython;
                return false;
            }
            if (!File.Exists(Path.Combine(_avatarRoot, "run_server.py")))
            {
                error = "缺少数字人启动文件：\r\n" + Path.Combine(_avatarRoot, "run_server.py");
                return false;
            }

            Process process = LaunchService("avatar", _avatarPython, "run_server.py", _avatarRoot, out error);
            if (process == null)
                return false;
            return WaitForPort(12393, process, 120, out error);
        }

        private bool EnsureAdmin(out string error)
        {
            // 使用本地安装的 Vite 启动 Vue 管理后台。
            if (PortHelper.IsListening(5174))
            {
                error = string.Empty;
                return true;
            }

            string node = FindOnPath("node.exe");
            string vite = Path.Combine(_adminRoot, "node_modules", "vite", "bin", "vite.js");
            if (string.IsNullOrEmpty(node))
            {
                error = "未找到 node.exe，请确认已安装 Node.js。";
                return false;
            }
            if (!File.Exists(vite))
            {
                error = "缺少管理后台依赖，请先在 scenic-guide\\admin 运行 npm install。\r\n" + vite;
                return false;
            }

            string args = Quote(vite) + " --host 0.0.0.0";
            Process process = LaunchService("admin", node, args, _adminRoot, out error);
            if (process == null)
                return false;
            return WaitForPort(5174, process, 60, out error);
        }

        private bool EnsureDify(out string error)
        {
            // 检查 Web 和 Docker Engine；必要时启动 Docker Desktop 和 Compose。
            error = string.Empty;
            if (IsDifyWebReady())
            {
                AppendDifyLog("Dify Web 已就绪，无需启动容器。");
                return true;
            }

            string composeFile = Path.Combine(_difyComposeRoot, "docker-compose.yaml");
            if (!File.Exists(composeFile))
            {
                error =
                    "缺少 Dify Compose 文件：\r\n" + composeFile +
                    "\r\n\r\n请按技术文档 12 完成 Dify 首次部署。";
                return false;
            }
            if (string.IsNullOrEmpty(_dockerExe) || !File.Exists(_dockerExe))
            {
                error =
                    "未找到 docker.exe。请安装 Docker Desktop，或将其加入 PATH。";
                return false;
            }

            CommandResult engine = RunCommand(
                _dockerExe,
                "info --format \"{{.ServerVersion}}\"",
                _difyComposeRoot,
                15
            );
            if (engine.ExitCode != 0)
            {
                if (string.IsNullOrEmpty(_dockerDesktopExe) || !File.Exists(_dockerDesktopExe))
                {
                    error =
                        "Docker 引擎未运行，且未找到 Docker Desktop：\r\n" +
                        (_dockerDesktopExe ?? string.Empty);
                    return false;
                }
                try
                {
                    ProcessStartInfo info = new ProcessStartInfo();
                    info.FileName = _dockerDesktopExe;
                    info.WorkingDirectory = Path.GetDirectoryName(_dockerDesktopExe);
                    info.UseShellExecute = true;
                    info.WindowStyle = ProcessWindowStyle.Hidden;
                    Process.Start(info);
                }
                catch (Exception ex)
                {
                    error = "无法启动 Docker Desktop：\r\n" + ex.Message;
                    return false;
                }

                if (!WaitForDockerEngine(180, out error))
                    return false;
                AppendDifyLog("Docker 引擎已就绪。");
            }

            AppendDifyLog("执行 docker compose up -d。");
            CommandResult compose = RunCommand(
                _dockerExe,
                "compose up -d",
                _difyComposeRoot,
                300
            );
            AppendDifyLog(
                "docker compose up -d" +
                "\r\n退出码：" + compose.ExitCode +
                (compose.TimedOut ? "（超时）" : string.Empty) + "\r\n" +
                compose.Output
            );
            if (compose.ExitCode != 0 || compose.TimedOut)
            {
                error =
                    "docker compose up -d 执行失败（退出码 " + compose.ExitCode + "）。\r\n" +
                    TrimCommandOutput(compose.Output, 3000);
                return false;
            }

            if (!WaitForDifyWeb(180, out error))
            {
                error +=
                    "\r\n\r\n请打开 logs\\demo\\console-dify.log，" +
                    "或在 Dify Compose 目录执行 docker compose ps 检查容器。";
                return false;
            }
            return true;
        }

        private bool StopDify(out string error)
        {
            error = string.Empty;
            if (!PortHelper.IsListening(80))
                return true;
            if (string.IsNullOrEmpty(_dockerExe) || !File.Exists(_dockerExe))
            {
                error = "未找到 docker.exe，无法停止 Dify 容器。";
                return false;
            }

            CommandResult engine = RunCommand(
                _dockerExe,
                "info --format \"{{.ServerVersion}}\"",
                _difyComposeRoot,
                15
            );
            if (engine.ExitCode != 0)
            {
                error =
                    "Docker 引擎未运行，无法停止 Dify 容器。\r\n" +
                    TrimCommandOutput(engine.Output, 1500);
                return false;
            }

            CommandResult compose = RunCommand(
                _dockerExe,
                "compose stop",
                _difyComposeRoot,
                180
            );
            AppendDifyLog(
                "docker compose stop" +
                "\r\n退出码：" + compose.ExitCode +
                (compose.TimedOut ? "（超时）" : string.Empty) + "\r\n" +
                compose.Output
            );
            if (compose.ExitCode != 0 || compose.TimedOut)
            {
                error =
                    "docker compose stop 执行失败（退出码 " + compose.ExitCode + "）。\r\n" +
                    TrimCommandOutput(compose.Output, 2500);
                return false;
            }

            DateTime deadline = DateTime.Now.AddSeconds(30);
            while (DateTime.Now < deadline)
            {
                if (!PortHelper.IsListening(80))
                    return true;
                Thread.Sleep(500);
            }
            error = "Dify 容器已执行停止命令，但端口 80 仍在监听。";
            return false;
        }

        private bool WaitForDockerEngine(int seconds, out string error)
        {
            DateTime deadline = DateTime.Now.AddSeconds(seconds);
            CommandResult last = null;
            while (DateTime.Now < deadline)
            {
                last = RunCommand(
                    _dockerExe,
                    "info --format \"{{.ServerVersion}}\"",
                    _difyComposeRoot,
                    15
                );
                if (last.ExitCode == 0)
                {
                    error = string.Empty;
                    return true;
                }
                Thread.Sleep(3000);
            }

            error =
                "等待 Docker 引擎就绪超时（" + seconds + " 秒）。\r\n" +
                "请检查 Docker Desktop 是否提示 WSL、虚拟化或磁盘空间错误。" +
                (last == null ? string.Empty : "\r\n" + TrimCommandOutput(last.Output, 2000));
            return false;
        }

        private bool WaitForDifyWeb(int seconds, out string error)
        {
            DateTime deadline = DateTime.Now.AddSeconds(seconds);
            DateTime nextLog = DateTime.Now;
            string lastReason = "尚未收到响应";
            while (DateTime.Now < deadline)
            {
                string reason;
                if (IsDifyWebReady(out reason))
                {
                    AppendDifyLog("Dify Web 已就绪：" + reason);
                    error = string.Empty;
                    return true;
                }
                lastReason = reason;
                if (DateTime.Now >= nextLog)
                {
                    AppendDifyLog("等待 Dify Web：" + reason);
                    nextLog = DateTime.Now.AddSeconds(10);
                }
                Thread.Sleep(1500);
            }

            error =
                "等待 Dify Web 就绪超时（" + seconds + " 秒）。\r\n" +
                "最后探测结果：" + lastReason;
            return false;
        }

        private static bool IsDifyWebReady()
        {
            string reason;
            return IsDifyWebReady(out reason);
        }

        private static bool IsDifyWebReady(out string reason)
        {
            reason = string.Empty;
            HttpWebRequest request = null;
            try
            {
                request = (HttpWebRequest)WebRequest.Create("http://127.0.0.1/");
                request.Method = "GET";
                request.Timeout = 3000;
                request.ReadWriteTimeout = 3000;
                request.AllowAutoRedirect = true;
                request.UserAgent = "ScenicGuideLauncher/1.0";

                IAsyncResult pending = request.BeginGetResponse(null, null);
                if (!pending.AsyncWaitHandle.WaitOne(5000))
                {
                    request.Abort();
                    reason = "HTTP 请求超过 5 秒";
                    return false;
                }
                try
                {
                    using (HttpWebResponse response = (HttpWebResponse)request.EndGetResponse(pending))
                    {
                        int status = (int)response.StatusCode;
                        reason = "HTTP " + status;
                        return status >= 200 && status < 400;
                    }
                }
                finally
                {
                    pending.AsyncWaitHandle.Close();
                }
            }
            catch (WebException ex)
            {
                reason = "WebException " + ex.Status + "：" + ex.Message;
                HttpWebResponse response = ex.Response as HttpWebResponse;
                if (response != null)
                {
                    int status = (int)response.StatusCode;
                    reason = "HTTP " + status;
                    response.Dispose();
                    return status >= 200 && status < 400;
                }
                return false;
            }
            catch (Exception ex)
            {
                if (request != null)
                    request.Abort();
                reason = ex.GetType().Name + "：" + ex.Message;
                return false;
            }
        }

        private static CommandResult RunCommand(
            string executable,
            string arguments,
            string workingDirectory,
            int timeoutSeconds
        )
        {
            CommandResult result = new CommandResult();
            StringBuilder output = new StringBuilder();
            object outputLock = new object();
            try
            {
                ProcessStartInfo info = new ProcessStartInfo();
                info.FileName = executable;
                info.Arguments = arguments;
                info.WorkingDirectory = workingDirectory;
                info.UseShellExecute = false;
                info.CreateNoWindow = true;
                info.WindowStyle = ProcessWindowStyle.Hidden;
                info.RedirectStandardOutput = true;
                info.RedirectStandardError = true;
                info.StandardOutputEncoding = Encoding.UTF8;
                info.StandardErrorEncoding = Encoding.UTF8;

                using (Process process = new Process())
                {
                    process.StartInfo = info;
                    DataReceivedEventHandler append = delegate(object sender, DataReceivedEventArgs e)
                    {
                        if (e.Data == null)
                            return;
                        lock (outputLock)
                            output.AppendLine(e.Data);
                    };
                    process.OutputDataReceived += append;
                    process.ErrorDataReceived += append;
                    process.Start();
                    process.BeginOutputReadLine();
                    process.BeginErrorReadLine();

                    if (!process.WaitForExit(timeoutSeconds * 1000))
                    {
                        result.TimedOut = true;
                        KillTree(process.Id);
                        process.WaitForExit(5000);
                    }
                    else
                    {
                        process.WaitForExit();
                    }
                    result.ExitCode = process.HasExited ? process.ExitCode : -1;
                }
            }
            catch (Exception ex)
            {
                result.ExitCode = -1;
                lock (outputLock)
                    output.AppendLine(ex.Message);
            }
            lock (outputLock)
                result.Output = output.ToString().Trim();
            return result;
        }

        private static string TrimCommandOutput(string value, int maxLength)
        {
            if (string.IsNullOrEmpty(value))
                return "命令未返回输出。";
            if (value.Length <= maxLength)
                return value;
            return value.Substring(value.Length - maxLength);
        }

        private void AppendDifyLog(string text)
        {
            try
            {
                File.AppendAllText(
                    Path.Combine(_logDir, "console-dify.log"),
                    "\r\n===== " + DateTime.Now.ToString("yyyy-MM-dd HH:mm:ss") + " =====\r\n" +
                    text + "\r\n",
                    new UTF8Encoding(true)
                );
            }
            catch
            {
            }
        }

        private Process LaunchService(string name, string executable, string arguments, string workingDirectory, out string error)
        {
            error = string.Empty;
            string logPath = Path.Combine(_logDir, "console-" + name + ".log");
            try
            {
                File.AppendAllText(
                    logPath,
                    "\r\n===== " + DateTime.Now.ToString("yyyy-MM-dd HH:mm:ss") + " 启动 " + name + " =====\r\n" +
                    executable + " " + arguments + "\r\n",
                    new UTF8Encoding(true)
                );

                string commandLine =
                    Quote(executable) + " " + arguments +
                    " >> " + Quote(logPath) + " 2>&1";
                string commandShell = Environment.GetEnvironmentVariable("ComSpec");
                if (string.IsNullOrEmpty(commandShell))
                    commandShell = "cmd.exe";

                ProcessStartInfo info = new ProcessStartInfo();
                info.FileName = commandShell;
                info.Arguments = "/d /s /c \"" + commandLine + "\"";
                info.WorkingDirectory = workingDirectory;
                info.UseShellExecute = false;
                info.CreateNoWindow = true;
                info.WindowStyle = ProcessWindowStyle.Hidden;
                info.EnvironmentVariables["PYTHONUNBUFFERED"] = "1";
                info.EnvironmentVariables["PYTHONIOENCODING"] = "utf-8";
                info.EnvironmentVariables["PYTHONUTF8"] = "1";

                Process process = new Process();
                process.StartInfo = info;
                process.Start();
                lock (_launchLock)
                    _launched[name == "backend" ? 8000 : name == "avatar" ? 12393 : 5174] = process;
                return process;
            }
            catch (Exception ex)
            {
                error = "启动 " + name + " 时发生错误：\r\n" + ex.Message;
                return null;
            }
        }

        private bool WaitForPort(int port, Process process, int seconds, out string error)
        {
            DateTime deadline = DateTime.Now.AddSeconds(seconds);
            while (DateTime.Now < deadline)
            {
                if (PortHelper.IsListening(port))
                {
                    error = string.Empty;
                    return true;
                }
                if (process != null && process.HasExited)
                {
                    error = "服务进程已退出，退出码 " + process.ExitCode + "。\r\n" + ReadLogTail("console-" + PortToServiceName(port) + ".log", 16);
                    return false;
                }
                Thread.Sleep(350);
            }

            error = "等待端口 " + port + " 超时。\r\n" + ReadLogTail("console-" + PortToServiceName(port) + ".log", 16);
            return false;
        }

        private bool StopPort(int port)
        {
            Process wrapped = null;
            lock (_launchLock)
            {
                if (_launched.ContainsKey(port))
                {
                    wrapped = _launched[port];
                    _launched.Remove(port);
                }
            }

            if (wrapped != null && !wrapped.HasExited)
                KillTree(wrapped.Id);

            int? listenerPid = PortHelper.GetListenerPid(port);
            if (listenerPid.HasValue)
                KillTree(listenerPid.Value);

            DateTime deadline = DateTime.Now.AddSeconds(12);
            while (DateTime.Now < deadline)
            {
                if (!PortHelper.IsListening(port))
                    return true;
                Thread.Sleep(250);
            }

            listenerPid = PortHelper.GetListenerPid(port);
            if (listenerPid.HasValue)
                KillTree(listenerPid.Value);

            deadline = DateTime.Now.AddSeconds(5);
            while (DateTime.Now < deadline)
            {
                if (!PortHelper.IsListening(port))
                    return true;
                Thread.Sleep(250);
            }
            return false;
        }

        private static bool KillTree(int pid)
        {
            try
            {
                ProcessStartInfo info = new ProcessStartInfo();
                info.FileName = "taskkill.exe";
                info.Arguments = "/PID " + pid + " /T /F";
                info.UseShellExecute = false;
                info.CreateNoWindow = true;
                info.WindowStyle = ProcessWindowStyle.Hidden;
                using (Process process = Process.Start(info))
                {
                    if (process != null)
                        process.WaitForExit(5000);
                }
                return true;
            }
            catch
            {
                return false;
            }
        }

        private void RefreshStatus(bool immediate)
        {
            if (IsDisposed)
                return;

            bool backend = PortHelper.IsListening(8000);
            bool avatar = PortHelper.IsListening(12393);
            bool admin = PortHelper.IsListening(5174);
            bool dify = PortHelper.IsListening(80);

            _backendRow.SetRunning(backend);
            _avatarRow.SetRunning(avatar);
            _adminRow.SetRunning(admin);
            _difyRow.SetRunning(dify);

            if (!_busy)
            {
                _avatarSwitch.SetChecked(avatar);
                _avatarState.Text = avatar
                    ? "● 数字人正在运行，页面可以打开"
                    : "○ 数字人已关闭，点击右侧开关启动";
                _avatarState.ForeColor = avatar
                    ? Color.FromArgb(5, 150, 105)
                    : Color.FromArgb(100, 116, 139);
                _footerStatus.Text = "知识服务 " + (backend ? "运行中" : "已停止") +
                    "   |   数字人 " + (avatar ? "运行中" : "已停止") +
                    "   |   管理后台 " + (admin ? "运行中" : "已停止") +
                    "   |   Dify " + (dify ? "运行中" : "已停止");
            }

            if (!_busy)
            {
                _startAllButton.Enabled = !(backend && avatar && admin && dify);
                _stopAllButton.Enabled = backend || avatar || admin || dify;
            }
        }

        private void SetBusy(bool busy, string message)
        {
            _busy = busy;
            _avatarSwitch.Enabled = !busy;
            _backendRow.SetBusy(busy);
            _avatarRow.SetBusy(busy);
            _adminRow.SetBusy(busy);
            _difyRow.SetBusy(busy);
            _startAllButton.Enabled = !busy;
            _stopAllButton.Enabled = !busy;
            _busyLabel.Text = busy ? message : string.Empty;
            if (!busy && !string.IsNullOrEmpty(message))
                _footerStatus.Text = message;
            Cursor = busy ? Cursors.WaitCursor : Cursors.Default;
            if (busy)
            {
                _avatarState.Text = "◌ " + message;
                _avatarState.ForeColor = Color.FromArgb(217, 119, 6);
            }
        }

        private void ShowFailure(string title, string detail, string logPath)
        {
            string logTail = ReadLogTail(Path.GetFileName(logPath), 12);
            string message = string.IsNullOrEmpty(detail) ? "未知错误。" : detail;
            if (!string.IsNullOrEmpty(logTail))
                message += "\r\n\r\n最近日志：\r\n" + logTail;
            MessageBox.Show(message, title, MessageBoxButtons.OK, MessageBoxIcon.Error);
        }

        private string ReadLogTail(string fileName, int lineCount)
        {
            string path = Path.Combine(_logDir, fileName);
            if (!File.Exists(path))
                return string.Empty;

            try
            {
                List<string> lines = new List<string>();
                using (FileStream stream = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.ReadWrite))
                using (StreamReader reader = new StreamReader(stream, Encoding.UTF8, true))
                {
                    string line;
                    while ((line = reader.ReadLine()) != null)
                    {
                        lines.Add(line);
                        if (lines.Count > lineCount)
                            lines.RemoveAt(0);
                    }
                }
                return string.Join("\r\n", lines.ToArray());
            }
            catch
            {
                return string.Empty;
            }
        }

        private static string PortToServiceName(int port)
        {
            if (port == 8000)
                return "backend";
            if (port == 12393)
                return "avatar";
            if (port == 80)
                return "dify";
            return "admin";
        }

        private static string FindDockerExecutable()
        {
            string onPath = FindOnPath("docker.exe");
            if (!string.IsNullOrEmpty(onPath))
                return onPath;

            string fallback = Path.Combine(
                Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles),
                "Docker",
                "Docker",
                "resources",
                "bin",
                "docker.exe"
            );
            return File.Exists(fallback) ? fallback : string.Empty;
        }

        private static string FindDockerDesktopExecutable(string dockerExe)
        {
            if (!string.IsNullOrEmpty(dockerExe))
            {
                string bin = Path.GetDirectoryName(dockerExe);
                if (!string.IsNullOrEmpty(bin))
                {
                    string fromCli = Path.GetFullPath(
                        Path.Combine(bin, "..", "..", "Docker Desktop.exe")
                    );
                    if (File.Exists(fromCli))
                        return fromCli;
                }
            }

            string fallback = Path.Combine(
                Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles),
                "Docker",
                "Docker",
                "Docker Desktop.exe"
            );
            return File.Exists(fallback) ? fallback : string.Empty;
        }

        private static string FindOnPath(string fileName)
        {
            string path = Environment.GetEnvironmentVariable("PATH");
            if (!string.IsNullOrEmpty(path))
            {
                string[] parts = path.Split(';');
                for (int i = 0; i < parts.Length; i++)
                {
                    try
                    {
                        string candidate = Path.Combine(parts[i].Trim(), fileName);
                        if (File.Exists(candidate))
                            return candidate;
                    }
                    catch
                    {
                    }
                }
            }

            string fallback = Path.Combine(
                Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles),
                "nodejs",
                fileName
            );
            return File.Exists(fallback) ? fallback : string.Empty;
        }

        private static string Quote(string value)
        {
            return "\"" + value.Replace("\"", "\\\"") + "\"";
        }

        private static void OpenUrl(string url)
        {
            try
            {
                ProcessStartInfo info = new ProcessStartInfo();
                info.FileName = url;
                info.UseShellExecute = true;
                Process.Start(info);
            }
            catch (Exception ex)
            {
                MessageBox.Show(
                    "无法打开浏览器：\r\n" + ex.Message + "\r\n\r\n请手动访问：\r\n" + url,
                    "打开页面失败",
                    MessageBoxButtons.OK,
                    MessageBoxIcon.Warning
                );
            }
        }

        private void OpenLogs()
        {
            try
            {
                Process.Start("explorer.exe", _logDir);
            }
            catch (Exception ex)
            {
                MessageBox.Show("无法打开日志目录：\r\n" + ex.Message, "错误", MessageBoxButtons.OK, MessageBoxIcon.Error);
            }
        }

        private sealed class CommandResult
        {
            public int ExitCode;
            public bool TimedOut;
            public string Output = string.Empty;
        }
    }

    internal sealed class ServiceRow : RoundedPanel
    {
        private readonly Label _status;
        private readonly Button _action;
        private readonly Button _open;
        private readonly StatusDot _dot;
        private readonly Color _accent;

        public event EventHandler ActionClicked;
        public event EventHandler OpenClicked;

        public ServiceRow(string name, string description, int port, Color accent)
        {
            _accent = accent;
            Height = 78;
            BorderColor = Color.FromArgb(226, 232, 240);
            Radius = 14;
            BackColor = Color.White;

            _dot = new StatusDot();
            _dot.SetBounds(22, 31, 12, 12);
            Controls.Add(_dot);

            Label nameLabel = new Label();
            nameLabel.Text = name;
            nameLabel.Font = new Font("Microsoft YaHei UI", 11F, FontStyle.Bold, GraphicsUnit.Point);
            nameLabel.ForeColor = Color.FromArgb(30, 41, 59);
            nameLabel.BackColor = Color.Transparent;
            nameLabel.SetBounds(46, 14, 250, 24);
            Controls.Add(nameLabel);

            Label descriptionLabel = new Label();
            descriptionLabel.Text = description;
            descriptionLabel.Font = new Font("Microsoft YaHei UI", 8.3F, FontStyle.Regular, GraphicsUnit.Point);
            descriptionLabel.ForeColor = Color.FromArgb(100, 116, 139);
            descriptionLabel.BackColor = Color.Transparent;
            descriptionLabel.SetBounds(46, 40, 400, 20);
            Controls.Add(descriptionLabel);

            _status = new Label();
            _status.Text = "检测中";
            _status.Font = new Font("Microsoft YaHei UI", 8.5F, FontStyle.Bold, GraphicsUnit.Point);
            _status.ForeColor = Color.FromArgb(100, 116, 139);
            _status.BackColor = Color.Transparent;
            _status.TextAlign = ContentAlignment.MiddleRight;
            _status.SetBounds(456, 28, 92, 22);
            Controls.Add(_status);

            _action = new Button();
            _action.Text = "启动";
            _action.Font = new Font("Microsoft YaHei UI", 8.8F, FontStyle.Bold, GraphicsUnit.Point);
            _action.FlatStyle = FlatStyle.Flat;
            _action.FlatAppearance.BorderSize = 0;
            _action.BackColor = Color.FromArgb(241, 245, 249);
            _action.ForeColor = Color.FromArgb(51, 65, 85);
            _action.Cursor = Cursors.Hand;
            _action.UseVisualStyleBackColor = false;
            _action.SetBounds(558, 22, 86, 34);
            _action.Click += delegate
            {
                EventHandler handler = ActionClicked;
                if (handler != null)
                    handler(this, EventArgs.Empty);
            };
            Controls.Add(_action);

            _open = new Button();
            _open.Text = "打开";
            _open.Font = new Font("Microsoft YaHei UI", 8.8F, FontStyle.Bold, GraphicsUnit.Point);
            _open.FlatStyle = FlatStyle.Flat;
            _open.FlatAppearance.BorderSize = 0;
            _open.BackColor = accent;
            _open.ForeColor = Color.White;
            _open.Cursor = Cursors.Hand;
            _open.UseVisualStyleBackColor = false;
            _open.SetBounds(654, 22, 86, 34);
            _open.Click += delegate
            {
                EventHandler handler = OpenClicked;
                if (handler != null)
                    handler(this, EventArgs.Empty);
            };
            Controls.Add(_open);
        }

        public void SetRunning(bool running)
        {
            _action.Text = running ? "停止" : "启动";
            _action.ForeColor = running ? Color.FromArgb(190, 18, 60) : Color.FromArgb(51, 65, 85);
            _action.BackColor = running ? Color.FromArgb(255, 241, 242) : Color.FromArgb(241, 245, 249);
            _open.Enabled = running;
            _dot.Active = running;
            _status.Text = running ? "● 运行中" : "○ 已停止";
            _status.ForeColor = running ? Color.FromArgb(5, 150, 105) : Color.FromArgb(148, 163, 184);
            Invalidate();
        }

        public void SetBusy(bool busy)
        {
            _action.Enabled = !busy;
            _open.Enabled = !busy && _status.Text != "○ 已停止";
        }
    }

    internal sealed class SwitchControl : Control
    {
        private bool _checked;
        private bool _hover;

        public event EventHandler CheckedChanged;

        public SwitchControl()
        {
            SetStyle(
                ControlStyles.AllPaintingInWmPaint |
                ControlStyles.OptimizedDoubleBuffer |
                ControlStyles.UserPaint |
                ControlStyles.ResizeRedraw,
                true
            );
            Cursor = Cursors.Hand;
            Size = new Size(94, 44);
        }

        public void SetChecked(bool value)
        {
            if (_checked == value)
                return;
            _checked = value;
            Invalidate();
        }

        protected override void OnMouseEnter(EventArgs e)
        {
            _hover = true;
            Invalidate();
            base.OnMouseEnter(e);
        }

        protected override void OnMouseLeave(EventArgs e)
        {
            _hover = false;
            Invalidate();
            base.OnMouseLeave(e);
        }

        protected override void OnMouseClick(MouseEventArgs e)
        {
            base.OnMouseClick(e);
            if (e.Button != MouseButtons.Left || !Enabled)
                return;

            _checked = !_checked;
            Invalidate();
            EventHandler handler = CheckedChanged;
            if (handler != null)
                handler(this, EventArgs.Empty);
        }

        protected override void OnPaint(PaintEventArgs e)
        {
            Graphics graphics = e.Graphics;
            graphics.SmoothingMode = SmoothingMode.AntiAlias;
            graphics.Clear(Parent != null ? Parent.BackColor : Color.White);

            Color track;
            if (!Enabled)
                track = Color.FromArgb(226, 232, 240);
            else if (_checked)
                track = _hover ? Color.FromArgb(5, 150, 105) : Color.FromArgb(16, 185, 129);
            else
                track = _hover ? Color.FromArgb(148, 163, 184) : Color.FromArgb(203, 213, 225);

            Rectangle trackRect = new Rectangle(0, 2, Width - 1, Height - 5);
            using (GraphicsPath path = RoundedRect(trackRect, (Height - 5) / 2))
            using (SolidBrush brush = new SolidBrush(track))
            {
                graphics.FillPath(brush, path);
            }

            int knobSize = Height - 14;
            int knobX = _checked ? Width - knobSize - 7 : 7;
            Rectangle knobRect = new Rectangle(knobX, 7, knobSize, knobSize);
            using (SolidBrush shadow = new SolidBrush(Color.FromArgb(32, 0, 0, 0)))
                graphics.FillEllipse(shadow, knobRect.X + 1, knobRect.Y + 2, knobRect.Width, knobRect.Height);
            using (SolidBrush knob = new SolidBrush(Color.White))
                graphics.FillEllipse(knob, knobRect);
        }

        private static GraphicsPath RoundedRect(Rectangle bounds, int radius)
        {
            int diameter = radius * 2;
            GraphicsPath path = new GraphicsPath();
            path.AddArc(bounds.X, bounds.Y, diameter, diameter, 180, 90);
            path.AddArc(bounds.Right - diameter, bounds.Y, diameter, diameter, 270, 90);
            path.AddArc(bounds.Right - diameter, bounds.Bottom - diameter, diameter, diameter, 0, 90);
            path.AddArc(bounds.X, bounds.Bottom - diameter, diameter, diameter, 90, 90);
            path.CloseFigure();
            return path;
        }
    }

    internal class RoundedPanel : Panel
    {
        public int Radius { get; set; }
        public Color BorderColor { get; set; }

        public RoundedPanel()
        {
            Radius = 14;
            BorderColor = Color.FromArgb(226, 232, 240);
            SetStyle(
                ControlStyles.AllPaintingInWmPaint |
                ControlStyles.OptimizedDoubleBuffer |
                ControlStyles.UserPaint |
                ControlStyles.ResizeRedraw,
                true
            );
        }

        protected override void OnPaintBackground(PaintEventArgs e)
        {
            e.Graphics.SmoothingMode = SmoothingMode.AntiAlias;
            e.Graphics.Clear(Parent != null ? Parent.BackColor : Color.FromArgb(244, 247, 251));

            Rectangle rect = new Rectangle(0, 0, Width - 1, Height - 1);
            using (GraphicsPath path = RoundedRect(rect, Radius))
            using (SolidBrush fill = new SolidBrush(BackColor))
            using (Pen border = new Pen(BorderColor))
            {
                e.Graphics.FillPath(fill, path);
                e.Graphics.DrawPath(border, path);
            }
        }

        private static GraphicsPath RoundedRect(Rectangle bounds, int radius)
        {
            int diameter = Math.Min(radius * 2, Math.Min(bounds.Width, bounds.Height));
            GraphicsPath path = new GraphicsPath();
            path.AddArc(bounds.X, bounds.Y, diameter, diameter, 180, 90);
            path.AddArc(bounds.Right - diameter, bounds.Y, diameter, diameter, 270, 90);
            path.AddArc(bounds.Right - diameter, bounds.Bottom - diameter, diameter, diameter, 0, 90);
            path.AddArc(bounds.X, bounds.Bottom - diameter, diameter, diameter, 90, 90);
            path.CloseFigure();
            return path;
        }
    }

    internal sealed class GradientHeader : Panel
    {
        public GradientHeader()
        {
            SetStyle(
                ControlStyles.AllPaintingInWmPaint |
                ControlStyles.OptimizedDoubleBuffer |
                ControlStyles.UserPaint |
                ControlStyles.ResizeRedraw,
                true
            );
        }

        protected override void OnPaintBackground(PaintEventArgs e)
        {
            Rectangle rect = ClientRectangle;
            if (rect.Width <= 0 || rect.Height <= 0)
                return;

            using (LinearGradientBrush brush = new LinearGradientBrush(
                rect,
                Color.FromArgb(15, 118, 110),
                Color.FromArgb(30, 64, 175),
                20F
            ))
            {
                e.Graphics.FillRectangle(brush, rect);
            }

            e.Graphics.SmoothingMode = SmoothingMode.AntiAlias;
            using (SolidBrush glow = new SolidBrush(Color.FromArgb(22, 255, 255, 255)))
            {
                e.Graphics.FillEllipse(glow, Width - 180, -60, 220, 220);
                e.Graphics.FillEllipse(glow, Width - 280, 60, 120, 120);
            }
        }
    }

    internal sealed class StatusDot : Control
    {
        private bool _active;

        public bool Active
        {
            get { return _active; }
            set
            {
                _active = value;
                Invalidate();
            }
        }

        public StatusDot()
        {
            SetStyle(
                ControlStyles.AllPaintingInWmPaint |
                ControlStyles.OptimizedDoubleBuffer |
                ControlStyles.UserPaint |
                ControlStyles.ResizeRedraw,
                true
            );
            Size = new Size(12, 12);
        }

        protected override void OnPaint(PaintEventArgs e)
        {
            e.Graphics.SmoothingMode = SmoothingMode.AntiAlias;
            e.Graphics.Clear(Parent != null ? Parent.BackColor : Color.White);
            Color color = _active ? Color.FromArgb(16, 185, 129) : Color.FromArgb(203, 213, 225);
            using (SolidBrush brush = new SolidBrush(color))
                e.Graphics.FillEllipse(brush, 1, 1, Width - 3, Height - 3);
        }
    }

    internal static class PortHelper
    {
        public static bool IsListening(int port)
        {
            try
            {
                IPGlobalProperties properties = IPGlobalProperties.GetIPGlobalProperties();
                TcpConnectionInformation[] connections = properties.GetActiveTcpConnections();
                for (int i = 0; i < connections.Length; i++)
                {
                    if (connections[i].LocalEndPoint.Port == port &&
                        connections[i].State == TcpState.Listen)
                        return true;
                }

                IPEndPoint[] listeners = properties.GetActiveTcpListeners();
                for (int i = 0; i < listeners.Length; i++)
                {
                    if (listeners[i].Port == port)
                        return true;
                }
                return false;
            }
            catch
            {
                return false;
            }
        }

        public static int? GetListenerPid(int port)
        {
            try
            {
                ProcessStartInfo info = new ProcessStartInfo();
                info.FileName = "netstat.exe";
                info.Arguments = "-ano";
                info.UseShellExecute = false;
                info.CreateNoWindow = true;
                info.WindowStyle = ProcessWindowStyle.Hidden;
                info.RedirectStandardOutput = true;
                info.StandardOutputEncoding = Encoding.ASCII;

                using (Process process = Process.Start(info))
                {
                    if (process == null)
                        return null;
                    string output = process.StandardOutput.ReadToEnd();
                    process.WaitForExit(5000);

                    Regex pattern = new Regex(
                        @"^\s*TCP\s+\S+:" + port + @"\s+\S+\s+LISTENING\s+(\d+)\s*$",
                        RegexOptions.IgnoreCase | RegexOptions.Multiline
                    );
                    Match match = pattern.Match(output);
                    if (match.Success)
                    {
                        int pid;
                        if (int.TryParse(match.Groups[1].Value, out pid))
                            return pid;
                    }
                }
            }
            catch
            {
            }
            return null;
        }
    }
}
