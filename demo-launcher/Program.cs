using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Threading;
using System.Windows.Forms;

namespace ScenicGuide
{
    /// <summary>
    /// 景区导览数字人后台的启动器。
    ///
    /// 早期版本负责启停知识网关、数字人、管理后台和 Dify 四个服务，
    /// 现在这些能力全部迁入本地桌面应用（scenic-guide/desktop），
    /// 本程序只保留一件事：把本地应用拉起来。
    /// </summary>
    internal static class Program
    {
        internal const string WindowTitle = "景区导览数字人后台";
        internal const string PackagedExeName = "景区导览数字人后台.exe";
        private const string MutexName = "ScenicGuide.Launcher.2026";

        [STAThread]
        private static void Main(string[] args)
        {
            bool created;
            using (Mutex mutex = new Mutex(true, MutexName, out created))
            {
                if (!created)
                {
                    MessageBox.Show(
                        WindowTitle + "启动器已经在运行。",
                        WindowTitle,
                        MessageBoxButtons.OK,
                        MessageBoxIcon.Information);
                    return;
                }

                Application.EnableVisualStyles();
                Application.SetCompatibleTextRenderingDefault(false);
                Application.Run(new LauncherForm());
                mutex.ReleaseMutex();
            }
        }
    }

    internal sealed class LauncherForm : Form
    {
        private readonly string _root = ResolveProjectRoot();
        private readonly Label _status = new Label();
        private readonly TextBox _log = new TextBox();
        private readonly Button _openButton = new Button();

        public LauncherForm()
        {
            Text = Program.WindowTitle;
            StartPosition = FormStartPosition.CenterScreen;
            ClientSize = new Size(620, 340);
            FormBorderStyle = FormBorderStyle.FixedDialog;
            MaximizeBox = false;
            MinimizeBox = true;

            Label title = new Label();
            title.Text = Program.WindowTitle;
            title.Font = new Font("Microsoft YaHei UI", 20F, FontStyle.Bold);
            title.ForeColor = Color.FromArgb(24, 62, 92);
            title.AutoSize = true;
            title.Location = new Point(28, 24);
            Controls.Add(title);

            Label hint = new Label();
            hint.Text = "本机管理员专属的景区导览数字人运营后台。点击下方按钮打开本地应用，数字人页面将在应用内启动。";
            hint.Font = new Font("Microsoft YaHei UI", 9.5F);
            hint.ForeColor = Color.FromArgb(88, 96, 105);
            hint.AutoSize = true;
            hint.Location = new Point(28, 68);
            Controls.Add(hint);

            _status.AutoSize = true;
            _status.Font = new Font("Microsoft YaHei UI", 9.5F, FontStyle.Bold);
            _status.Location = new Point(28, 104);
            Controls.Add(_status);

            _openButton.Text = "打开后台";
            _openButton.Font = new Font("Microsoft YaHei UI", 11F, FontStyle.Bold);
            _openButton.BackColor = Color.FromArgb(24, 108, 168);
            _openButton.ForeColor = Color.White;
            _openButton.FlatStyle = FlatStyle.Flat;
            _openButton.Size = new Size(150, 40);
            _openButton.Location = new Point(28, 136);
            _openButton.Click += delegate { OpenDesktopApp(); };
            Controls.Add(_openButton);

            Button closeButton = new Button();
            closeButton.Text = "关闭";
            closeButton.Size = new Size(90, 40);
            closeButton.Location = new Point(196, 136);
            closeButton.Click += delegate { Close(); };
            Controls.Add(closeButton);

            _log.Multiline = true;
            _log.ReadOnly = true;
            _log.ScrollBars = ScrollBars.Vertical;
            _log.BackColor = Color.FromArgb(246, 248, 250);
            _log.BorderStyle = BorderStyle.FixedSingle;
            _log.Font = new Font("Consolas", 9F);
            _log.Location = new Point(28, 192);
            _log.Size = new Size(564, 118);
            Controls.Add(_log);

            RefreshStatus();

            // 启动器唯一的职责就是打开本地应用：窗口显示后立即拉起，
            // 页面上的按钮只是失败时的重试入口。
            this.Shown += delegate { OpenDesktopApp(); };
        }

        private void RefreshStatus()
        {
            string packaged = PackagedPath();
            if (File.Exists(packaged))
            {
                _status.Text = "状态：已找到本地应用（打包版）";
                _status.ForeColor = Color.FromArgb(36, 130, 74);
                Append("本地应用：" + packaged);
                return;
            }

            string electron = ElectronPath();
            if (File.Exists(electron))
            {
                _status.Text = "状态：已找到本地应用（开发模式）";
                _status.ForeColor = Color.FromArgb(36, 130, 74);
                Append("开发模式启动：" + electron + " " + AppDirectory());
                return;
            }

            _status.Text = "状态：未找到本地应用";
            _status.ForeColor = Color.FromArgb(190, 90, 30);
            Append("请先在 scenic-guide" + Path.DirectorySeparatorChar + "desktop 执行 npm install，再执行 npm run build 或 npm start。");
        }

        private void OpenDesktopApp()
        {
            try
            {
                string packaged = PackagedPath();
                if (File.Exists(packaged))
                {
                    Start(packaged, ProjectRootArgument());
                    Append("已启动打包版后台。");
                    return;
                }

                string electron = ElectronPath();
                if (File.Exists(electron))
                {
                    Start(electron, Quote(AppDirectory()) + " " + ProjectRootArgument());
                    Append("已启动开发模式后台。");
                    return;
                }

                MessageBox.Show(
                    "没有找到本地应用。" + Environment.NewLine + Environment.NewLine +
                    "请先在 scenic-guide" + Path.DirectorySeparatorChar + "desktop 目录执行 npm install 和 npm run build，" +
                    "开发调试也可以直接执行 npm start。",
                    Program.WindowTitle,
                    MessageBoxButtons.OK,
                    MessageBoxIcon.Warning);
            }
            catch (Exception ex)
            {
                Append("启动失败：" + ex.Message);
                MessageBox.Show(
                    "启动本地应用时发生错误：" + Environment.NewLine + Environment.NewLine + ex.Message,
                    Program.WindowTitle,
                    MessageBoxButtons.OK,
                    MessageBoxIcon.Error);
            }
        }

        private static void Start(string fileName, string arguments)
        {
            ProcessStartInfo info = new ProcessStartInfo();
            info.FileName = fileName;
            info.Arguments = arguments;
            info.UseShellExecute = true;
            Process.Start(info);
        }

        private void Append(string line)
        {
            _log.AppendText(line + Environment.NewLine);
        }

        private string PackagedPath()
        {
            return Path.Combine(
                _root, "scenic-guide", "desktop", "dist", "win-unpacked", Program.PackagedExeName);
        }

        private string ElectronPath()
        {
            return Path.Combine(
                _root, "scenic-guide", "desktop", "node_modules", "electron", "dist", "electron.exe");
        }

        private string AppDirectory()
        {
            return Path.Combine(_root, "scenic-guide", "desktop");
        }

        private static string Quote(string value)
        {
            return "\"" + value + "\"";
        }

        private string ProjectRootArgument()
        {
            // 桌面应用需要知道项目根目录，才能定位看板产物与各服务目录。
            return "--project-root=" + Quote(_root);
        }

        private static string ResolveProjectRoot()
        {
            string directory = AppDomain.CurrentDomain.BaseDirectory;
            for (int i = 0; i < 6; i++)
            {
                if (Directory.Exists(Path.Combine(directory, "scenic-guide")))
                    return directory;
                DirectoryInfo parent = Directory.GetParent(directory);
                if (parent == null)
                    break;
                directory = parent.FullName;
            }
            return AppDomain.CurrentDomain.BaseDirectory;
        }
    }
}




