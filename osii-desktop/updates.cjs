'use strict';
const { existsSync } = require('node:fs');
const path = require('node:path');

const CHECK_INTERVAL_MS = 6 * 60 * 60 * 1000;
const BETA_CHANNEL = 'standalone-beta';
const BETA_VERSION = /^\d+\.\d+\.\d+-standalone-beta\.[1-9]\d*$/;

function createUpdateController({ updater, ask, isStopping, install, installFailed, reportProgress }) {
  updater.autoDownload = false;
  updater.autoInstallOnAppQuit = false;
  updater.allowPrerelease = true;
  updater.allowDowngrade = false;
  const platformSupports = updater.isUpdateSupported;
  updater.isUpdateSupported = info => BETA_VERSION.test(info.version) && platformSupports(info);
  // Provider exceptions and response bodies can contain internal URLs or credentials.
  updater.logger = null;
  let handingOff = false;
  updater.on('error', () => { if (handingOff) installFailed(); });
  updater.on('download-progress', event => reportProgress(event.percent / 100));
  let checking = false;
  let downloadedVersion;

  async function check(interactive = false) {
    if (isStopping() || checking || (!interactive && downloadedVersion)) return;
    checking = true;
    let notify = interactive;
    try {
      if (!downloadedVersion) {
        const result = await updater.checkForUpdates();
        if (isStopping()) return;
        if (!result?.isUpdateAvailable) {
          if (interactive) await ask('OSII is up to date on this channel.', ['OK']);
          return;
        }
        const version = result.updateInfo.version;
        const agreed = await ask(`OSII ${version} is available.`, ['Download', 'Later'],
          'The download may be several hundred MB. You can keep working while it downloads.');
        if (!agreed || isStopping()) return;
        notify = true;
        await updater.downloadUpdate(result.cancellationToken);
        downloadedVersion = version;
      }
      if (isStopping()) return;
      const restart = await ask(`OSII ${downloadedVersion} is ready to install.`, ['Install and restart', 'Later'],
        'OSII will close its processing services before installing. Your library and queued work are preserved.');
      if (restart && !isStopping()) await install(() => {
        handingOff = true;
        updater.quitAndInstall(false, true);
      });
    } catch {
      if (notify && !isStopping()) await ask('OSII could not update.', ['OK'],
        'Try Check for updates again when you are connected to the update server.');
    } finally {
      checking = false;
      reportProgress(-1);
    }
  }
  return { check };
}

function gitlabHeaders(url, headers, origin, token) {
  const requestHeaders = { ...headers };
  for (const name of Object.keys(requestHeaders)) {
    if (name.toLowerCase() === 'private-token') delete requestHeaders[name];
  }
  if (token && new URL(url).origin === origin) requestHeaders['PRIVATE-TOKEN'] = token;
  return requestHeaders;
}

function startUpdates(options) {
  const policy = require('./package.json').osiiUpdates;
  if (!options.packaged || !policy || !existsSync(path.join(process.resourcesPath, 'app-update.yml'))) return null;
  const { autoUpdater } = require('electron-updater');
  const { getNetSession } = require('electron-updater/out/electronHttpExecutor');
  const network = getNetSession().webRequest;
  network.onBeforeRequest({ urls: ['http://*/*'] }, (_request, callback) => callback({ cancel: true }));
  if (policy.gitlabOrigin) {
    const token = process.env.OSII_UPDATE_GITLAB_TOKEN?.trim();
    network.onBeforeSendHeaders((request, callback) => callback({
      requestHeaders: gitlabHeaders(request.url, request.requestHeaders, policy.gitlabOrigin, token),
    }));
  }
  const controller = createUpdateController({ ...options, updater: autoUpdater });
  setTimeout(() => void controller.check(), 15_000).unref();
  setInterval(() => void controller.check(), CHECK_INTERVAL_MS).unref();
  return controller;
}

module.exports = { BETA_CHANNEL, BETA_VERSION, createUpdateController, gitlabHeaders, startUpdates };
