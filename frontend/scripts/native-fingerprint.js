// Prints a fingerprint of the app's NATIVE part: the Android project and the Capacitor plugin
// versions. If it is unchanged, new screens can be sent to installed apps as a live update; if it
// changed (new camera, mesh or plugin code), installed apps are asked to download the new APK.
// Generated files (copied web assets, plugin lists written by `cap sync`) are left out.
const { execSync } = require('child_process');
const crypto = require('crypto');
const fs = require('fs');
const path = require('path');

const root = path.resolve(__dirname, '..');
const files = execSync('git ls-files android capacitor.config.json', { cwd: root, encoding: 'utf8' })
  .split('\n')
  .filter(Boolean)
  .filter((f) => !f.includes('src/main/assets/') && !f.endsWith('capacitor.plugins.json'))
  .sort();

const h = crypto.createHash('sha256');
for (const f of files) {
  h.update(f + '\0');
  h.update(fs.readFileSync(path.join(root, f)));
}
// Native plugin versions actually installed (from the lock file, so a version bump counts).
const lock = JSON.parse(fs.readFileSync(path.join(root, 'package-lock.json'), 'utf8'));
const nativePkgs = Object.entries(lock.packages || {})
  .filter(([k]) => /node_modules\/@(capacitor|capawesome)\//.test(k) && !k.includes('@capacitor/cli'))
  .map(([k, v]) => `${k}@${v.version}`)
  .sort();
h.update(nativePkgs.join('\n'));
process.stdout.write(h.digest('hex').slice(0, 16));
