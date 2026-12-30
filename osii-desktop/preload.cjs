'use strict';
const { contextBridge, ipcRenderer } = require('electron');
contextBridge.exposeInMainWorld('osiiDesktop', Object.freeze({
  profiles: () => ipcRenderer.invoke('desktop:profiles'),
  chooseFolder: () => ipcRenderer.invoke('desktop:choose-folder'),
  createProfile: fields => ipcRenderer.invoke('desktop:create-profile', fields),
  openProfile: identifier => ipcRenderer.invoke('desktop:open-profile', identifier),
  launcherState: () => ipcRenderer.invoke('desktop:launcher-state'),
  openWorkspace: workspace => ipcRenderer.invoke('desktop:open-workspace', workspace),
  workspaceInfo: () => ipcRenderer.invoke('desktop:workspace-info'),
  switchWorkspace: workspace => ipcRenderer.invoke('desktop:switch-workspace', workspace),
  openExample: () => ipcRenderer.invoke('desktop:open-example'),
  chooseLibrary: () => ipcRenderer.invoke('desktop:choose-library'),
  pickSource: kind => ipcRenderer.invoke('desktop:pick-source', kind),
  information: () => ipcRenderer.invoke('desktop:information'),
  diagnostics: () => ipcRenderer.invoke('desktop:diagnostics'),
  welcomeTourPending: () => ipcRenderer.invoke('desktop:welcome-tour-pending'),
  dismissWelcomeTour: () => ipcRenderer.invoke('desktop:dismiss-welcome-tour'),
  ...(process.platform === 'win32' ? { showOptions: () => ipcRenderer.invoke('desktop:show-options') } : {}),
  onStatus: callback => {
    const listener = (_event, value) => callback(value);
    ipcRenderer.on('desktop:status', listener);
    return () => ipcRenderer.removeListener('desktop:status', listener);
  },
}));
