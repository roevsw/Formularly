#!/usr/bin/env node
// Install the system libraries the native window needs to build on Linux.
//
// `formularly-window` uses WebKitGTK through tao/wry, so `cargo build` and
// `cargo test --workspace` on Linux need the GTK 3 and WebKitGTK 4.1
// development packages (glib-2.0, gtk+-3.0, webkit2gtk-4.1, libsoup-3.0,
// javascriptcoregtk-4.1) and pkg-config. On Windows and macOS the system web
// view is used and nothing is installed, so the same step can run in every
// job of a matrix.
import { spawnSync } from 'node:child_process';

export const LINUX_PACKAGES = [
  'pkg-config',
  'libgtk-3-dev',
  'libwebkit2gtk-4.1-dev',
  'libsoup-3.0-dev',
  'libjavascriptcoregtk-4.1-dev',
];

function run(command, args) {
  console.log(`> ${command} ${args.join(' ')}`);
  const result = spawnSync(command, args, { stdio: 'inherit', env: { ...process.env, DEBIAN_FRONTEND: 'noninteractive' } });
  if (result.error) throw result.error;
  if (result.status !== 0) {
    console.error(`FAIL: ${command} exited with ${result.status}`);
    process.exit(result.status || 1);
  }
}

if (process.platform !== 'linux') {
  console.log(`No system libraries needed on ${process.platform}; the native window uses the system web view.`);
  process.exit(0);
}

const asRoot = typeof process.getuid === 'function' && process.getuid() === 0;
const apt = (args) => (asRoot ? run('apt-get', args) : run('sudo', ['apt-get', ...args]));
apt(['update']);
apt(['install', '-y', '--no-install-recommends', ...LINUX_PACKAGES]);
console.log(`OK: installed ${LINUX_PACKAGES.join(', ')}`);
