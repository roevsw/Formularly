#!/usr/bin/env node
// Smoke test a freshly started native Formularly server.
//
// Starts `formularly serve --host 127.0.0.1 --port <free> --no-browser --state-dir
// <temp>` inside a temporary user profile (HOME, LOCALAPPDATA, APPDATA, XDG and
// FORMULARLY_* locations), then exercises the health and tool endpoints, the web
// app, the service worker, the Office manifests, the SVG and PNG export
// routes and the 404/path-traversal guards. Exits non-zero when any check
// fails or the server logs a panic.
import { spawn, spawnSync } from 'node:child_process';
import { existsSync, mkdirSync, mkdtempSync, rmSync } from 'node:fs';
import http from 'node:http';
import net from 'node:net';
import os from 'node:os';
import path from 'node:path';
import { parseArgs } from 'node:util';
import { fileURLToPath } from 'node:url';
import { ROOT, canonicalVersion } from './common.mjs';

const PROFILE_KEYS = [
  'HOME', 'USERPROFILE', 'LOCALAPPDATA', 'APPDATA',
  'XDG_CONFIG_HOME', 'XDG_DATA_HOME', 'XDG_CACHE_HOME', 'XDG_STATE_HOME', 'XDG_RUNTIME_DIR',
  'TMPDIR', 'TEMP', 'TMP',
  'FORMULARLY_HOME', 'FORMULARLY_CONFIG_DIR', 'FORMULARLY_DATA_DIR', 'FORMULARLY_CACHE_DIR',
  'FORMULARLY_LOG_DIR', 'FORMULARLY_TEMP_DIR', 'FORMULARLY_TLS_DIR', 'FORMULARLY_RUNTIME_DIR',
];
const SELECTOR_KEYS = new Set(['FORMULARLY_BIN', 'FORMULARLY_SERVE_ARGS']);

function isolatedProfile(root) {
  const profile = {
    root,
    home: path.join(root, 'home'),
    local: path.join(root, 'local'),
    roaming: path.join(root, 'roaming'),
    config: path.join(root, 'config'),
    data: path.join(root, 'data'),
    cache: path.join(root, 'cache'),
    logs: path.join(root, 'logs'),
    temp: path.join(root, 'tmp'),
    tls: path.join(root, 'tls'),
    runtime: path.join(root, 'runtime'),
    formularlyHome: path.join(root, 'formularly-home'),
    xdgConfig: path.join(root, 'xdg-config'),
    xdgData: path.join(root, 'xdg-data'),
    xdgCache: path.join(root, 'xdg-cache'),
    xdgState: path.join(root, 'xdg-state'),
    xdgRuntime: path.join(root, 'xdg-runtime'),
    systemTmp: path.join(root, 'system-tmp'),
  };
  for (const value of Object.values(profile)) mkdirSync(value, { recursive: true });
  return profile;
}

function profileEnv(profile, base = process.env) {
  const env = { ...base };
  for (const key of Object.keys(env)) {
    if (key.startsWith('FORMULARLY_') && !SELECTOR_KEYS.has(key)) delete env[key];
  }
  Object.assign(env, {
    HOME: profile.home,
    USERPROFILE: profile.home,
    LOCALAPPDATA: profile.local,
    APPDATA: profile.roaming,
    XDG_CONFIG_HOME: profile.xdgConfig,
    XDG_DATA_HOME: profile.xdgData,
    XDG_CACHE_HOME: profile.xdgCache,
    XDG_STATE_HOME: profile.xdgState,
    XDG_RUNTIME_DIR: profile.xdgRuntime,
    TMPDIR: profile.systemTmp,
    TEMP: profile.systemTmp,
    TMP: profile.systemTmp,
    FORMULARLY_HOME: profile.formularlyHome,
    FORMULARLY_CONFIG_DIR: profile.config,
    FORMULARLY_DATA_DIR: profile.data,
    FORMULARLY_CACHE_DIR: profile.cache,
    FORMULARLY_LOG_DIR: profile.logs,
    FORMULARLY_TEMP_DIR: profile.temp,
    FORMULARLY_TLS_DIR: profile.tls,
    FORMULARLY_RUNTIME_DIR: profile.runtime,
    FORMULARLY_NO_BROWSER: '1',
  });
  return env;
}

function assertIsolatedEnv(env, root) {
  const inside = (value) => {
    const rel = path.relative(path.resolve(root), path.resolve(value));
    return rel === '' || (!rel.startsWith('..') && !path.isAbsolute(rel));
  };
  const leaks = PROFILE_KEYS.filter((key) => !env[key] || !inside(env[key]));
  if (leaks.length) {
    throw new Error(`the server environment is not isolated: ${leaks.join(', ')}`);
  }
}

class Checker {
  constructor() {
    this.passed = 0;
    this.failures = [];
  }

  ok(condition, label, detail = '') {
    if (condition) {
      this.passed += 1;
      console.log(`ok   ${label}`);
      return true;
    }
    this.failures.push(label);
    console.log(`FAIL ${label}${detail ? `: ${detail}` : ''}`);
    return false;
  }

  summary() {
    if (this.failures.length) {
      console.log(`Smoke test failed: ${this.passed} passed, ${this.failures.length} failed`);
      return 1;
    }
    console.log(`Smoke test passed: ${this.passed} checks`);
    return 0;
  }
}

export function findBinary(root, explicit = '') {
  const name = process.platform === 'win32' ? 'formularly.exe' : 'formularly';
  const candidates = [];
  if (explicit) candidates.push(path.isAbsolute(explicit) ? explicit : path.resolve(root, explicit));
  if (process.env.FORMULARLY_BIN) {
    candidates.push(path.isAbsolute(process.env.FORMULARLY_BIN) ? process.env.FORMULARLY_BIN : path.resolve(root, process.env.FORMULARLY_BIN));
  }
  candidates.push(
    path.join(root, 'target', 'release', name),
    path.join(root, 'target', 'debug', name),
    path.join(root, 'native', 'target', 'release', name),
    path.join(root, 'native', 'target', 'debug', name)
  );
  for (const candidate of candidates) {
    if (existsSync(candidate)) return candidate;
  }
  return '';
}

export function freePort() {
  return new Promise((resolve, reject) => {
    const server = net.createServer();
    server.unref();
    server.on('error', reject);
    server.listen(0, '127.0.0.1', () => {
      const { port } = server.address();
      server.close(() => resolve(port));
    });
  });
}

export function fetchLocal(base, urlPath, payload) {
  return new Promise((resolve, reject) => {
    const data = payload === undefined ? null : Buffer.from(JSON.stringify(payload), 'utf8');
    const headers = { 'X-Formularly-Client': 'local', ...(data ? { 'Content-Type': 'application/json', 'Content-Length': data.length } : {}) };
    const request = http.request(`${base}${urlPath}`, { method: data ? 'POST' : 'GET', headers, agent: false }, (response) => {
      const chunks = [];
      response.on('data', (chunk) => chunks.push(chunk));
      response.on('end', () => {
        resolve({
          status: response.statusCode,
          headers: response.headers,
          body: Buffer.concat(chunks),
        });
      });
    });
    request.on('error', reject);
    request.setTimeout(30000, () => request.destroy(new Error('request timed out')));
    if (data) request.write(data);
    request.end();
  });
}

async function waitForHealth(base, child, timeoutMs) {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    if (child.exitCode !== null) return false;
    try {
      const response = await fetchLocal(base, '/api/health');
      if (response.status === 200) {
        try {
          if (JSON.parse(response.body.toString('utf8')).ok) return true;
        } catch {
          /* not ready yet */
        }
      }
    } catch {
      /* not listening yet */
    }
    await new Promise((resolve) => setTimeout(resolve, 150));
  }
  return false;
}

function header(response, name) {
  const value = response.headers[name.toLowerCase()];
  return Array.isArray(value) ? value.join(', ') : value || '';
}

function safeJson(buffer) {
  try {
    return JSON.parse(buffer.toString('utf8'));
  } catch {
    return null;
  }
}

export async function runChecks(base, root, checker) {
  const version = canonicalVersion(root);

  const health = await fetchLocal(base, '/api/health');
  const healthJson = safeJson(health.body) || {};
  checker.ok(health.status === 200, 'health endpoint answers 200', String(health.status));
  checker.ok(healthJson.ok === true, 'health reports ok');
  checker.ok(healthJson.name === 'Formularly', 'health names Formularly', String(healthJson.name));
  checker.ok(healthJson.version === version, 'health reports the product version', `${healthJson.version} != ${version}`);
  const healthTools = healthJson.tools !== undefined ? healthJson.tools : healthJson.toolCount;
  if (healthTools !== undefined) {
    checker.ok(Number(healthTools) === 43, 'health reports the 43-tool count', String(healthTools));
  }
  checker.ok(header(health, 'cache-control').includes('no-store'), 'API responses are not cached', header(health, 'cache-control'));
  checker.ok(header(health, 'x-content-type-options') === 'nosniff', 'API responses set nosniff', header(health, 'x-content-type-options'));

  let toolsResponse = await fetchLocal(base, '/api/tools/list');
  if (toolsResponse.status === 404) toolsResponse = await fetchLocal(base, '/api/tools');
  const toolsPayload = safeJson(toolsResponse.body) || {};
  const tools = Array.isArray(toolsPayload.tools) ? toolsPayload.tools : [];
  const toolNames = tools.map((tool) => (tool && typeof tool === 'object' ? tool.name : String(tool)));
  checker.ok(toolsResponse.status === 200 && toolsPayload.ok !== false, 'tool listing answers 200', String(toolsResponse.status));
  checker.ok(toolNames.length === 43, 'tool listing has 43 tools', String(toolNames.length));
  checker.ok(new Set(toolNames).size === toolNames.length, 'tool names are unique');
  checker.ok(toolNames.includes('solve_equation'), 'solve_equation tool is registered');

  const call = await fetchLocal(base, '/api/tools/call', {
    name: 'solve_equation',
    arguments: { equation: 'x^2 - 5x + 6 = 0' },
  });
  const callJson = safeJson(call.body) || {};
  const solutions = ((callJson.result && callJson.result.solutions) || callJson.solutions || []).map(String).sort();
  checker.ok(call.status === 200 && callJson.ok === true, 'tool call succeeds', String(call.status));
  checker.ok(JSON.stringify(solutions) === JSON.stringify(['2', '3']), 'solve_equation returns both roots', JSON.stringify(solutions));

  const index = await fetchLocal(base, '/');
  const html = index.body.toString('utf8');
  checker.ok(index.status === 200 && header(index, 'content-type').includes('text/html'), 'web app index is served', header(index, 'content-type'));
  checker.ok(html.includes('Formularly') && html.includes(`v${version}`), 'index page carries the product version');

  const sw = await fetchLocal(base, '/sw.js');
  checker.ok(sw.status === 200 && sw.body.includes(`formularly-v${version}`), 'service worker cache name matches the version');

  const engine = await fetchLocal(base, '/app/js/core/calc-engine.js');
  checker.ok(engine.status === 200 && engine.body.length > 1000, 'JavaScript engine module is served', String(engine.status));

  const exportSvg = await fetchLocal(base, '/api/export/svg', { latex: 'a^2 + b^2 = c^2' });
  const svgText = exportSvg.body.toString('utf8');
  checker.ok(exportSvg.status === 200, 'SVG export answers 200', String(exportSvg.status));
  checker.ok(
    header(exportSvg, 'content-type').includes('svg') || svgText.includes('<svg'),
    'SVG export returns vector markup',
    header(exportSvg, 'content-type')
  );
  checker.ok(svgText.includes('<svg'), 'SVG export body contains an svg element');

  const exportPng = await fetchLocal(base, '/api/export/png', { latex: 'a^2 + b^2 = c^2' });
  checker.ok(exportPng.status === 200 && exportPng.body.length > 100, 'PNG export answers 200', String(exportPng.status));
  checker.ok(exportPng.body.subarray(0, 4).toString('latin1') === '\x89PNG', 'PNG export body is a PNG image');

  for (const host of ['word', 'powerpoint']) {
    const manifestPath = `/office/${host}-addin/manifest.xml`;
    const manifest = await fetchLocal(base, manifestPath);
    const text = manifest.body.toString('utf8');
    checker.ok(
      manifest.status === 200 && header(manifest, 'content-type').includes('xml'),
      `${host} manifest is served as XML`,
      header(manifest, 'content-type')
    );
    checker.ok(text.includes(`<Version>${version}</Version>`), `${host} manifest version matches the package`);
  }

  const missing = await fetchLocal(base, '/api/does-not-exist');
  checker.ok(missing.status === 404, 'unknown API route answers 404', String(missing.status));
  const traversal = await fetchLocal(base, '/office/..%2f..%2fpackage.json');
  checker.ok(traversal.status === 403 || traversal.status === 404, 'path traversal is refused', String(traversal.status));
  checker.ok(!traversal.body.toString('utf8').includes('"name": "formularly"'), 'path traversal leaks no file content');
  return checker;
}

export async function runSmoke(root, options = {}) {
  const resolved = path.resolve(root);
  const binary = findBinary(resolved, options.bin || '');
  if (!binary) {
    console.log('FAIL native formularly binary not found (run cargo build --release --workspace or pass --bin)');
    return 1;
  }
  let checker = new Checker();
  const version = canonicalVersion(resolved);
  const workdir = mkdtempSync(path.join(os.tmpdir(), 'formularly-smoke-'));
  const profile = isolatedProfile(path.join(workdir, 'profile'));
  const env = profileEnv(profile);
  assertIsolatedEnv(env, profile.root);
  const cliVersion = spawnSync(binary, ['--version'], { cwd: resolved, env, encoding: 'utf8' });
  checker.ok(
    cliVersion.status === 0 && `${cliVersion.stdout}${cliVersion.stderr}`.includes(version),
    'CLI reports the product version',
    `exit ${cliVersion.status}: ${String(cliVersion.stdout || cliVersion.stderr || '').trim()}`
  );
  const port = options.port || (await freePort());
  const base = `http://127.0.0.1:${port}`;
  const args = [
    'serve', '--host', '127.0.0.1', '--port', String(port), '--no-browser',
    '--state-dir', profile.runtime,
  ];
  if (process.env.FORMULARLY_SERVE_ARGS) args.push(...process.env.FORMULARLY_SERVE_ARGS.split(/\s+/).filter(Boolean));
  const stateIndex = args.indexOf('--state-dir');
  if (stateIndex < 0 || path.resolve(args[stateIndex + 1] || '') !== path.resolve(profile.runtime)) {
    throw new Error('the smoke server command has no temporary --state-dir folder');
  }
  let child = null;
  let stdout = '';
  let stderr = '';
  try {
    child = spawn(binary, args, { cwd: profile.root, env, stdio: ['ignore', 'pipe', 'pipe'] });
    child.stdout.on('data', (chunk) => { stdout += chunk.toString('utf8'); });
    child.stderr.on('data', (chunk) => { stderr += chunk.toString('utf8'); });
    const healthy = await waitForHealth(base, child, options.timeoutMs || 30000);
    if (!healthy) {
      console.log('FAIL server did not become healthy');
      if (stdout.trim()) console.log(`server stdout:\n${stdout.slice(-2000)}`);
      if (stderr.trim()) console.log(`server stderr:\n${stderr.slice(-2000)}`);
      return 1;
    }
    checker = await runChecks(base, resolved, checker);
  } finally {
    if (child && child.exitCode === null) {
      child.kill('SIGTERM');
      const stopped = await new Promise((resolve) => {
        const timer = setTimeout(() => {
          child.kill('SIGKILL');
          resolve(false);
        }, 5000);
        child.on('exit', () => {
          clearTimeout(timer);
          resolve(true);
        });
      });
      checker.ok(stopped, 'server stops on SIGTERM');
    }
    rmSync(workdir, { recursive: true, force: true });
  }
  checker.ok(!/panicked at|Traceback \(most recent call last\)/.test(stderr), 'server log has no panic');
  if (checker.failures.length && stderr.trim()) console.log(`server stderr:\n${stderr.slice(-2000)}`);
  return checker.summary();
}

export async function main(argv = process.argv.slice(2)) {
  const { values } = parseArgs({
    args: argv,
    options: {
      root: { type: 'string', default: ROOT },
      bin: { type: 'string', default: '' },
      port: { type: 'string', default: '0' },
      timeout: { type: 'string', default: '30' },
      help: { type: 'boolean', default: false },
    },
  });
  if (values.help) {
    console.log('Usage: node scripts/ci/smoke_server.mjs [--root DIR] [--bin FILE] [--port N] [--timeout SECONDS]');
    return 0;
  }
  try {
    return await runSmoke(values.root, {
      bin: values.bin,
      port: Number(values.port) || 0,
      timeoutMs: Number(values.timeout) * 1000,
    });
  } catch (error) {
    console.log(`FAIL ${error.message}`);
    return 1;
  }
}

if (process.argv[1] && path.resolve(process.argv[1]) === path.resolve(fileURLToPath(import.meta.url))) {
  main().then((code) => { process.exitCode = code; });
}
