/**
 * Optional integration with the Formularly app modules (ast.js, latex.js,
 * layout.js). The adapter tests run on their own; when the repository modules
 * are present the integration checks additionally parse LaTeX with the app's
 * own parser and lay out the produced editor documents.
 */
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

export function findRepoRoot(startDir) {
  let dir = startDir;
  for (let i = 0; i < 10; i += 1) {
    if (fs.existsSync(path.join(dir, 'app', 'js', 'core', 'latex.js'))) return dir;
    const parent = path.dirname(dir);
    if (parent === dir) break;
    dir = parent;
  }
  return null;
}

let cached;
export async function loadRepoModules() {
  if (cached !== undefined) return cached;
  const here = path.dirname(fileURLToPath(import.meta.url));
  const root = findRepoRoot(here);
  if (!root) {
    cached = null;
    return cached;
  }
  const imp = (rel) => import(pathToFileURL(path.join(root, rel)).href);
  const [A, latex, metrics, layout] = await Promise.all([
    imp('app/js/core/ast.js'),
    imp('app/js/core/latex.js'),
    imp('app/js/core/metrics.js'),
    imp('app/js/core/layout.js'),
  ]);
  const metricsData = JSON.parse(fs.readFileSync(path.join(root, 'app/data/font-metrics.json'), 'utf8'));
  metrics.setFontMetrics(metricsData);
  cached = { root, A, latex, layout };
  return cached;
}
