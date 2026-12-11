/**
 * 景区导览数字人后台 · Electron 主进程
 *
 * 职责：
 *   1. 用自定义 app:// 协议加载管理后台构建产物，避免以网址形式对外暴露；
 *   2. 承载原桌面控制台的服务管理能力（知识网关 8000、数字人 12393、Dify 80）；
 *   3. 用系统 Edge 打开数字人页面；
 *   4. 把服务启停等操作写进管理端审计日志。
 */
const { app, BrowserWindow, protocol, net, ipcMain, shell, dialog } = require('electron');
const { spawn } = require('node:child_process');
const fs = require('node:fs');
const net2 = require('node:net');
const path = require('node:path');

// 启动器会用 --project-root 指向项目根目录；开发模式下自动推断。
function argValue(name) {
  const prefix = '--' + name + '=';
  const hit = process.argv.find((item) => item.startsWith(prefix));
  return hit ? hit.slice(prefix.length).replace(/^"|"$/g, '') : '';
}

const ROOT = argValue('project-root') || path.resolve(__dirname, '..', '..');
const RENDERER_DIST = path.join(ROOT, 'scenic-guide', 'admin', 'dist');
const BACKEND_ROOT = path.join(ROOT, 'scenic-guide', 'backend');
const AVATAR_ROOT = path.join(ROOT, 'digital-human');
const DIFY_ROOT = path.join(ROOT, 'scenic-guide', 'infra', 'dify', 'docker');
const LOG_DIR = path.join(ROOT, 'logs');
const API_BASE = 'http://127.0.0.1:8000';

const SERVICES = {
  backend: { key: 'backend', name: '知识网关', port: 8000, desc: '景区知识检索与 OpenAI 兼容接口' },
  avatar: { key: 'avatar', name: '数字人', port: 12393, desc: 'Live2D 皮套、语音对话与字幕' },
  dify: { key: 'dify', name: 'Dify 知识库', port: 80, desc: '文档解析、混合检索与引用' }
};

const MIME = {
  '.html': 'text/html; charset=utf-8',
  '.js': 'text/javascript; charset=utf-8',
  '.mjs': 'text/javascript; charset=utf-8',
  '.css': 'text/css; charset=utf-8',
  '.json': 'application/json; charset=utf-8',
  '.svg': 'image/svg+xml',
  '.png': 'image/png',
  '.jpg': 'image/jpeg',
  '.jpeg': 'image/jpeg',
  '.gif': 'image/gif',
  '.ico': 'image/x-icon',
  '.woff': 'font/woff',
  '.woff2': 'font/woff2',
  '.ttf': 'font/ttf',
  '.map': 'application/json; charset=utf-8'
};

let mainWindow = null;
const children = new Map();

// 必须早于 app ready 注册：让 app:// 成为标准且安全的协议，
// 否则页面 origin 会退化成 null，脚本与样式会被 CORS 拦掉。
protocol.registerSchemesAsPrivileged([
  {
    scheme: 'app',
    privileges: {
      standard: true,
      secure: true,
      supportFetchAPI: true,
      corsEnabled: true,
      stream: true
    }
  }
]);

// ---------------------------------------------------------------- 工具函数
function portOpen(port) {
  return new Promise((resolve) => {
    const socket = net2.connect({ host: '127.0.0.1', port }, () => {
      socket.destroy();
      resolve(true);
    });
    socket.on('error', () => resolve(false));
    socket.setTimeout(1500, () => {
      socket.destroy();
      resolve(false);
    });
  });
}

function logPath(name) {
  if (!fs.existsSync(LOG_DIR)) fs.mkdirSync(LOG_DIR, { recursive: true });
  return path.join(LOG_DIR, 'console-' + name + '.log');
}

function trace(message) {
  // 关键节点写日志，答辩现场排查启动问题时能直接看 logs/console-electron.log。
  const line = new Date().toISOString() + ' ' + message;
  console.log(line);
  try {
    appendLog('electron', line);
  } catch (error) {
    console.error('写 electron 日志失败', error);
  }
}

function appendLog(name, text) {
  try {
    fs.appendFileSync(logPath(name), text + '\r\n', 'utf8');
  } catch (error) {
    console.error('写日志失败', error);
  }
}

function waitForPort(port, timeoutMs) {
  const deadline = Date.now() + timeoutMs;
  return new Promise((resolve) => {
    const tick = async () => {
      if (await portOpen(port)) return resolve(true);
      if (Date.now() > deadline) return resolve(false);
      setTimeout(tick, 400);
    };
    tick();
  });
}

function spawnService(name, executable, args, cwd) {
  const stdout = fs.openSync(logPath(name), 'a');
  const child = spawn(executable, args, {
    cwd,
    detached: false,
    windowsHide: true,
    env: { ...process.env, PYTHONUNBUFFERED: '1', PYTHONIOENCODING: 'utf-8', PYTHONUTF8: '1' }
  });
  child.stdout && child.stdout.pipe(fs.createWriteStream(logPath(name), { flags: 'a' }));
  child.stderr && child.stderr.pipe(fs.createWriteStream(logPath(name), { flags: 'a' }));
  child.on('exit', (code) => {
    appendLog(name, '进程退出，退出码 ' + code);
    children.delete(name);
  });
  children.set(name, child);
  return child;
}

function killPort(port) {
  return new Promise((resolve) => {
    const cmd = 'netstat -ano | findstr :' + port + ' | findstr LISTENING';
    spawn('cmd.exe', ['/d', '/s', '/c', cmd], { windowsHide: true })
      .on('close', (code, stdout) => {
        const pids = new Set();
        String(stdout || '')
          .split(/\r?\n/)
          .map((line) => {
            const parts = line.trim().split(/\s+/);
            return parts.length ? parts[parts.length - 1] : '';
          })
          .filter((pid) => /^\d+$/.test(pid))
          .forEach((pid) => pids.add(pid));
        if (!pids.size) return resolve(false);
        pids.forEach((pid) => {
          spawn('taskkill', ['/PID', pid, '/T', '/F'], { windowsHide: true });
        });
        setTimeout(() => resolve(true), 1200);
      });
  });
}

// ---------------------------------------------------------------- 服务管理
async function serviceStatus() {
  const items = [];
  for (const key of Object.keys(SERVICES)) {
    const meta = SERVICES[key];
    items.push({ ...meta, running: await portOpen(meta.port) });
  }
  return items;
}

function resolveBackendPython() {
  // 依次尝试：命令行指定、项目虚拟环境、系统 PATH 上的 python。
  const explicit = argValue('backend-python');
  if (explicit && fs.existsSync(explicit)) {
    return explicit;
  }
  const venv = path.join(BACKEND_ROOT, '.venv', 'Scripts', 'python.exe');
  if (fs.existsSync(venv)) {
    return venv;
  }
  const local = path.join(BACKEND_ROOT, '.venv', 'bin', 'python');
  if (fs.existsSync(local)) {
    return local;
  }
  for (const name of ['python', 'python3']) {
    const found = findOnPath(name);
    if (found) {
      return found;
    }
  }
  return '';
}

function findOnPath(name) {
  const entries = (process.env.PATH || '').split(path.delimiter);
  const suffixes = process.platform === 'win32' ? ['.exe', '.cmd', ''] : [''];
  for (const entry of entries) {
    if (!entry) continue;
    for (const suffix of suffixes) {
      const candidate = path.join(entry, name + suffix);
      if (fs.existsSync(candidate)) {
        return candidate;
      }
    }
  }
  return '';
}

async function startService(key) {
  const meta = SERVICES[key];
  if (!meta) return { ok: false, message: '未知服务' };
  if (await portOpen(meta.port)) return { ok: true, message: meta.name + ' 已在运行', running: true };

  try {
    if (key === 'backend') {
      const python = resolveBackendPython();
      if (!python) {
        return {
          ok: false,
          message: '找不到可用的 Python 解释器：请在 scenic-guide\\backend 执行 python -m venv .venv 并安装依赖，或用 --backend-python 指定。'
        };
      }
      spawnService('backend', python, ['-m', 'uvicorn', 'app.main:app', '--app-dir', BACKEND_ROOT,
        '--host', '127.0.0.1', '--port', '8000'], BACKEND_ROOT);
    } else if (key === 'avatar') {
      const python = path.join(AVATAR_ROOT, '.venv', 'Scripts', 'python.exe');
      if (!fs.existsSync(python)) {
        return { ok: false, message: '缺少数字人虚拟环境：' + python };
      }
      spawnService('avatar', python, ['run_server.py'], AVATAR_ROOT);
    } else if (key === 'dify') {
      const compose = path.join(DIFY_ROOT, 'docker-compose.yaml');
      if (!fs.existsSync(compose)) {
        return { ok: false, message: '缺少 Dify Compose 文件：' + compose };
      }
      spawnService('dify', 'cmd.exe', ['/d', '/s', '/c', 'docker compose up -d'], DIFY_ROOT);
    }
  } catch (error) {
    return { ok: false, message: '启动失败：' + error.message };
  }

  const ready = await waitForPort(meta.port, key === 'avatar' ? 120000 : 60000);
  return ready
    ? { ok: true, message: meta.name + ' 已启动', running: true }
    : { ok: false, message: meta.name + ' 启动超时，请查看 logs 目录的日志' };
}

// 桌面应用强依赖本机知识网关：启动时若 8000 未监听，自动拉起并等待就绪。
// 否则首次启动会卡在登录页——登录页取不到鉴权状态，而运行控制页又在登录之后。
async function ensureBackendReady() {
  const meta = SERVICES.backend;
  if (await portOpen(meta.port)) {
    trace('知识网关已在运行（端口 ' + meta.port + '），跳过自动启动');
    return;
  }
  trace('未检测到知识网关，正在自动启动…');
  const result = await startService('backend');
  trace('知识网关自动启动结果：' + result.message);
}

async function stopService(key) {
  const meta = SERVICES[key];
  if (!meta) return { ok: false, message: '未知服务' };
  const child = children.get(key);
  if (child && !child.killed) {
    try {
      child.kill();
    } catch (error) {
      /* 忽略：端口兜底处理 */
    }
    children.delete(key);
  }
  await killPort(meta.port);
  return { ok: true, message: meta.name + ' 已停止', running: false };
}

function findEdge() {
  const candidates = [
    'C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe',
    'C:\\Program Files\\Microsoft\\Edge\\Application\\msedge.exe',
    path.join(process.env.LOCALAPPDATA || '', 'Microsoft', 'Edge', 'Application', 'msedge.exe')
  ];
  for (const item of candidates) {
    if (item && fs.existsSync(item)) return item;
  }
  return '';
}

function openInEdge(url) {
  const edge = findEdge();
  if (edge) {
    spawn(edge, [url], { detached: true, windowsHide: true, stdio: 'ignore' }).unref();
    return { ok: true, message: '已用系统 Edge 打开 ' + url };
  }
  shell.openExternal(url);
  return { ok: true, message: '未找到 Edge，已用默认浏览器打开 ' + url };
}

async function writeAudit(token, action, target, detail) {
  if (!token) return { ok: false, message: '未登录' };
  try {
    const response = await fetch(API_BASE + '/api/admin/audit', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', Authorization: 'Bearer ' + token },
      body: JSON.stringify({ action, target: target || null, detail: detail || null })
    });
    return { ok: response.ok, message: response.ok ? '已写入审计日志' : '写入失败 HTTP ' + response.status };
  } catch (error) {
    return { ok: false, message: '写入审计失败：' + error.message };
  }
}

// ---------------------------------------------------------------- 渲染进程
function serveRenderer() {
  protocol.handle('app', async (request) => {
    const url = new URL(request.url);
    let relative = decodeURIComponent(url.pathname);
    if (!relative || relative === '/') relative = '/index.html';
    let target = path.join(RENDERER_DIST, relative);
    const normalized = path.normalize(target);
    if (!normalized.startsWith(RENDERER_DIST)) {
      return new Response('forbidden', { status: 403 });
    }
    if (!fs.existsSync(normalized) || fs.statSync(normalized).isDirectory()) {
      target = path.join(RENDERER_DIST, 'index.html');
    }
    const type = MIME[path.extname(target).toLowerCase()] || 'application/octet-stream';
    const body = fs.readFileSync(target);
    return new Response(body, { status: 200, headers: { 'Content-Type': type } });
  });
}

function createWindow() {
  mainWindow = new BrowserWindow({
    width: 1440,
    height: 920,
    minWidth: 1180,
    minHeight: 720,
    show: false,
    backgroundColor: '#f5f7fa',
    title: '景区导览数字人后台',
    icon: path.join(ROOT, 'demo-launcher', 'digital-human.ico'),
    webPreferences: {
      preload: path.join(__dirname, 'preload.cjs'),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: false
    }
  });

  mainWindow.once('ready-to-show', () => mainWindow.show());
  mainWindow.webContents.on('did-finish-load', () => trace('渲染进程加载完成'));
  mainWindow.webContents.on('did-fail-load', (_event, code, description, url) =>
    trace('渲染进程加载失败 code=' + code + ' ' + description + ' ' + url));
  mainWindow.webContents.on('render-process-gone', (_event, details) =>
    trace('渲染进程退出 ' + JSON.stringify(details)));
  mainWindow.webContents.on('console-message', (_event, level, message) => {
    if (level >= 2) trace('渲染控制台 ' + message);
  });
  trace('开始加载 app://scenic/index.html');
  mainWindow.loadURL('app://scenic/index.html');

  mainWindow.webContents.setWindowOpenHandler(({ url }) => {
    openInEdge(url);
    return { action: 'deny' };
  });
}

app.whenReady().then(() => {
  trace('Electron 已就绪，渲染产物目录：' + RENDERER_DIST);
  if (!fs.existsSync(RENDERER_DIST)) {
    dialog.showErrorBox(
      '缺少前端构建产物',
      '没有找到管理后台构建产物：\r\n\r\n' + RENDERER_DIST +
        '\r\n\r\n请先在 scenic-guide\\admin 执行 npm install 和 npm run build。'
    );
    app.quit();
    return;
  }
  serveRenderer();
  createWindow();

  // 首次启动自动拉起知识网关，登录页随后即可读取鉴权状态。
  ensureBackendReady();

  app.on('activate', () => {
    if (BrowserWindow.getAllWindows().length === 0) createWindow();
  });
});

app.on('window-all-closed', () => {
  children.forEach((child) => {
    try {
      child.kill();
    } catch (error) {
      /* 忽略退出期异常 */
    }
  });
  app.quit();
});

ipcMain.handle('services:status', () => serviceStatus());
ipcMain.handle('services:start', (_event, key) => startService(key));
ipcMain.handle('services:stop', (_event, key) => stopService(key));
ipcMain.handle('services:open-edge', (_event, url) => openInEdge(url));
ipcMain.handle('audit:write', (_event, payload) =>
  writeAudit((payload && payload.token) || '', (payload && payload.action) || '',
    (payload && payload.target) || null, (payload && payload.detail) || null)
);
ipcMain.handle('app:info', () => ({
  apiBase: API_BASE,
  root: ROOT,
  version: app.getVersion(),
  edge: findEdge()
}));
