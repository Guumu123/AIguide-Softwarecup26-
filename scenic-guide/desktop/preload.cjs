/**
 * 预加载脚本：只向渲染进程暴露必要能力，不直接开放 Node。
 */
const { contextBridge, ipcRenderer } = require('electron');

contextBridge.exposeInMainWorld('scenicDesktop', {
  isDesktop: true,
  apiBase: 'http://127.0.0.1:8000',
  servicesStatus: () => ipcRenderer.invoke('services:status'),
  servicesStart: (key) => ipcRenderer.invoke('services:start', key),
  servicesStop: (key) => ipcRenderer.invoke('services:stop', key),
  openEdge: (url) => ipcRenderer.invoke('services:open-edge', url),
  writeAudit: (payload) => ipcRenderer.invoke('audit:write', payload),
  info: () => ipcRenderer.invoke('app:info')
});

contextBridge.exposeInMainWorld('__SCENIC_API_BASE__', 'http://127.0.0.1:8000');
