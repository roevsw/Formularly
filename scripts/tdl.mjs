#!/usr/bin/env node
/**
 * Command-line front end for the TDL translator interpreter.
 *
 * Examples:
 *   node scripts/tdl.mjs --tdl my-translator.tdl --from latex --input "x^2+1"
 *   node scripts/tdl.mjs --tdl my-translator.tdl --from ast --input equation.json
 *   node scripts/tdl.mjs --from latex --to mathml --input "\\frac{a}{b}"
 *   node scripts/tdl.mjs --tdl my-translator.tdl --inspect
 */
import fs from 'node:fs';
import path from 'node:path';
import process from 'node:process';
import { loadTDLFile, createTDLTranslatorFromFile } from '../app/js/core/tdl-node.js';
import { parseTDL, inspectTDL } from '../app/js/core/tdl.js';
import { parseLatex } from '../app/js/core/latex.js';
import { parseMathML } from '../app/js/core/mathml.js';
import { toLatex } from '../app/js/core/latex.js';
import { toMathML } from '../app/js/core/mathml.js';
import * as A from '../app/js/core/ast.js';

const USAGE = `Usage: node scripts/tdl.mjs [options]

Translate an equation with a user-supplied TDL output translator,
or convert between equation JSON, LaTeX and MathML.

Options:
  --tdl <file>        translator file to read (never bundled with the app)
  --from <format>     input format: latex, mathml, ast, json (default: latex)
  --to <format>       target format: text (TDL output), latex, mathml, ast, json
  --input <text|file> equation source, or '-' for standard input
  --output <file>     write the result to a file instead of standard output
  --inline            treat the equation as inline
  --eqn-data <text>   value exposed to the translator as the equation data placeholder
  --inspect           print translator metadata and rule counts
  --list-rules        print the translator rule keys
  --json              wrap the result in a JSON object
  --quiet             do not print translation warnings to standard error
  --help              show this message
`;

function parseArgs(argv) {
  const opts = { from: 'latex', to: null, input: null, output: null, tdl: null, inline: false, eqnData: null, inspect: false, listRules: false, json: false, quiet: false, help: false };
  for (let i = 0; i < argv.length; i += 1) {
    const arg = argv[i];
    const next = () => {
      i += 1;
      if (i >= argv.length) throw new Error(`Missing value for ${arg}`);
      return argv[i];
    };
    switch (arg) {
      case '--tdl': opts.tdl = next(); break;
      case '--from': opts.from = next().toLowerCase(); break;
      case '--to': opts.to = next().toLowerCase(); break;
      case '--input': opts.input = next(); break;
      case '--output': opts.output = next(); break;
      case '--eqn-data': opts.eqnData = next(); break;
      case '--inline': opts.inline = true; break;
      case '--inspect': opts.inspect = true; break;
      case '--list-rules': opts.listRules = true; break;
      case '--json': opts.json = true; break;
      case '--quiet': opts.quiet = true; break;
      case '--help': case '-h': opts.help = true; break;
      default:
        if (arg.startsWith('-')) throw new Error(`Unknown option: ${arg}`);
        if (opts.input === null) opts.input = arg;
        else throw new Error(`Unexpected argument: ${arg}`);
    }
  }
  return opts;
}

function readInput(spec) {
  if (spec === null || spec === undefined) return '';
  if (spec === '-') return fs.readFileSync(0, 'utf8');
  if (fs.existsSync(spec) && fs.statSync(spec).isFile()) return fs.readFileSync(spec, 'utf8');
  return spec;
}

function parseAst(source) {
  const trimmed = source.trim();
  if (!trimmed) return A.createMath([]);
  const parsed = JSON.parse(trimmed);
  if (parsed && parsed.type === 'math') return A.normalizeMath(parsed);
  if (Array.isArray(parsed)) return A.createMath(parsed);
  if (parsed && parsed.doc && parsed.doc.type === 'math') return A.normalizeMath(parsed.doc);
  if (parsed && typeof parsed === 'object') return A.normalizeMath(parsed);
  throw new Error('Input JSON does not contain an equation AST');
}

function equationFromSource(source, format, options) {
  if (format === 'latex' || format === 'tex') return parseLatex(source, { style: options.inline ? 'inline' : 'display' }).doc;
  if (format === 'mathml' || format === 'mml') return parseMathML(source, { style: options.inline ? 'inline' : 'display' });
  if (format === 'ast' || format === 'json' || format === 'eqe') return parseAst(source);
  throw new Error(`Unsupported input format: ${format}`);
}

function stringifyEquation(doc, format) {
  if (format === 'latex' || format === 'tex') return toLatex(doc);
  if (format === 'mathml' || format === 'mml') return toMathML(doc);
  if (format === 'ast' || format === 'json' || format === 'eqe') return JSON.stringify(doc, null, 2);
  throw new Error(`Unsupported output format: ${format}`);
}

function main() {
  let opts;
  try {
    opts = parseArgs(process.argv.slice(2));
  } catch (err) {
    process.stderr.write(`${err.message}\n\n${USAGE}`);
    return 2;
  }
  if (opts.help) {
    process.stdout.write(USAGE);
    return 0;
  }
  try {
    if (opts.inspect || opts.listRules) {
      if (!opts.tdl) throw new Error('--inspect and --list-rules need --tdl');
      const document = loadTDLFile(opts.tdl);
      const info = inspectTDL(document);
      if (opts.json) {
        process.stdout.write(JSON.stringify(info, null, 2));
      } else if (opts.listRules) {
        process.stdout.write(info.rules.join('\n'));
      } else {
        process.stdout.write(`Title: ${info.header?.title || ''}\nDescription: ${info.header?.description || ''}\nVersion: ${info.header?.version || ''}\nSources: ${info.sources.join(', ')}\nVariables: ${info.variables.length}\nRules: ${info.rules.length}\nEscape character: ${info.settings.escchar}\nSeparator: ${info.settings.sepchar}\nVariable delimiters: ${info.settings.vardelims}\n`);
      }
      return 0;
    }

    const raw = readInput(opts.input);
    const doc = equationFromSource(raw, opts.from, opts);

    let resultText;
    let warnings = [];
    let translator = null;
    if (opts.tdl) {
      translator = createTDLTranslatorFromFile(opts.tdl);
      const detailed = translator.translateDetailed(doc, {
        inline: opts.inline,
        eqnData: opts.eqnData,
      });
      resultText = detailed.text;
      warnings = detailed.warnings;
      translator = detailed.translator;
    } else {
      const to = opts.to || 'text';
      if (to === 'ast' || to === 'json' || to === 'eqe') resultText = JSON.stringify(doc, null, 2);
      else if (to === 'latex' || to === 'tex' || to === 'mathml' || to === 'mml') resultText = stringifyEquation(doc, to);
      else if (to === 'text') throw new Error('A --tdl file is required to produce translator text');
      else throw new Error(`Unsupported output format: ${to}`);
    }

    if (opts.json) {
      process.stdout.write(JSON.stringify({ ok: true, text: resultText, warnings, translator }, null, 2) + '\n');
    } else {
      if (opts.output) {
        const outPath = path.resolve(opts.output);
        fs.mkdirSync(path.dirname(outPath), { recursive: true });
        fs.writeFileSync(outPath, resultText, 'utf8');
      } else {
        process.stdout.write(resultText.endsWith('\n') ? resultText : resultText + '\n');
      }
      if (!opts.quiet && warnings.length) {
        for (const warning of warnings) process.stderr.write(`warning: ${warning.message}\n`);
      }
    }
    return 0;
  } catch (err) {
    if (opts.json) process.stdout.write(JSON.stringify({ ok: false, error: err.message, code: err.code || null }, null, 2) + '\n');
    else process.stderr.write(`error: ${err.message}\n`);
    return err.name === 'TDLParseError' || err.name === 'TDLError' || err.name === 'TDLUnsupportedError' ? 3 : 1;
  }
}

process.exitCode = main();
