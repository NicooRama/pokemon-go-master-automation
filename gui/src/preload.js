const { contextBridge, ipcRenderer } = require('electron');

const on = (channel) => (cb) => {
  const handler = (_e, payload) => cb(payload);
  ipcRenderer.on(channel, handler);
  return () => ipcRenderer.removeListener(channel, handler);
};

contextBridge.exposeInMainWorld('api', {
  adb: {
    devices: () => ipcRenderer.invoke('adb:devices'),
    pair: (address, code) => ipcRenderer.invoke('adb:pair', address, code),
    connect: (address) => ipcRenderer.invoke('adb:connect', address),
    disconnect: (serial) => ipcRenderer.invoke('adb:disconnect', serial),
    mdns: () => ipcRenderer.invoke('adb:mdns'),
  },
  run: {
    start: (opts) => ipcRenderer.invoke('run:start', opts),
    pause: () => ipcRenderer.invoke('run:pause'),
    resume: () => ipcRenderer.invoke('run:resume'),
    stop: () => ipcRenderer.invoke('run:stop'),
    status: () => ipcRenderer.invoke('run:status'),
    onLog: on('run:log'),
    onStatus: on('run:status'),
  },
  profiles: {
    list: () => ipcRenderer.invoke('profiles:list'),
  },
  train: (opts) => ipcRenderer.invoke('train:run', opts),
  captures: {
    list: () => ipcRenderer.invoke('captures:list'),
    remove: (file) => ipcRenderer.invoke('captures:delete', file),
    openFolder: () => ipcRenderer.invoke('captures:open-folder'),
  },
});
