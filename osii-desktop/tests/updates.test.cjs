'use strict';
const { EventEmitter } = require('node:events');
const assert = require('node:assert/strict');
const test = require('node:test');
const { createUpdateController, gitlabHeaders } = require('../updates.cjs');
const { GitHubProvider } = require('electron-updater/out/providers/GitHubProvider');
const { configuration } = require('../package-updates.cjs');

function fixture(answers, { offline = false, version = '0.1.1-standalone-beta.2' } = {}) {
  const steps = [];
  const token = Symbol('download cancellation');
  const updater = Object.assign(new EventEmitter(), {
    isUpdateSupported: () => true,
    async checkForUpdates() {
      steps.push('check');
      if (offline) throw new Error('private hostname or token');
      return { isUpdateAvailable: this.isUpdateSupported({ version }), updateInfo: { version }, cancellationToken: token };
    },
    async downloadUpdate(cancellation) {
      assert.equal(cancellation, token);
      steps.push('download');
    },
    quitAndInstall(silent, runAfter) {
      assert.equal(silent, false);
      assert.equal(runAfter, true);
      steps.push('install');
    },
  });
  const controller = createUpdateController({ updater, isStopping: () => false,
    ask: async message => { steps.push(message); return answers.shift(); },
    install: async handoff => { steps.push('runtime stopped'); handoff(); },
    installFailed: () => { steps.push('install failed'); }, reportProgress() {} });
  return { controller, updater, steps };
}

test('offers a beta, retains a postponed download and shuts down before installing', async () => {
  const { controller, updater, steps } = fixture([true, false, true]);
  assert.equal(updater.autoDownload, false);
  assert.equal(updater.autoInstallOnAppQuit, false);
  assert.equal(updater.allowDowngrade, false);
  await controller.check();
  await controller.check();
  await controller.check(true);
  assert.deepEqual(steps, ['check', 'OSII 0.1.1-standalone-beta.2 is available.', 'download',
    'OSII 0.1.1-standalone-beta.2 is ready to install.', 'OSII 0.1.1-standalone-beta.2 is ready to install.', 'runtime stopped', 'install']);
});

test('a declined download stays manual and offline background checks are silent', async () => {
  const declined = fixture([false]);
  await declined.controller.check();
  assert.deepEqual(declined.steps, ['check', 'OSII 0.1.1-standalone-beta.2 is available.']);
  const offline = fixture([], { offline: true });
  await offline.controller.check();
  await offline.controller.check(true);
  assert.deepEqual(offline.steps, ['check', 'check', 'OSII could not update.']);
});

test('ignores stable releases and retains platform version compatibility checks', async () => {
  const { controller, updater, steps } = fixture([], { version: '1.0.0' });
  await controller.check();
  assert.deepEqual(steps, ['check']);
  assert.equal(updater.isUpdateSupported({ version: '0.1.1-alpha.1' }), false);
  const native = new EventEmitter();
  native.isUpdateSupported = () => false;
  createUpdateController({ updater: native });
  assert.equal(native.isUpdateSupported({ version: '0.1.1-standalone-beta.1' }), false);
});

test('the GitLab token goes only to the build-configured HTTPS origin', () => {
  const host = 'https://gitlab.example.com:8443';
  const headers = { Accept: 'application/json', 'private-Token': 'stale' };
  assert.deepEqual(gitlabHeaders(`${host}/api/v4/projects/123`, headers, host, 'token'),
    { Accept: 'application/json', 'PRIVATE-TOKEN': 'token' });
  for (const url of ['https://storage.example.com/pkg', 'http://gitlab.example.com:8443/pkg', 'https://gitlab.example.com/pkg']) {
    assert.deepEqual(gitlabHeaders(url, headers, host, 'token'), { Accept: 'application/json' });
  }
});

test('both beta feeds pin signing and bake in release coordinates without credentials', () => {
  const linuxMac = { OSII_UPDATE_MAC_IDENTITY: 'Developer ID Application: Test (ABCD123456)' };
  const windows = configuration({ OSII_UPDATE_WINDOWS_PUBLISHER: 'Test Org' }, 'win32', '0.1.1-standalone-beta.1');
  assert.deepEqual(windows.publish, { provider: 'github', owner: 'sandialabs', repo: 'OSII', channel: 'standalone-beta', releaseType: 'prerelease' });
  assert.equal(windows.win.forceCodeSigning, true);
  assert.deepEqual(windows.win.signtoolOptions.publisherName, ['Test Org']);
  const gitlab = configuration({ ...linuxMac, OSII_UPDATE_PROVIDER: 'gitlab', OSII_UPDATE_GITLAB_HOST: 'gitlab.example.com:8443',
    OSII_UPDATE_GITLAB_PROJECT_ID: '123', GITLAB_TOKEN: 'publisher', OSII_UPDATE_GITLAB_TOKEN: 'read-only' }, 'darwin', '0.1.1-standalone-beta.1');
  assert.equal(gitlab.mac.identity, 'Test (ABCD123456)');
  assert.equal(gitlab.mac.hardenedRuntime, true);
  assert.equal(gitlab.mac.notarize, true);
  assert.deepEqual(gitlab.extraMetadata.osiiUpdates, { gitlabOrigin: 'https://gitlab.example.com:8443' });
  assert.ok(!JSON.stringify(gitlab).includes('read-only'));
  assert.ok(!Object.hasOwn(gitlab.publish, 'token'));
  assert.throws(() => configuration({}, 'win32', '0.1.1-standalone-beta.1'), /OSII_UPDATE_WINDOWS_PUBLISHER/);
  assert.throws(() => configuration(linuxMac, 'darwin', '0.1.1'), /SemVer beta/);
  assert.throws(() => configuration({ ...linuxMac, OSII_UPDATE_PROVIDER: 'gitlab', OSII_UPDATE_GITLAB_HOST: 'gitlab.example.com/api',
    OSII_UPDATE_GITLAB_PROJECT_ID: '123' }, 'darwin', '0.1.1-standalone-beta.1'), /hostname/);
});

test('the GitHub provider skips regular releases and selects the Standalone beta manifest', async () => {
  const currentVersion = '0.1.1-standalone-beta.1';
  const options = configuration({ OSII_UPDATE_WINDOWS_PUBLISHER: 'Test Org' }, 'win32', currentVersion).publish;
  const release = 'v0.1.1-standalone-beta.2';
  const tags = ['v1.2.3', 'v1.2.4-beta.1', release, 'v0.1.1-standalone-beta.1'];
  const feed = `<feed>${tags.map(tag => `<entry><link href="https://github.com/sandialabs/OSII/releases/tag/${tag}"/>
    <title>${tag}</title><content>Test release</content></entry>`).join('')}</feed>`;
  const provider = new GitHubProvider(options, { currentVersion, allowPrerelease: true }, {
    platform: 'win32',
    executor: { async request({ hostname, path }) {
      assert.equal(hostname, 'github.com');
      if (path === '/sandialabs/OSII/releases.atom') return feed;
      assert.equal(path, `/sandialabs/OSII/releases/download/${release}/standalone-beta.yml`);
      return 'version: 0.1.1-standalone-beta.2';
    } },
  });
  assert.equal((await provider.getLatestVersion()).version, '0.1.1-standalone-beta.2');
});


test('corporate Windows signing can use a store-backed certificate and an internal RFC 3161 service', () => {
  const version = '0.1.5-standalone-beta.1';
  const thumbprint = 'a1b2c3d4e5f60123456789abcdef0123456789ab';
  const env = {
    OSII_UPDATE_PROVIDER: 'gitlab',
    OSII_UPDATE_GITLAB_HOST: 'gitlab.example.corp',
    OSII_UPDATE_GITLAB_PROJECT_ID: '123',
    OSII_UPDATE_WINDOWS_PUBLISHER: 'Corporate OSII Signing',
    OSII_UPDATE_WINDOWS_CERT_THUMBPRINT: thumbprint.match(/../g).join(' '),
    OSII_UPDATE_WINDOWS_TIMESTAMP_URL: 'https://pki.example.corp/timestamp',
  };
  const { win } = configuration(env, 'win32', version);
  assert.deepEqual(win.signtoolOptions, {
    publisherName: ['Corporate OSII Signing'],
    signingHashAlgorithms: ['sha256'],
    certificateSha1: thumbprint.toUpperCase(),
    rfc3161TimeStampServer: 'https://pki.example.corp/timestamp',
  });
  assert.throws(() => configuration({ ...env, CSC_LINK: 'test.pfx' }, 'win32', version), /either/);
  assert.throws(() => configuration({ ...env, OSII_UPDATE_WINDOWS_CERT_THUMBPRINT: 'bad' }, 'win32', version), /40-hex/);
  assert.throws(() => configuration({ ...env, OSII_UPDATE_WINDOWS_TIMESTAMP_URL: 'file:///timestamp' }, 'win32', version), /HTTP or HTTPS/);
});
