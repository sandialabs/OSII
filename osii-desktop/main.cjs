'use strict';
const { app, BrowserWindow, dialog, ipcMain, Menu, session, shell } = require('electron');
const { spawn } = require('node:child_process');
const fs = require('node:fs/promises');
const path = require('node:path');
const crypto = require('node:crypto');
const { pathToFileURL } = require('node:url');
const { RuntimeClient, validRuntimeSession } = require('./runtime-client.cjs');
const { startUpdates } = require('./updates.cjs');

const welcomeUrl = pathToFileURL(path.join(__dirname, 'welcome.html')).href;
let window;
let runtime;
let active;
let stopping = false;
let allowExit = false;
let dataDirectory;
let updates;
let workspace = 'legacy';
let choosingLibrary = false;
let openingLibrary = false;
let pickingSource = false;

const workspaces = {
  legacy: '/tools/ocr',
  inventory: '/inventory',
  business: '/tools/dashboard',
};

function setWorkspace(value) {
  if (typeof value !== 'string' || !Object.hasOwn(workspaces, value)) throw new Error('Choose an OSII workspace.');
  workspace = value;
}

function workspaceInfo() {
  const example = active?.profile.example_files ?? null;
  const params = new URLSearchParams();
  if (example && workspace === 'legacy') params.set('file_id', example.scan);
  if (example && workspace === 'business') params.set('collection_id', example.collection);
  const route = workspaces[workspace] + (params.size ? '?' + params : '');
  return { workspace, example, route, library: active?.profile.name ?? '',
    inventoryOnly: active?.inventoryOnly === true };
}

async function stopRuntime() {
  stopping = true;
  if (window && !window.isDestroyed()) window.setTitle('OSII — stopping safely…');
  await runtime?.shutdown();
}

function updateInstallFailed() {
  dialog.showErrorBox('OSII could not install the update', 'Reopen OSII to continue, or install the new version manually.');
  app.exit(1);
}

async function restartForUpdate(install) {
  try {
    await stopRuntime();
    allowExit = true;
    install();
  } catch {
    updateInstallFailed();
  }
}

app.setName('OSII Standalone');
if (process.platform === 'win32') app.setAppUserModelId('org.osii.standalone');
if (!app.requestSingleInstanceLock()) {
  app.quit();
} else {
  app.on('second-instance', () => { if (window) { if (window.isMinimized()) window.restore(); window.focus(); } });
  app.on('window-all-closed', () => app.quit());
  app.on('before-quit', event => {
    if (allowExit) return;
    event.preventDefault();
    if (stopping) return;
    const exit = () => { allowExit = true; app.exit(0); };
    void stopRuntime().then(exit, exit);
  });
  app.whenReady().then(start).catch(error => {
    dialog.showErrorBox('OSII could not start', error.message);
    app.quit();
  });
}

function verifyWelcome(event) {
  if (event.sender !== window?.webContents || event.senderFrame?.url !== welcomeUrl) {
    throw new Error('This operation belongs to the OSII library chooser.');
  }
}

function verifyDashboard(event) {
  const frame = event.senderFrame;
  if (event.sender !== window?.webContents || !frame || frame !== event.sender.mainFrame
      || !active || URL.parse(frame.url)?.origin !== active.url) {
    throw new Error('This operation belongs to the active OSII dashboard.');
  }
}

async function pickSource(event, kind) {
  verifyDashboard(event);
  if (kind !== 'folder' && kind !== 'files') throw new Error('Choose files or a folder.');
  if (pickingSource) return { error: 'A chooser is already open. Check your other windows.' };
  const owner = active;
  if (owner.inventoryOnly) return { error: 'Reconnect the document folder and reopen the library first.' };
  const cancelled = kind === 'folder' ? { path: null } : { files: [], skipped: [], directory: null };
  pickingSource = true;
  try {
    // Only the dialog provides paths. The renderer cannot request a stat or supply a start directory.
    const selected = await dialog.showOpenDialog(window, {
      defaultPath: owner.profile.source,
      title: kind === 'folder' ? 'Choose a folder for OSII' : 'Choose files for OSII',
      properties: kind === 'folder' ? ['openDirectory'] : ['openFile', 'multiSelections'],
    });
    if (selected.canceled || !selected.filePaths.length || stopping || active !== owner) return cancelled;
    verifyDashboard(event);
    const response = await fetch(owner.url + '/api/browse/desktop-selection/' + kind, {
      method: 'POST', redirect: 'error', signal: AbortSignal.timeout(30000),
      headers: { 'Content-Type': 'application/json', Authorization: 'Bearer ' + owner.token,
        'X-OSII-Picker-Token': owner.token },
      body: JSON.stringify(selected.filePaths),
    });
    const result = await response.json();
    if (stopping || active !== owner) return cancelled;
    verifyDashboard(event);
    if (response.ok) return result;
    if (response.status === 422 && typeof result.detail === 'string') return { error: result.detail };
    return { error: 'OSII could not check the selection. Reopen the library and try again.' };
  } catch {
    return { error: 'OSII could not check the selection. Check the document folder and try again.' };
  } finally {
    pickingSource = false;
  }
}

function status(message) {
  if (window && !window.isDestroyed() && window.webContents.getURL() === welcomeUrl) {
    window.webContents.send('desktop:status', message);
  }
}

async function exportDiagnostics() {
  const selected = await dialog.showSaveDialog(window, {
    title: 'Export OSII diagnostics', defaultPath: 'OSII-diagnostics.json',
    filters: [{ name: 'Diagnostics', extensions: ['json'] }],
  });
  if (selected.canceled || !selected.filePath) return;
  const lifecycle = [];
  for (const filename of ['lifecycle.jsonl.3', 'lifecycle.jsonl.2', 'lifecycle.jsonl.1', 'lifecycle.jsonl']) {
    try {
      const content = await fs.readFile(path.join(dataDirectory, 'logs', filename), 'utf8');
      for (const line of content.trim().split('\n')) {
        try {
          const record = JSON.parse(line);
          // Construct fresh allowlisted records; never copy arbitrary logs.
          lifecycle.push({ time: record.time, service: record.service, event: record.event,
            ...(Number.isInteger(record.exit_code) ? { exit_code: record.exit_code } : {}) });
        } catch { /* Ignore a partially written final line. */ }
      }
    } catch (error) { if (error.code !== 'ENOENT') throw error; }
  }
  await fs.writeFile(selected.filePath, JSON.stringify({ version: app.getVersion(), platform: process.platform,
    architecture: process.arch, lifecycle }, null, 2) + '\n', { mode: 0o600 });
}

async function showChooser() {
  if (stopping) return;
  if (openingLibrary) throw new Error('Wait for the current workspace to open.');
  if (active) await runtime.request('close_library');
  active = undefined;
  choosingLibrary = true;
  window.setTitle('OSII Standalone');
  await window.loadURL(welcomeUrl);
}

async function openLibrary(command, payload = {}) {
  if (openingLibrary) throw new Error('Wait for the current workspace to open.');
  openingLibrary = true;
  try {
    if (active) await runtime.request('close_library');
    active = undefined;
    status({ starting: true });
    const selected = await runtime.request(command, payload);
    if (!validRuntimeSession(selected)) {
      await runtime.request('close_library');
      throw new Error('The bundled runtime returned an invalid local address.');
    }
    active = { ...selected, url: new URL(selected.url).origin };
    window.setTitle(`OSII — ${selected.profile.name}`);
    await window.loadURL(active.url + workspaceInfo().route);
    return { opened: true };
  } finally {
    openingLibrary = false;
  }
}

const chooseLibraryItem = { label: 'Choose library…', click: () => showChooser().catch(showError) };

function helpItems() {
  const setupGuide = app.isPackaged ? path.join(process.resourcesPath, 'OSII-Setup-and-Updates.txt') :
    path.join(__dirname, '..', 'docs', 'operations', 'standalone-updates.md');
  return [
    ...(updates ? [{ label: 'Check for updates', click: () => void updates.check(true) }] : []),
    { label: 'Update and corporate setup', click: async () => {
      try {
        const error = await shell.openPath(setupGuide);
        if (error) showError(new Error(error));
      } catch (error) { showError(error); }
    } },
    { label: 'Export diagnostics…', click: () => exportDiagnostics().catch(showError) },
    { label: 'Open logs folder', click: () => shell.openPath(path.join(dataDirectory, 'logs')) },
    { label: 'About OSII', click: () => dialog.showMessageBox(window, { type: 'info', title: 'OSII Standalone',
      message: `OSII Standalone ${app.getVersion()}`, detail: updates
        ? 'Use Check for updates to download the next signed beta.'
        : 'Install updates using a new OSII installer.' }) },
  ];
}

function installMenu() {
  if (process.platform === 'win32') {
    Menu.setApplicationMenu(null);
    return;
  }
  Menu.setApplicationMenu(Menu.buildFromTemplate([
    { label: 'Library', submenu: [chooseLibraryItem, { type: 'separator' }, { role: 'quit' }] },
    { label: 'Edit', submenu: [{ role: 'undo' }, { role: 'redo' }, { type: 'separator' },
      { role: 'cut' }, { role: 'copy' }, { role: 'paste' }, { role: 'selectAll' }] },
    { label: 'View', submenu: [{ role: 'reload' }, { role: 'resetZoom' }, { role: 'zoomIn' }, { role: 'zoomOut' }, { role: 'togglefullscreen' }] },
    { label: 'Help', submenu: helpItems() },
  ]));
}

function showError(error) {
  if (!stopping) dialog.showMessageBox(window, { type: 'error', title: 'OSII', message: String(error.message ?? error) });
}

async function start() {
  dataDirectory = process.env.OSII_DESKTOP_DATA_DIR || (process.platform === 'win32'
    ? path.join(process.env.LOCALAPPDATA || path.join(app.getPath('home'), 'AppData', 'Local'), 'OSII')
    : path.join(app.getPath('appData'), 'OSII Standalone'));
  dataDirectory = path.resolve(dataDirectory);
  app.setPath('userData', path.join(dataDirectory, 'desktop'));
  await fs.mkdir(dataDirectory, { recursive: true });
  const browserSession = session.fromPartition('osii-' + crypto.randomUUID());
  await browserSession.setProxy({ mode: 'direct' }); // This session accesses only bundled/local content.
  const allowsClipboardWrite = (contents, permission, url, isMainFrame) =>
    permission === 'clipboard-sanitized-write' && isMainFrame &&
    contents === window?.webContents && Boolean(active && url && URL.parse(url)?.origin === active.url);
  browserSession.setPermissionRequestHandler((contents, permission, callback, details) =>
    callback(allowsClipboardWrite(contents, permission, details.requestingUrl, details.isMainFrame)));
  browserSession.setPermissionCheckHandler((contents, permission, origin, details) =>
    allowsClipboardWrite(contents, permission, origin, details.isMainFrame));
  browserSession.webRequest.onBeforeRequest({ urls: ['<all_urls>'] }, (details, callback) => {
    const target = new URL(details.url);
    const allowedFile = ['welcome.html', 'welcome.css', 'welcome.js'].some(name => details.url === pathToFileURL(path.join(__dirname, name)).href);
    const allowed = allowedFile || (active && target.origin === active.url) || ['data:', 'blob:', 'devtools:'].includes(target.protocol);
    callback({ cancel: !allowed });
  });
  browserSession.webRequest.onBeforeSendHeaders({ urls: ['http://127.0.0.1:*/*'] }, (details, callback) => {
    const headers = { ...details.requestHeaders };
    if (active && new URL(details.url).origin === active.url) headers.Authorization = 'Bearer ' + active.token;
    callback({ requestHeaders: headers });
  });
  window = new BrowserWindow({ width: 1320, height: 900, minWidth: 880, minHeight: 640, show: false,
    backgroundColor: '#f5f7f9', title: 'OSII Standalone',
    webPreferences: { preload: path.join(__dirname, 'preload.cjs'), session: browserSession,
      nodeIntegration: false, contextIsolation: true, sandbox: true, webSecurity: true, spellcheck: false } });
  window.once('ready-to-show', () => window.show());
  window.webContents.on('will-attach-webview', event => event.preventDefault());
  window.webContents.on('will-navigate', (event, url) => {
    if (url !== welcomeUrl && (!active || new URL(url).origin !== active.url)) event.preventDefault();
  });
  window.webContents.setWindowOpenHandler(({ url }) => {
    try { if (['https:', 'http:'].includes(new URL(url).protocol)) shell.openExternal(url).catch(showError); } catch { /* Reject other protocols. */ }
    return { action: 'deny' };
  });
  updates = startUpdates({
    packaged: app.isPackaged,
    isStopping: () => stopping,
    install: restartForUpdate,
    installFailed: updateInstallFailed,
    reportProgress: value => { if (!window.isDestroyed()) window.setProgressBar(value); },
    ask: async (message, buttons, detail) => {
      if (stopping || window.isDestroyed()) return false;
      const cancelId = buttons.length - 1;
      const result = await dialog.showMessageBox(window, { title: 'OSII updates', message, buttons, detail,
        defaultId: cancelId, cancelId, noLink: true });
      return result.response === 0;
    },
  });
  installMenu();

  let executable, args;
  if (app.isPackaged) {
    executable = path.join(process.resourcesPath, 'runtime', process.platform === 'win32' ? 'osii-runtime.exe' : 'osii-runtime');
    args = ['supervisor', '--data-dir', dataDirectory];
  } else {
    const root = path.resolve(__dirname, '..');
    executable = process.env.OSII_DESKTOP_PYTHON || path.join(root, '.venv', process.platform === 'win32' ? 'Scripts/python.exe' : 'bin/python');
    args = [path.join(root, 'scripts', 'standalone_runtime.py'), 'supervisor', '--data-dir', dataDirectory];
  }
  const runtimeEnvironment = { ...process.env };
  delete runtimeEnvironment.OSII_UPDATE_GITLAB_TOKEN;
  const child = spawn(executable, args, { cwd: dataDirectory, env: runtimeEnvironment,
    windowsHide: true, stdio: ['pipe', 'pipe', 'pipe'] });
  // Consume startup stderr without recording potentially sensitive exception text.
  child.stderr.resume();
  runtime = new RuntimeClient(child);
  runtime.on('runtime-failed', error => {
    active = undefined;
    window.loadURL(welcomeUrl).then(() => status({ error })).catch(showError);
  });
  runtime.on('stopped', () => {
    active = undefined;
    if (!stopping) window.loadURL(welcomeUrl).then(() => status({ error: 'The OSII runtime stopped. Close and reopen OSII to recover queued work.' })).catch(showError);
  });
  registerCommands();
  await window.loadURL(welcomeUrl);
  await runtime.ready;
  status({ ready: true });
}

function registerCommands() {
  ipcMain.handle('desktop:launcher-state', event => {
    verifyWelcome(event);
    return { choosingLibrary };
  });
  ipcMain.handle('desktop:open-workspace', async (event, value) => {
    verifyWelcome(event);
    setWorkspace(value);
    choosingLibrary = false;
    return openLibrary('open_example');
  });
  ipcMain.handle('desktop:workspace-info', event => {
    verifyDashboard(event);
    return workspaceInfo();
  });
  ipcMain.handle('desktop:switch-workspace', (event, value) => {
    verifyDashboard(event);
    if (active.inventoryOnly && value !== 'inventory') {
      throw new Error('Reconnect the document folder and reopen the library to switch workspaces.');
    }
    setWorkspace(value);
    return workspaceInfo();
  });
  ipcMain.handle('desktop:open-example', event => {
    verifyDashboard(event);
    if (active.profile.example) return { opened: true };
    return openLibrary('open_example').catch(async error => {
      choosingLibrary = true;
      await window.loadURL(welcomeUrl);
      status({ error: error.message, ready: true });
      return { opened: false };
    });
  });
  ipcMain.handle('desktop:choose-library', event => { verifyDashboard(event); return showChooser(); });
  ipcMain.handle('desktop:pick-source', pickSource);
  const welcomeTourMarker = path.join(dataDirectory, 'welcome-tour-seen');
  ipcMain.handle('desktop:welcome-tour-pending', async event => {
    verifyDashboard(event);
    try {
      await fs.access(welcomeTourMarker);
      return false;
    } catch (error) {
      if (error.code !== 'ENOENT') throw error;
      return true;
    }
  });
  ipcMain.handle('desktop:dismiss-welcome-tour', async event => {
    verifyDashboard(event);
    await fs.writeFile(welcomeTourMarker, '', { mode: 0o600 });
  });

  if (process.platform === 'win32') {
    ipcMain.handle('desktop:show-options', event => {
      const frame = event.senderFrame;
      if (event.sender !== window?.webContents || frame !== event.sender.mainFrame
          || (frame.url !== welcomeUrl && (!active || new URL(frame.url).origin !== active.url))) {
        throw new Error('Desktop options are available only in the OSII window.');
      }
      Menu.buildFromTemplate([
        ...(active ? [chooseLibraryItem, { type: 'separator' }] : []), ...helpItems(),
      ]).popup({ window });
    });
  }

  ipcMain.handle('desktop:profiles', async event => { verifyWelcome(event); return runtime.request('profiles'); });
  ipcMain.handle('desktop:choose-folder', async event => {
    verifyWelcome(event);
    const selected = await dialog.showOpenDialog(window, { properties: ['openDirectory'], title: 'Choose folder' });
    return selected.canceled ? '' : selected.filePaths[0];
  });
  ipcMain.handle('desktop:create-profile', async (event, fields) => {
    verifyWelcome(event);
    if (!fields || typeof fields !== 'object') throw new Error('Choose library folders first.');
    const profile = {};
    for (const name of ['name', 'source', 'library', 'config']) {
      if (fields[name] !== undefined && (typeof fields[name] !== 'string' || fields[name].length > 32768)) throw new Error('Invalid library folder');
      profile[name] = fields[name] ?? '';
    }
    profile.existing = fields.existing === true;
    return runtime.request('create_profile', { profile });
  });
  ipcMain.handle('desktop:open-profile', async (event, identifier) => {
    verifyWelcome(event);
    if (typeof identifier !== 'string' || identifier.length !== 36) throw new Error('Choose a saved library.');
    return openLibrary('open_profile', { profile_id: identifier, inventory: workspace === 'inventory' });
  });
  ipcMain.handle('desktop:information', event => { verifyWelcome(event); return { version: app.getVersion() }; });
  ipcMain.handle('desktop:diagnostics', async event => { verifyWelcome(event); await exportDiagnostics(); });
}
