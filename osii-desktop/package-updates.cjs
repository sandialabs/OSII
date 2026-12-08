'use strict';
const { createHash } = require('node:crypto');
const { createReadStream } = require('node:fs');
const { readFile, stat } = require('node:fs/promises');
const path = require('node:path');
const { Arch, Platform, build } = require('electron-builder');
const { load } = require('js-yaml');
const { BETA_CHANNEL, BETA_VERSION } = require('./updates.cjs');
const { version } = require('./package.json');

function required(env, name) {
  const value = env[name]?.trim();
  if (!value) throw new Error(`Set ${name} for an updater-enabled build.`);
  return value;
}

function configuration(env, platform, appVersion) {
  if (!BETA_VERSION.test(appVersion)) {
    throw new Error('Set the application version to a rising SemVer beta version, such as 0.1.1-standalone-beta.1.');
  }
  let publish;
  const policy = {};
  const provider = env.OSII_UPDATE_PROVIDER || 'github';
  if (provider === 'github') {
    publish = { provider, owner: 'sandialabs', repo: 'OSII', channel: BETA_CHANNEL, releaseType: 'prerelease' };
  } else if (provider === 'gitlab') {
    const host = required(env, 'OSII_UPDATE_GITLAB_HOST');
    const projectId = required(env, 'OSII_UPDATE_GITLAB_PROJECT_ID');
    if (!/^[a-z0-9.-]+(?::\d+)?$/i.test(host) || !/^[1-9]\d*$/.test(projectId)) {
      throw new Error('Use a GitLab hostname, optional port, and numeric GitLab project ID.');
    }
    policy.gitlabOrigin = new URL(`https://${host}`).origin;
    publish = { provider, host, projectId, channel: BETA_CHANNEL };
  } else {
    throw new Error('OSII_UPDATE_PROVIDER must be github or gitlab.');
  }

  const config = { publish, extraMetadata: { osiiUpdates: policy } };
  if (platform === 'win32') {
    const publisherName = required(env, 'OSII_UPDATE_WINDOWS_PUBLISHER');
    const thumbprint = env.OSII_UPDATE_WINDOWS_CERT_THUMBPRINT?.replace(/\s/g, '').toUpperCase();
    const timestamp = env.OSII_UPDATE_WINDOWS_TIMESTAMP_URL?.trim();
    if (thumbprint && !/^[0-9A-F]{40}$/.test(thumbprint)) {
      throw new Error('Use the 40-hex Windows code-signing certificate thumbprint.');
    }
    if (thumbprint && (env.WIN_CSC_LINK || env.CSC_LINK)) {
      throw new Error('Select either a Windows certificate-store thumbprint or a certificate file.');
    }
    if (timestamp) {
      const url = URL.parse(timestamp);
      if (!url || !['https:', 'http:'].includes(url.protocol) || url.username || url.password) {
        throw new Error('Use an HTTP or HTTPS RFC 3161 timestamp URL without credentials.');
      }
    }
    config.win = {
      forceCodeSigning: true,
      signtoolOptions: {
        publisherName: [publisherName],
        signingHashAlgorithms: ['sha256'],
        ...(thumbprint ? { certificateSha1: thumbprint } : {}),
        ...(timestamp ? { rfc3161TimeStampServer: timestamp } : {}),
      },
    };
  } else if (platform === 'darwin') {
    const certificateName = required(env, 'OSII_UPDATE_MAC_IDENTITY');
    const identity = /^Developer ID Application: (.+ \([A-Z0-9]{10}\))$/.exec(certificateName)?.[1];
    if (!identity) throw new Error('Use a Developer ID Application identity, including the Team ID.');
    config.mac = { identity, hardenedRuntime: true, notarize: true, forceCodeSigning: true,
      artifactName: 'OSII-Standalone-macOS-arm64.${ext}' };
  } else {
    throw new Error('Build the update on Windows x64 or Apple Silicon.');
  }
  return config;
}

async function main() {
  const windows = process.platform === 'win32' && process.arch === 'x64';
  const mac = process.platform === 'darwin' && process.arch === 'arm64';
  if (!windows && !mac) throw new Error('Build the update on Windows x64 or Apple Silicon.');
  const config = configuration(process.env, process.platform, version);
  const targets = windows ? Platform.WINDOWS.createTarget('nsis', Arch.x64) : Platform.MAC.createTarget(['dmg', 'zip'], Arch.arm64);
  const artifacts = await build({ targets, config, publish: 'never' });
  const output = path.resolve(__dirname, '../release/standalone');
  const manifestName = windows ? `${BETA_CHANNEL}.yml` : `${BETA_CHANNEL}-mac.yml`;
  const manifest = load(await readFile(path.join(output, manifestName), 'utf8'));
  const metadata = load(await readFile(path.join(output, windows ? 'win-unpacked/resources/app-update.yml' :
    'mac-arm64/OSII Standalone.app/Contents/Resources/app-update.yml'), 'utf8'));
  const extension = windows ? '.exe' : '.zip';
  const publishers = [metadata.publisherName].flat();
  if (manifest.version !== version || !manifest.files?.some(file => file.url.endsWith(extension) && file.sha512)
    || !artifacts.some(file => file.endsWith(extension)) || metadata.provider !== config.publish.provider
    || metadata.channel !== BETA_CHANNEL || Object.hasOwn(metadata, 'token')
    || (windows && !publishers.includes(config.win.signtoolOptions.publisherName[0]))) {
    throw new Error('The signed update build is missing matching release metadata or publisher configuration.');
  }
  for (const entry of manifest.files) {
    const filename = decodeURIComponent(entry.url);
    if (filename !== path.basename(filename)) throw new Error('The update manifest must use release asset filenames.');
    const asset = path.join(output, filename);
    const digest = createHash('sha512');
    for await (const bytes of createReadStream(asset)) digest.update(bytes);
    if ((await stat(asset)).size !== entry.size || digest.digest('base64') !== entry.sha512) {
      throw new Error(`The update manifest does not match ${filename}.`);
    }
  }
}

if (require.main === module) main().catch(error => { console.error(error.message); process.exitCode = 1; });
module.exports = { configuration };
