#!/usr/bin/env node
// Validate the GitHub Actions workflows and run a job locally.
//
// The checks cover the structure of every file in .github/workflows
// (triggers, permissions, job dependencies, matrix rows and step inputs),
// the runner coverage the release process depends on (Linux, Windows, macOS
// Apple Silicon and macOS Intel), pinned action versions, and the commands
// themselves: every script a step runs must exist, non-Linux jobs may only
// use plain single commands that run unchanged in PowerShell, and no step
// may call Python because the application and its checks are Rust and
// JavaScript only.
//
// --run JOB executes one job's steps on the current Linux or macOS host.
// Action steps are skipped with a note; steps guarded by a GitHub context
// condition are skipped as well.
import { existsSync, mkdtempSync, readFileSync, readdirSync, rmSync, writeFileSync } from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { spawnSync } from 'node:child_process';
import { parseArgs } from 'node:util';
import { fileURLToPath } from 'node:url';
import { ROOT } from './common.mjs';
import { parseYaml } from './yaml.mjs';

export const ALLOWED_ACTIONS = {
  'actions/checkout': 7,
  'actions/setup-node': 7,
  'actions/upload-artifact': 7,
  'actions/download-artifact': 8,
};
export const ACTION_INPUTS = {
  'actions/checkout': new Set(['fetch-depth', 'ref', 'repository', 'token', 'submodules', 'persist-credentials', 'path', 'clean', 'lfs', 'fetch-tags']),
  'actions/setup-node': new Set(['node-version', 'node-version-file', 'architecture', 'cache', 'cache-dependency-path', 'check-latest', 'registry-url', 'scope', 'package-manager-cache']),
  'actions/upload-artifact': new Set(['name', 'path', 'if-no-files-found', 'retention-days', 'compression-level', 'overwrite', 'include-hidden-files', 'archive']),
  'actions/download-artifact': new Set(['name', 'path', 'pattern', 'merge-multiple', 'artifact-ids', 'github-token', 'repository', 'run-id', 'skip-decompress', 'digest-mismatch']),
};
export const REQUIRED_RUNNERS = ['ubuntu-latest', 'windows-latest', 'macos-15', 'macos-15-intel'];
export const FORBIDDEN_ENV = ['PYTHONUTF8', 'PYTHONIOENCODING', 'PYTHONLEGACYWINDOWSSTDIO'];
const ALLOWED_LINUX_COMMANDS = new Set(['node', 'npm', 'cargo', 'rustc', 'gh', 'git', 'bash', 'sh', 'chmod', 'mkdir', 'cp', 'rm', 'mv', 'tar', 'zip', 'unzip', 'ls', 'echo', 'cat', 'test']);
const ALLOWED_PLAIN_COMMANDS = new Set(['node', 'npm', 'cargo', 'rustc']);
const FORBIDDEN_COMMANDS = ['python', 'python3', 'pythonw', 'py', 'pip', 'pip3'];
const UNSAFE_PLAIN_TOKENS = ['<<', '&&', '||', ';', '|', '`', '$(', "$'", '>', '<'];
const USES_RE = /^([A-Za-z0-9_.-]+\/[A-Za-z0-9_.-]+)@v(\d+)$/;
const MATRIX_REF_RE = /\$\{\{\s*matrix\.([A-Za-z0-9_]+)\s*\}\}/g;

export function loadWorkflows(root = ROOT) {
  const folder = path.join(root, '.github', 'workflows');
  const workflows = {};
  if (!existsSync(folder)) return workflows;
  for (const name of readdirSync(folder).filter((item) => /\.ya?ml$/.test(item)).sort()) {
    const data = parseYaml(readFileSync(path.join(folder, name), 'utf8'));
    if (!data || typeof data !== 'object' || Array.isArray(data)) {
      throw new Error(`${name}: workflow is not a mapping`);
    }
    workflows[name] = data;
  }
  return workflows;
}

export function triggersOf(data) {
  const triggers = data.on !== undefined ? data.on : data[true];
  if (typeof triggers === 'string') return { [triggers]: {} };
  if (Array.isArray(triggers)) return Object.fromEntries(triggers.map((name) => [name, {}]));
  return triggers || {};
}

export function matrixRows(job) {
  const matrix = ((job || {}).strategy || {}).matrix || {};
  const keys = Object.keys(matrix);
  if (!keys.length) return [{}];
  if ('include' in matrix) {
    const rows = (matrix.include || []).filter((row) => row && typeof row === 'object').map((row) => ({ ...row }));
    for (const row of rows) {
      for (const key of keys) {
        if (key === 'include' || key === 'exclude' || key in row) continue;
        if (Array.isArray(matrix[key]) && matrix[key].length) row[key] = matrix[key][0];
      }
    }
    return rows.length ? rows : [{}];
  }
  let rows = [{}];
  for (const key of keys) {
    if (key === 'exclude') continue;
    const values = Array.isArray(matrix[key]) ? matrix[key] : [matrix[key]];
    rows = rows.flatMap((row) => values.map((value) => ({ ...row, [key]: value })));
  }
  return rows;
}

export function expand(value, row) {
  if (typeof value !== 'string') return value;
  return value.replace(MATRIX_REF_RE, (match, key) => {
    if (!(key in row)) throw new Error(`matrix row has no '${key}'`);
    return String(row[key]);
  });
}

export function* iterSteps(data) {
  for (const [jobId, job] of Object.entries((data || {}).jobs || {})) {
    for (let index = 0; index < (job.steps || []).length; index += 1) {
      yield { jobId, job, index, step: job.steps[index] };
    }
  }
}

export function jobLinuxOnly(job, rows) {
  const runsOn = job['runs-on'];
  if (typeof runsOn === 'string' && runsOn === 'ubuntu-latest') return true;
  if (typeof runsOn === 'string' && runsOn.includes('matrix.')) {
    return rows.length > 0 && rows.every((row) => row.os === 'ubuntu-latest');
  }
  return false;
}

function checkEnvMapping(mapping, where, problems) {
  if (!mapping || typeof mapping !== 'object') return;
  for (const key of Object.keys(mapping)) {
    if (FORBIDDEN_ENV.includes(String(key).toUpperCase())) {
      problems.push(`${where}: sets ${key}, which the suites must not rely on`);
    }
  }
}

export function validateWorkflow(name, data, problems) {
  for (const key of ['name', 'on', 'jobs']) {
    if (!(key in data) && !(key === 'on' && true in data)) problems.push(`${name}: missing top-level '${key}'`);
  }
  if (!('permissions' in data)) problems.push(`${name}: missing top-level permissions`);
  checkEnvMapping(data.env, `${name} env`, problems);
  const jobs = data.jobs || {};
  if (!Object.keys(jobs).length) {
    problems.push(`${name}: no jobs defined`);
    return;
  }
  for (const [jobId, job] of Object.entries(jobs)) {
    const where = `${name}:${jobId}`;
    if (!job || typeof job !== 'object' || Array.isArray(job)) {
      problems.push(`${where}: job is not a mapping`);
      continue;
    }
    if (!('runs-on' in job)) problems.push(`${where}: missing runs-on`);
    const steps = job.steps;
    if (!Array.isArray(steps) || !steps.length) {
      problems.push(`${where}: no steps`);
      continue;
    }
    const needs = Array.isArray(job.needs) ? job.needs : job.needs ? [job.needs] : [];
    for (const need of needs) {
      if (!(need in jobs)) problems.push(`${where}: needs unknown job '${need}'`);
    }
    checkEnvMapping(job.env, `${where} env`, problems);
    const rows = matrixRows(job);
    for (const row of rows) {
      if ('os' in row) {
        try {
          expand(job['runs-on'], row);
        } catch (error) {
          problems.push(`${where}: runs-on references unknown matrix key (${error.message})`);
        }
      }
    }
    const referenced = new Set();
    for (const text of [job.name, job['runs-on']]) {
      for (const match of String(text || '').matchAll(MATRIX_REF_RE)) referenced.add(match[1]);
    }
    for (let index = 0; index < steps.length; index += 1) {
      const step = steps[index];
      const stepWhere = `${where} step ${index + 1}`;
      if (!step || typeof step !== 'object' || Array.isArray(step)) {
        problems.push(`${stepWhere}: step is not a mapping`);
        continue;
      }
      const hasUses = 'uses' in step;
      const hasRun = 'run' in step;
      if (hasUses === hasRun) problems.push(`${stepWhere}: needs exactly one of 'uses' or 'run'`);
      if (hasRun && 'with' in step) problems.push(`${stepWhere}: 'with' is only valid on an action step`);
      if (hasUses) {
        const uses = String(step.uses);
        const match = USES_RE.exec(uses);
        if (!match) {
          problems.push(`${stepWhere}: action '${uses}' is not pinned to a major version`);
        } else {
          const action = match[1];
          const major = Number(match[2]);
          const expected = ALLOWED_ACTIONS[action];
          if (expected === undefined) problems.push(`${stepWhere}: unexpected action '${action}'`);
          else if (major !== expected) problems.push(`${stepWhere}: ${action} is pinned to v${major}, expected v${expected}`);
          const allowedInputs = ACTION_INPUTS[action] || new Set();
          for (const inputName of Object.keys(step.with || {})) {
            if (!allowedInputs.has(inputName)) problems.push(`${stepWhere}: unknown input '${inputName}' for ${action}`);
          }
          for (const value of Object.values(step.with || {})) {
            for (const ref of String(value).matchAll(MATRIX_REF_RE)) referenced.add(ref[1]);
          }
        }
      }
      if (hasRun) {
        const text = String(step.run);
        if (!text.trim()) problems.push(`${stepWhere}: empty run command`);
        if (text.includes('${{')) {
          const leftover = text.replace(MATRIX_REF_RE, '');
          if (leftover.includes('${{')) problems.push(`${stepWhere}: run block uses an expression other than matrix values`);
        }
        if ('working-directory' in step) {
          const target = expand(String(step['working-directory']), rows[0] || {});
          if (!target || target.startsWith('${{')) problems.push(`${stepWhere}: working-directory could not be resolved`);
        }
        for (const line of text.split('\n')) {
          for (const match of line.matchAll(MATRIX_REF_RE)) referenced.add(match[1]);
        }
        checkEnvMapping(step.env, `${stepWhere} env`, problems);
      }
    }
    for (const row of rows) {
      for (const key of [...referenced].sort()) {
        if (!(key in row)) {
          problems.push(`${where}: matrix row ${JSON.stringify(row)} has no '${key}' used by the job`);
          break;
        }
      }
    }
  }
}

export function shellSplit(line) {
  const tokens = [];
  let current = '';
  let quote = '';
  let started = false;
  for (let index = 0; index < line.length; index += 1) {
    const char = line[index];
    if (quote) {
      if (char === quote) {
        quote = '';
      } else if (char === '\\' && quote === '"' && index + 1 < line.length) {
        current += line[index + 1];
        index += 1;
      } else {
        current += char;
      }
      continue;
    }
    if (char === "'" || char === '"') {
      quote = char;
      started = true;
      continue;
    }
    if (/\s/.test(char)) {
      if (started || current) {
        tokens.push(current);
        current = '';
        started = false;
      }
      continue;
    }
    current += char;
    started = true;
  }
  if (started || current) tokens.push(current);
  return tokens;
}

export function validateCommands(root, name, data, problems) {
  for (const { jobId, job, index, step } of iterSteps(data)) {
    if (!('run' in step)) continue;
    const rows = matrixRows(job);
    const linuxOnly = jobLinuxOnly(job, rows);
    const where = `${name}:${jobId} step ${index + 1}`;
    const text = String(step.run);
    for (const line of text.split('\n')) {
      const stripped = line.trim();
      if (!stripped || stripped.startsWith('#')) continue;
      for (const token of FORBIDDEN_COMMANDS) {
        if (new RegExp(`\\b${token}\\b`).test(stripped)) {
          problems.push(`${where}: calls '${token}'; the native checks are Rust and Node.js only`);
        }
      }
      if (!linuxOnly) {
        for (const token of UNSAFE_PLAIN_TOKENS) {
          if (stripped.includes(token)) {
            problems.push(`${where}: shell construct '${token}' is not safe in PowerShell`);
          }
        }
      }
      const tokens = shellSplit(stripped);
      if (!tokens.length) continue;
      const command = tokens[0];
      const allowed = linuxOnly ? ALLOWED_LINUX_COMMANDS : ALLOWED_PLAIN_COMMANDS;
      if (!allowed.has(command)) {
        problems.push(`${where}: command '${command}' is not allowed here`);
        continue;
      }
      if (command === 'node') {
        const rest = tokens.slice(1);
        const script = rest.find((token) => !token.startsWith('-') && !token.startsWith('${{'));
        if (!script) {
          problems.push(`${where}: node needs a script path`);
        } else if (!script.startsWith('${{') && !existsSync(path.join(root, script.replace(/^\.\//, '')))) {
          problems.push(`${where}: node script '${script}' does not exist`);
        }
      } else if (command === 'cargo') {
        const sub = tokens.slice(1).find((token) => !token.startsWith('-'));
        if (!sub) problems.push(`${where}: cargo needs a subcommand`);
        else if (!['test', 'build', 'check', 'run', 'fmt', 'clippy', 'metadata', 'tree'].includes(sub)) {
          problems.push(`${where}: unexpected cargo subcommand '${sub}'`);
        }
      } else if ((command === 'gh' || command === 'git') && !linuxOnly) {
        problems.push(`${where}: '${command}' is only allowed in Linux-only jobs`);
      }
    }
  }
}

export function validateReleaseProcess(workflows, problems) {
  const ci = workflows['ci.yml'];
  const release = workflows['release.yml'];
  if (!ci) problems.push('ci.yml: workflow file is missing');
  if (!release) problems.push('release.yml: workflow file is missing');
  if (ci) {
    const triggers = triggersOf(ci);
    for (const trigger of ['push', 'pull_request', 'workflow_dispatch']) {
      if (!(trigger in triggers)) problems.push(`ci.yml: missing trigger '${trigger}'`);
    }
    if ((ci.permissions || {}).contents !== 'read') problems.push('ci.yml: permissions.contents must be read');
    const labels = new Set();
    for (const job of Object.values(ci.jobs || {})) {
      for (const row of matrixRows(job)) if (row.os) labels.add(String(row.os));
      if (typeof job['runs-on'] === 'string' && !job['runs-on'].includes('matrix.')) labels.add(job['runs-on']);
    }
    for (const runner of REQUIRED_RUNNERS) {
      if (!labels.has(runner)) problems.push(`ci.yml: no job runs on ${runner}`);
    }
    for (const [jobId, osList] of [['rust', REQUIRED_RUNNERS], ['js', REQUIRED_RUNNERS]]) {
      const job = (ci.jobs || {})[jobId];
      if (!job) {
        problems.push(`ci.yml: missing job '${jobId}'`);
        continue;
      }
      const rows = matrixRows(job);
      for (const runner of osList) {
        if (!rows.some((row) => row.os === runner)) problems.push(`ci.yml: ${jobId} matrix has no ${runner} row`);
      }
      if (jobId === 'js') {
        const nodes = new Set(rows.map((row) => String(row.node)));
        for (const node of ['22', '26']) {
          if (!nodes.has(node)) problems.push(`ci.yml: js matrix has no Node ${node} row`);
          for (const runner of osList) {
            if (!rows.some((row) => String(row.node) === node && row.os === runner)) {
              problems.push(`ci.yml: js matrix has no Node ${node} row on ${runner}`);
            }
          }
        }
      }
    }
    const text = JSON.stringify(ci);
    for (const needed of [
      'check_environment.mjs', 'check_version.mjs', 'check_workflows.mjs', 'run_js_tests.mjs',
      'run_acceptance.mjs', 'check_examples.mjs', 'smoke_server.mjs', 'package_source.mjs',
      'check_dist.mjs', 'build_dist.mjs',
    ]) {
      if (!text.includes(needed)) problems.push(`ci.yml: does not run ${needed}`);
    }
    if (!text.includes('cargo test --workspace')) problems.push('ci.yml: does not run cargo test --workspace');
    if (!text.includes('cargo build --release --workspace')) problems.push('ci.yml: does not build the release binary');
  }
  if (release) {
    const triggers = triggersOf(release);
    const push = triggers.push || {};
    const tags = typeof push === 'object' ? push.tags : null;
    if (!tags || !tags.map(String).includes('v*')) problems.push("release.yml: push trigger must include tags 'v*'");
    if (!('workflow_dispatch' in triggers)) problems.push('release.yml: missing workflow_dispatch trigger');
    const jobs = release.jobs || {};
    const publishPermissions = (jobs.publish || {}).permissions || {};
    if (![((release.permissions || {}).contents), publishPermissions.contents].includes('write')) {
      problems.push('release.yml: the publish job needs permissions.contents: write');
    }
    for (const jobId of ['verify', 'source', 'build', 'publish']) {
      if (!(jobId in jobs)) problems.push(`release.yml: missing job '${jobId}'`);
    }
    const publish = jobs.publish || {};
    const needs = Array.isArray(publish.needs) ? publish.needs : publish.needs ? [publish.needs] : [];
    for (const needed of ['source', 'build']) {
      if (!needs.includes(needed)) problems.push(`release.yml: publish job does not need '${needed}'`);
    }
    if (!String(publish.if || '').includes('refs/tags/')) problems.push('release.yml: publish job is not restricted to version tags');
    const labels = new Set();
    for (const row of matrixRows(jobs.build || {})) {
      if (row.os) labels.add(String(row.os));
    }
    for (const runner of REQUIRED_RUNNERS) {
      if (!labels.has(runner)) problems.push(`release.yml: build matrix has no ${runner} row`);
    }
    const text = JSON.stringify(release);
    for (const needed of ['--tag', 'package_source.mjs', 'package_native.mjs', 'release_manifest.mjs', 'gh release create', 'cargo build --release --workspace', 'upload-artifact', 'download-artifact']) {
      if (!text.includes(needed)) problems.push(`release.yml: does not use ${needed}`);
    }
  }
}

export function validate(root = ROOT) {
  const problems = [];
  let workflows;
  try {
    workflows = loadWorkflows(root);
  } catch (error) {
    return { workflows: {}, problems: [error.message] };
  }
  if (!Object.keys(workflows).length) {
    problems.push('.github/workflows: no workflow files found');
    return { workflows, problems };
  }
  for (const [name, data] of Object.entries(workflows)) {
    validateWorkflow(name, data, problems);
    validateCommands(root, name, data, problems);
  }
  for (const name of ['ci.yml', 'release.yml']) {
    if (!(name in workflows)) problems.push(`${name}: workflow file is missing`);
  }
  if ('ci.yml' in workflows && 'release.yml' in workflows) validateReleaseProcess(workflows, problems);
  return { workflows, problems };
}

export function listWorkflows(workflows) {
  for (const [name, data] of Object.entries(workflows)) {
    console.log(`${name} (${Object.keys(triggersOf(data)).sort().join(', ')})`);
    for (const [jobId, job] of Object.entries(data.jobs || {})) {
      const rows = matrixRows(job);
      const needs = Array.isArray(job.needs) ? job.needs.join(', ') : job.needs || '';
      console.log(`  job ${jobId}: runs-on=${job['runs-on']} rows=${rows.length}${needs ? ` needs=${needs}` : ''}`);
      (job.steps || []).forEach((step, index) => {
        const kind = 'uses' in step ? `uses ${step.uses}` : `run  ${String(step.run).split('\n')[0]}`;
        console.log(`    ${String(index + 1).padStart(2)}. ${String(step.name || '(unnamed)').padEnd(44)} ${kind}`);
      });
    }
  }
  return 0;
}

function evaluateIf(expression, row) {
  if (!expression) return true;
  const text = String(expression).trim();
  if (text.includes('github.') || text.includes('needs.')) return null;
  for (const clause of text.split('&&').map((part) => part.trim())) {
    const match = /^matrix\.([A-Za-z0-9_]+)\s*(==|!=)\s*'([^']*)'$/.exec(clause);
    if (!match) throw new Error(`unsupported if expression: ${expression}`);
    const [, key, operator, value] = match;
    const actual = String(row[key] === undefined ? '' : row[key]);
    if ((operator === '==' && actual !== value) || (operator === '!=' && actual === value)) return false;
  }
  return true;
}

function selectRow(job, jobId, wanted) {
  const rows = matrixRows(job);
  if (!rows.length || (rows.length === 1 && Object.keys(rows[0]).length === 0)) {
    if (Object.keys(wanted).length) throw new Error(`job '${jobId}' has no matrix; --matrix is not needed`);
    return {};
  }
  let matching;
  if (Object.keys(wanted).length) {
    matching = rows.filter((row) => Object.entries(wanted).every(([key, value]) => String(row[key] === undefined ? '' : row[key]) === value));
  } else if (rows.length === 1) {
    matching = rows;
  } else {
    matching = [];
  }
  if (matching.length !== 1) {
    const listing = rows.map((row) => Object.entries(row).map(([key, value]) => `${key}=${value}`).join(', ')).join('; ');
    throw new Error(`job '${jobId}': choose one matrix row with --matrix key=value; rows: ${listing}`);
  }
  return matching[0];
}

export function runJob(root, workflows, jobId, wanted = {}, skipSteps = []) {
  if (process.platform === 'win32') {
    console.log('FAIL the local job runner needs bash (run it on Linux or macOS)');
    return 1;
  }
  let found = null;
  for (const [name, data] of Object.entries(workflows)) {
    if ((data.jobs || {})[jobId]) {
      found = { name, data, job: data.jobs[jobId] };
      break;
    }
  }
  if (!found) {
    const known = [...new Set(Object.values(workflows).flatMap((workflow) => Object.keys(workflow.jobs || {})))].sort();
    console.log(`FAIL job '${jobId}' not found; known jobs: ${known.join(', ')}`);
    return 1;
  }
  const { name, job } = found;
  let row;
  try {
    row = selectRow(job, jobId, wanted);
  } catch (error) {
    console.log(`FAIL ${error.message}`);
    return 1;
  }
  const label = row.label || row.os || 'default';
  console.log(`== ${name}:${jobId} (${label})`);
  const temp = mkdtempSync(path.join(os.tmpdir(), 'formularly-ci-run-'));
  let ran = 0;
  let skipped = 0;
  try {
    const steps = job.steps || [];
    for (let index = 0; index < steps.length; index += 1) {
      const step = steps[index];
      const stepName = expand(String(step.name || `step ${index + 1}`), row);
      if (!('run' in step)) {
        console.log(`--   [action] ${stepName} (${step.uses})`);
        skipped += 1;
        continue;
      }
      if (skipSteps.some((pattern) => pattern && stepName.includes(pattern))) {
        console.log(`--   [skipped] ${stepName}`);
        skipped += 1;
        continue;
      }
      let condition;
      try {
        condition = evaluateIf(step.if || '', row);
      } catch (error) {
        console.log(`FAIL ${error.message}`);
        return 1;
      }
      if (condition === false) {
        console.log(`--   [condition false] ${stepName}`);
        skipped += 1;
        continue;
      }
      if (condition === null) {
        console.log(`--   [github condition, skipped locally] ${stepName}`);
        skipped += 1;
        continue;
      }
      const scriptText = expand(String(step.run), row);
      const script = path.join(temp, `step-${String(index + 1).padStart(2, '0')}.sh`);
      writeFileSync(script, `${scriptText}\n`, 'utf8');
      console.log(`->   ${stepName}`);
      const env = { ...process.env, CI: process.env.CI || 'true', GITHUB_REF_NAME: process.env.GITHUB_REF_NAME || '' };
      for (const [key, value] of Object.entries(step.env || {})) env[key] = expand(String(value), row);
      const completed = spawnSync('bash', ['-e', '-o', 'pipefail', script], { cwd: root, env, stdio: 'inherit' });
      if (completed.status !== 0) {
        console.log(`FAIL ${stepName} exited with ${completed.status}`);
        return completed.status || 1;
      }
      ran += 1;
    }
  } finally {
    rmSync(temp, { recursive: true, force: true });
  }
  console.log(`OK: ran ${ran} step(s) for job '${jobId}' in ${name}, skipped ${skipped}`);
  return 0;
}

export function main(argv = process.argv.slice(2)) {
  const { values } = parseArgs({
    args: argv,
    options: {
      root: { type: 'string', default: ROOT },
      list: { type: 'boolean', default: false },
      run: { type: 'string', default: '' },
      matrix: { type: 'string', multiple: true, default: [] },
      'skip-step': { type: 'string', multiple: true, default: [] },
      help: { type: 'boolean', default: false },
    },
  });
  if (values.help) {
    console.log('Usage: node scripts/ci/check_workflows.mjs [--root DIR] [--list] [--run JOB] [--matrix K=V] [--skip-step TEXT]');
    return 0;
  }
  const root = path.resolve(values.root);
  let workflows;
  try {
    workflows = loadWorkflows(root);
  } catch (error) {
    console.log(`FAIL ${error.message}`);
    return 1;
  }
  if (values.run) {
    const wanted = {};
    for (const item of values.matrix) {
      if (!item.includes('=')) {
        console.log(`FAIL --matrix expects key=value, got '${item}'`);
        return 2;
      }
      const [key, ...rest] = item.split('=');
      wanted[key] = rest.join('=');
    }
    return runJob(root, workflows, values.run, wanted, values['skip-step']);
  }
  if (values.list) return listWorkflows(workflows);
  const { problems } = validate(root);
  for (const problem of problems) console.log(`FAIL ${problem}`);
  if (problems.length) {
    console.log(`FAILED: ${problems.length} workflow problem(s)`);
    return 1;
  }
  const totalJobs = Object.values(workflows).reduce((total, workflow) => total + Object.keys(workflow.jobs || {}).length, 0);
  let totalSteps = 0;
  let totalRuns = 0;
  for (const workflow of Object.values(workflows)) {
    for (const { step } of iterSteps(workflow)) {
      totalSteps += 1;
      if ('run' in step) totalRuns += 1;
    }
  }
  console.log(`OK: ${Object.keys(workflows).length} workflow(s), ${totalJobs} job(s), ${totalSteps} step(s), ${totalRuns} run command(s) validated`);
  return 0;
}

if (process.argv[1] && path.resolve(process.argv[1]) === path.resolve(fileURLToPath(import.meta.url))) {
  process.exitCode = main();
}
