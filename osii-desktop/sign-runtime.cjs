'use strict';
const path = require('node:path');

module.exports = async function signRuntime({ appOutDir, electronPlatformName, packager }) {
  if (electronPlatformName !== 'win32' || !packager.forceCodeSigning) return;
  // Electron Builder signs the outer app and NSIS setup. The frozen helper is
  // an extra resource, outside the locations it normally signs.
  const runtime = path.join(appOutDir, 'resources', 'runtime', 'osii-runtime.exe');
  if (!await packager.signIf(runtime)) throw new Error('The bundled OSII runtime must be signed.');
};
