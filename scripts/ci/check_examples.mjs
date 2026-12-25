#!/usr/bin/env node
// Validate the example documents and equation files in examples/.
//
// The .docx and .pptx files are opened as OPC packages: every equation must
// be Formularly's own OLE object (ProgID Formularly.Equation) with a vector
// EMF/WMF picture and a customXml equation store, and the package must not
// carry legacy meq: tags or Word equation markup (m:oMath / a14:m). The .eqe
// files must be readable equation documents and the .tex files must not be
// empty.
import { existsSync, readdirSync, readFileSync, statSync } from 'node:fs';
import path from 'node:path';
import { parseArgs } from 'node:util';
import { fileURLToPath } from 'node:url';
import { ROOT, readText } from './common.mjs';
import { readZip } from './zip.mjs';

export function inspectDocument(file) {
  const entries = readZip(readFileSync(file));
  const names = new Set(entries.map((entry) => entry.name));
  const problems = [];
  const isPptx = file.toLowerCase().endsWith('.pptx');
  const mainPart = isPptx ? 'ppt/presentation.xml' : 'word/document.xml';
  if (!names.has('[Content_Types].xml')) problems.push('missing [Content_Types].xml');
  if (!names.has(mainPart)) problems.push(`missing ${mainPart}`);
  let equations = 0;
  let legacyTags = 0;
  let omml = 0;
  const contentParts = entries.filter((entry) => /^(word\/document|ppt\/slides\/slide\d+)\.xml$/.test(entry.name));
  for (const entry of contentParts) {
    const text = entry.data.toString('utf8');
    equations += (text.match(/(?:ProgID|progId)="Formularly\.Equation"/g) || []).length;
    omml += (text.match(/<m:oMath\b/g) || []).length + (text.match(/<a14:m\b/g) || []).length;
    legacyTags += (text.match(/(^|[^A-Za-z0-9_])meq:/g) || []).length;
    if (/sdtLocked/.test(text)) legacyTags += 1;
  }
  for (const entry of entries) {
    if (!/\.xml$/i.test(entry.name)) continue;
    const text = entry.data.toString('utf8');
    if (text.includes('urn:openmath:eq:1')) legacyTags += 1;
    if (/<w:tag w:val="meq:/.test(text)) legacyTags += 1;
  }
  const embeddings = [...names].filter((name) => /^(word|ppt)\/embeddings\//.test(name));
  const media = [...names].filter((name) => /^(word|ppt)\/media\/.+\.(emf|wmf)$/i.test(name));
  if (equations === 0) problems.push('contains no Formularly equation markers (own OLE object)');
  if (legacyTags > 0) problems.push(`contains ${legacyTags} legacy meq: tag(s)`);
  if (omml > 0) problems.push(`contains ${omml} Word equation (m:oMath/a14:m) element(s)`);
  if (equations > 0 && embeddings.length === 0) problems.push('missing embedded equation object part');
  if (equations > 0 && media.length === 0) problems.push('missing vector picture (emf/wmf)');
  const store = entries.some((entry) => /^customXml\/item\d+\.xml$/.test(entry.name)
    && entry.data.toString('utf8').includes('urn:formularly:equation:1'));
  if (equations > 0 && !isPptx && !store) problems.push('missing equation store in customXml');
  return { equations, entries: entries.length, problems };
}

export function checkExamples(root = ROOT, options = {}) {
  const quiet = Boolean(options.quiet);
  const examples = path.join(root, 'examples');
  const problems = [];
  let checked = 0;
  if (!existsSync(examples)) {
    return { checked: 0, problems: ['examples/: directory not found'] };
  }
  const files = statSync(examples).isDirectory() ? readdirSync(examples).sort() : [];
  const documents = files.filter((name) => /\.(docx|pptx)$/i.test(name));
  if (!documents.length) problems.push('examples/: no .docx or .pptx documents found');
  for (const name of documents) {
    const file = path.join(examples, name);
    const rel = `examples/${name}`;
    let info;
    try {
      info = inspectDocument(file);
    } catch (error) {
      problems.push(`${rel}: could not be inspected: ${error.message}`);
      continue;
    }
    checked += 1;
    for (const problem of info.problems) problems.push(`${rel}: ${problem}`);
    if (!info.problems.length && !quiet) {
      console.log(`ok   ${rel}: ${info.equations} equation marker(s), ${statSync(file).size} bytes`);
    }
  }
  const eqeFiles = files.filter((name) => /\.eqe$/i.test(name));
  if (!eqeFiles.length) problems.push('examples/: no .eqe files found');
  for (const name of eqeFiles) {
    const file = path.join(examples, name);
    const rel = `examples/${name}`;
    let data;
    try {
      data = JSON.parse(readText(file));
    } catch (error) {
      problems.push(`${rel}: invalid JSON: ${error.message}`);
      continue;
    }
    checked += 1;
    const hasLatex = Boolean(String(data.latex || '').trim());
    const hasCollection = Array.isArray(data.equations) && data.equations.length > 0
      && data.equations.every((item) => item && String(item.latex || '').trim());
    if (data.format !== 'equation-editor' || !(hasLatex || hasCollection)) {
      problems.push(`${rel}: not an equation-editor document with a latex field`);
    } else if (!quiet) {
      console.log(`ok   ${rel}: ${statSync(file).size} bytes`);
    }
  }
  const texFiles = files.filter((name) => /\.tex$/i.test(name));
  for (const name of texFiles) {
    const file = path.join(examples, name);
    const rel = `examples/${name}`;
    checked += 1;
    if (!readText(file).trim()) problems.push(`${rel}: empty LaTeX example`);
    else if (!quiet) console.log(`ok   ${rel}: ${statSync(file).size} bytes`);
  }
  return { checked, problems };
}

export function main(argv = process.argv.slice(2)) {
  const { values } = parseArgs({
    args: argv,
    options: {
      root: { type: 'string', default: ROOT },
      quiet: { type: 'boolean', default: false },
      help: { type: 'boolean', default: false },
    },
  });
  if (values.help) {
    console.log('Usage: node scripts/ci/check_examples.mjs [--root DIR] [--quiet]');
    return 0;
  }
  const { checked, problems } = checkExamples(path.resolve(values.root), { quiet: values.quiet });
  for (const problem of problems) console.log(`FAIL ${problem}`);
  if (problems.length) {
    console.log(`FAILED: ${problems.length} example problem(s)`);
    return 1;
  }
  console.log(`OK: ${checked} example file(s) validated`);
  return 0;
}

if (process.argv[1] && path.resolve(process.argv[1]) === path.resolve(fileURLToPath(import.meta.url))) {
  process.exitCode = main();
}
