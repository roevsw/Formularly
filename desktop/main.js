// Development launcher for Formularly's native desktop window shell.
//
// The shipped application is the Rust `formularly` executable together with
// the `formularly-window` window host. This script starts the same programs
// from a source checkout: it builds them with Cargo when no release build is
// present and then runs `formularly serve --open --app-window`, which shows
// the editor in Formularly's own native window.
const { spawn } = require('node:child_process');
const fs = require('node:fs');
const path = require('node:path');

const here = __dirname;
const root = path.resolve(here, '..');
const suffix = process.platform === 'win32' ? '.exe' : '';
const binary = process.env.FORMULARLY_BIN || path.join(root, 'target', 'release', `formularly${suffix}`);
const env = { ...process.env, FORMULARLY_ROOT: process.env.FORMULARLY_ROOT || root };

function run(command, args) {
  const child = spawn(command, args, { cwd: root, env, stdio: 'inherit' });
  child.on('error', (error) => {
    console.error(`Formularly could not run ${command}: ${error.message}`);
    process.exit(1);
  });
  child.on('exit', (code) => process.exit(code ?? 1));
}

if (!fs.existsSync(binary)) {
  const build = spawn('cargo', ['build', '--release', '-p', 'formularly-cli', '-p', 'formularly-window'], {
    cwd: root,
    env,
    stdio: 'inherit',
  });
  build.on('error', (error) => {
    console.error(`Formularly could not run cargo: ${error.message}`);
    process.exit(1);
  });
  build.on('exit', (code) => {
    if (code !== 0) {
      process.exit(code ?? 1);
      return;
    }
    run(binary, ['serve', '--open', '--app-window', ...process.argv.slice(2)]);
  });
} else {
  run(binary, ['serve', '--open', '--app-window', ...process.argv.slice(2)]);
}
