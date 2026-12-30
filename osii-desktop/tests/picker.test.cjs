const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const { createRequire } = require('node:module');

// Exercise the actual preload bridge and IPC guards without opening a system dialog.
function picker() {
  const directory = path.dirname(__dirname);
  const load = createRequire(path.join(directory, 'main.cjs'));
  const mainFrame = { url: 'http://127.0.0.1:49152/intake' };
  const sender = { mainFrame };
  const event = { sender, senderFrame: mainFrame };
  const handlers = new Map();
  const electron = {
    app: { setName() {}, setAppUserModelId() {}, requestSingleInstanceLock: () => false, quit() {} },
    ipcMain: { handle: (key, handler) => handlers.set(key, handler) },
    ipcRenderer: { invoke: (key, ...args) => handlers.get(key)(event, ...args) },
    contextBridge: { exposeInMainWorld: (name, value) => { context[name] = value; } },
    dialog: { showOpenDialog: () => assert.fail('Unexpected native dialog') },
  };
  const context = vm.createContext({
    __dirname: directory, process, URL, AbortSignal, require: name => name === 'electron' ? electron : load(name),
    sender, profile: { url: new URL(mainFrame.url).origin, token: 'private', profile: { source: '/My files' } },
    fetch: () => assert.fail('Unexpected validation request'),
  });
  for (const file of ['main.cjs', 'preload.cjs']) {
    vm.runInContext(fs.readFileSync(path.join(directory, file), 'utf8'), context);
  }
  vm.runInContext('window = {webContents: sender}; active = profile; dataDirectory = __dirname; registerCommands();', context);
  return { event, context, dialog: electron.dialog, choose: context.osiiDesktop.pickSource };
}

test('only the active dashboard main frame can open document dialogs', async () => {
  const { choose, event } = picker();
  await assert.rejects(choose({ kind: 'files', path: '/unexpected' }), /Choose files or a folder/);
  event.senderFrame = { ...event.sender.mainFrame };
  await assert.rejects(choose('folder'), /active OSII dashboard/);
  event.senderFrame = event.sender.mainFrame;
  event.senderFrame.url = 'http://127.0.0.1:49153/intake';
  await assert.rejects(choose('files'), /active OSII dashboard/);
});

test('only dialog selections reach the local validator and the token stays in main', async () => {
  const { choose, context, dialog } = picker();
  const paths = ['/My files/Článek.txt', '/My files/notes, 2.pdf'];
  const result = { files: [{ path: paths[0] }], skipped: [], directory: '/My files' };
  let options, request;
  dialog.showOpenDialog = (_window, supplied) => {
    options = supplied;
    return { canceled: false, filePaths: paths };
  };
  context.fetch = async (url, init) => {
    request = { url, init };
    return { ok: true, json: async () => result };
  };
  assert.deepEqual(await choose('files', ['/unexpected']), result);
  assert.equal(options.defaultPath, '/My files');
  assert.deepEqual([...options.properties], ['openFile', 'multiSelections']);
  assert.equal(request.url, context.profile.url + '/api/browse/desktop-selection/files');
  assert.equal(request.init.headers.Authorization, 'Bearer private');
  assert.equal(request.init.headers['X-OSII-Picker-Token'], 'private');
  assert.equal(request.init.redirect, 'error');
  assert.deepEqual(JSON.parse(request.init.body), paths);
  context.fetch = async () => ({ ok: false, status: 422, json: async () => ({ detail: 'Choose a subfolder.' }) });
  assert.equal((await choose('folder')).error, 'Choose a subfolder.');
  assert.deepEqual([...options.properties], ['openDirectory']);
});

test('cancellation, duplicate clicks and a library change do not send selections', async () => {
  const { choose, context, dialog } = picker();
  dialog.showOpenDialog = async () => ({ canceled: true, filePaths: [] });
  assert.equal((await choose('folder')).path, null);
  let finish;
  dialog.showOpenDialog = () => new Promise(resolve => { finish = resolve; });
  const pending = choose('files');
  assert.match((await choose('folder')).error, /already open/);
  vm.runInContext('active = undefined', context);
  finish({ canceled: false, filePaths: ['/My files/private.pdf'] });
  assert.deepEqual(structuredClone(await pending), { files: [], skipped: [], directory: null });
});
