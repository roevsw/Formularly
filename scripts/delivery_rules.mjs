// What belongs in the Formularly delivery archive.
//
// The archive holds one project folder (`Formularly/`) and the change notes
// at the archive root. Only known project entries are packed; folders that
// are not part of the project (working folders, tool caches, build output)
// are left out. The same rules drive the builder, the verifier and the tests.

export const PRODUCT_FOLDER = 'Formularly';

// Top-level names of the project tree. Anything else at the top level is
// not packed. Extend with --include-top when a new project folder is added.
export const PROJECT_TOP_LEVEL = new Set([
  '.github',
  '.gitattributes',
  '.gitignore',
  '.editorconfig',
  'Cargo.lock',
  'Cargo.toml',
  'Formularly.command',
  'LICENSE',
  'Makefile',
  'README.md',
  'THIRD_PARTY_NOTICES.md',
  'app',
  'assets',
  'data',
  'desktop',
  'dist',
  'docs',
  'equation_editor',
  'examples',
  'formularly.cmd',
  'formularly.sh',
  'integrations',
  'native',
  'office',
  'package.json',
  'packaging',
  'requirements-dev.txt',
  'scripts',
  'tests',
]);

export const EXCLUDED_DIR_NAMES = new Set([
  '.git',
  '.hg',
  '.svn',
  'node_modules',
  'target',
  '__pycache__',
  '.pytest_cache',
  '.mypy_cache',
  '.ruff_cache',
  '.tox',
  '.nox',
  '.eggs',
  '.venv',
  'venv',
  'htmlcov',
  '.nyc_output',
  '.cache',
  '.npm',
  '.yarn',
  '.idea',
  '.vscode',
  '__MACOSX',
  '.parcel-cache',
  '.turbo',
  '.svelte-kit',
  'vendor',
  'release',
]);

export const EXCLUDED_REL_DIRS = new Set([
  'dist/desktop',
  'dist/release',
  'dist/delivery',
  'packaging/frozen/artifacts',
  'packaging/frozen/build',
  'packaging/pip/dist',
  'packaging/pip/build',
]);

export const EXCLUDED_FILE_NAMES = new Set([
  '.DS_Store',
  'Thumbs.db',
  'desktop.ini',
  '.env',
  '.coverage',
]);

export const EXCLUDED_FILE_SUFFIXES = [
  '.pyc',
  '.pyo',
  '.orig',
  '.rej',
  '.swp',
  '.swo',
  '.tmp',
  '.bak',
  '.log',
];

export const REQUIRED_FILES = [
  'README.md',
  'LICENSE',
  'package.json',
  'app/index.html',
  'app/sw.js',
  'docs/TESTING.md',
  'docs/TEST-PLAN-WORD-POWERPOINT.md',
  'scripts/zipkit.mjs',
  'scripts/delivery_rules.mjs',
  'scripts/build_delivery.mjs',
  'scripts/verify_delivery.mjs',
  'scripts/windows/build_installer.ps1',
  'scripts/windows/build_msi.py',
  'scripts/windows/msi_format.py',
  'scripts/windows/sign_installer.ps1',
];

export const REQUIRED_DOCS = [
  'docs/ARCHITECTURE.md',
  'docs/FEATURE-MATRIX.md',
  'docs/FILE-FORMAT.md',
  'docs/LIMITATIONS.md',
  'docs/MCP.md',
  'docs/OPENING.md',
  'docs/TESTING.md',
  'docs/TEST-PLAN-WORD-POWERPOINT.md',
  'docs/WORD-POWERPOINT.md',
];

const TEXT_NAMES = new Set([
  '.gitignore',
  '.gitattributes',
  '.editorconfig',
  'LICENSE',
  'Makefile',
  'Dockerfile',
  'Pipfile',
]);

const BINARY_EXTENSIONS = new Set([
  '.png', '.jpg', '.jpeg', '.gif', '.bmp', '.ico', '.icns', '.webp',
  '.woff', '.woff2', '.ttf', '.otf', '.eot', '.pdf', '.ps',
  '.docx', '.pptx', '.xlsx', '.doc', '.ppt', '.xls', '.odt', '.ods',
  '.oxt', '.zip', '.whl', '.gz', '.tgz', '.bz2', '.xz', '.7z', '.rar',
  '.exe', '.dll', '.so', '.dylib', '.bin', '.dat', '.pyc', '.pyo',
  '.class', '.jar', '.wasm', '.msi', '.dmg', '.appimage', '.deb', '.rpm',
  '.p12', '.pfx', '.der', '.cer', '.crt', '.key', '.pem',
]);

const TEXT_EXTENSIONS = new Set([
  '.py', '.pyi', '.js', '.mjs', '.cjs', '.jsx', '.ts', '.tsx', '.html',
  '.htm', '.css', '.scss', '.json', '.json5', '.xml', '.xcu', '.xhtml',
  '.plist', '.md', '.txt', '.rst', '.toml', '.ini', '.cfg', '.yaml', '.yml',
  '.sh', '.bash', '.zsh', '.command', '.ps1', '.psm1', '.psd1', '.cmd',
  '.bat', '.desktop', '.spec', '.service', '.gs', '.tex', '.eqe', '.rs',
  '.csv', '.tsv', '.sql', '.c', '.h', '.cpp', '.cs', '.java', '.m',
]);

export function extensionOf(relPath) {
  const base = relPath.split('/').pop() ?? '';
  const dot = base.lastIndexOf('.');
  if (dot <= 0) return '';
  return base.slice(dot).toLowerCase();
}

export function baseName(relPath) {
  const parts = relPath.split('/');
  return parts[parts.length - 1];
}

export function isBinaryPath(relPath) {
  return BINARY_EXTENSIONS.has(extensionOf(relPath));
}

export function isTextPath(relPath) {
  if (TEXT_EXTENSIONS.has(extensionOf(relPath))) return true;
  return TEXT_NAMES.has(baseName(relPath));
}

/**
 * Why a project-relative directory is left out, or null when it belongs.
 */
export function directoryExclusionReason(relPath) {
  const parts = relPath.split('/');
  for (const part of parts) {
    if (EXCLUDED_DIR_NAMES.has(part)) return `excluded directory ${part}`;
    if (part.endsWith('.egg-info')) return 'egg-info metadata';
    if (part.startsWith('.') && part !== '.github') return 'hidden directory';
  }
  if (EXCLUDED_REL_DIRS.has(relPath)) return 'build output directory';
  return null;
}

/**
 * Why a project-relative file is left out, or null when it belongs.
 */
export function fileExclusionReason(relPath) {
  const parts = relPath.split('/');
  for (let index = 1; index < parts.length; index += 1) {
    const reason = directoryExclusionReason(parts.slice(0, index).join('/'));
    if (reason) return reason;
  }
  const name = parts[parts.length - 1];
  if (EXCLUDED_FILE_NAMES.has(name)) return 'operating-system metadata file';
  const suffix = extensionOf(name);
  if (suffix && EXCLUDED_FILE_SUFFIXES.includes(suffix)) return `temporary or compiled file (${suffix})`;
  return null;
}

export function isKnownTopLevel(name) {
  return PROJECT_TOP_LEVEL.has(name);
}

/**
 * Unix mode for an archive entry: launchers and scripts with a shebang line
 * are executable; everything else is a plain file. The rule depends only on
 * the name and content, not on the file system, so every host produces the
 * same permission bits.
 */
export function expectedMode(name, data) {
  const suffix = extensionOf(name);
  if (suffix === '.sh' || suffix === '.command') return 0o755;
  if (data && data.length >= 2 && data[0] === 0x23 && data[1] === 0x21) return 0o755;
  return 0o644;
}

export function expectsExecutable(name, data) {
  return expectedMode(name, data) === 0o755;
}
